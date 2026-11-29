"""OSC transport and a bounded, rate-limited transmitter thread."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from ..core import types as T
from .osc_diagnostics import OscDiagnostics, OscLogEntry
from .vrchat_protocol import OscMessage, VRChatTrackerProtocol, synthetic_test_samples

log = logging.getLogger(__name__)


@dataclass
class OscSettings:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 9000
    rate_hz: float = 30.0
    send_positions: bool = True
    send_rotations: bool = True
    stale_timeout_s: float = 0.5
    test_mode: bool = False
    wrap_euler_360: bool = False

    def validate(self) -> None:
        self.host = str(self.host or "127.0.0.1")
        self.port = int(max(1, min(65535, int(self.port))))
        self.rate_hz = float(max(1.0, min(120.0, float(self.rate_hz))))
        self.stale_timeout_s = float(max(0.05, min(5.0, float(self.stale_timeout_s))))


class OscTransport(Protocol):
    def send(self, address: str, values: list[float]) -> None: ...


class UdpOscTransport:
    """Thin wrapper around python-osc's SimpleUDPClient."""

    def __init__(self, host: str, port: int) -> None:
        from pythonosc.udp_client import SimpleUDPClient

        self.host = host
        self.port = port
        self._client = SimpleUDPClient(host, port)

    def send(self, address: str, values: list[float]) -> None:
        self._client.send_message(address, values)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None  # type: ignore[assignment]


class RecordingTransport:
    """In-memory transport used by tests and the offline pipeline harness."""

    def __init__(self) -> None:
        self.messages: list[tuple[str, list[float]]] = []
        self.fail_next = 0
        self.error = ""

    def send(self, address: str, values: list[float]) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise OSError(self.error or "simulated transport failure")
        self.messages.append((address, list(values)))

    def clear(self) -> None:
        self.messages.clear()


class OscTransmitter:
    """Rate-limited OSC transmitter with a single-slot (bounded) input.

    ``submit()`` is called by the tracking pipeline; the transmitter thread reads
    only the newest tracker set.  If the pipeline outruns the transmitter the
    older update is counted as dropped, never queued.
    """

    def __init__(
        self,
        settings: OscSettings | None = None,
        transport: OscTransport | None = None,
        diagnostics: OscDiagnostics | None = None,
        protocol: VRChatTrackerProtocol | None = None,
        clock=time.monotonic,
    ) -> None:
        self.settings = settings or OscSettings()
        self.settings.validate()
        self.protocol = protocol or VRChatTrackerProtocol(
            send_positions=self.settings.send_positions,
            send_rotations=self.settings.send_rotations,
            wrap_euler_360=self.settings.wrap_euler_360,
        )
        self.diagnostics = diagnostics or OscDiagnostics()
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: tuple[T.TrackerSet, float] | None = None
        self._transport = transport or UdpOscTransport(self.settings.host, self.settings.port)
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._emergency = False
        self._last_tick = 0.0
        self._sent_since_reset = 0

    # -- lifecycle ----------------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="CamTrackVR-OSC", daemon=True)
        self._thread.start()
        log.info(
            "event=osc_start host=%s port=%d rate=%.1f test_mode=%s",
            self.settings.host,
            self.settings.port,
            self.settings.rate_hz,
            self.settings.test_mode,
        )

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        log.info("event=osc_stop sent_messages=%d", self.diagnostics.sent_messages)

    # -- configuration ------------------------------------------------------
    def apply_settings(self, settings: OscSettings) -> None:
        settings.validate()
        old = self.settings
        self.settings = settings
        self.protocol = VRChatTrackerProtocol(
            send_positions=settings.send_positions,
            send_rotations=settings.send_rotations,
            wrap_euler_360=settings.wrap_euler_360,
        )
        if (old.host, old.port) != (settings.host, settings.port):
            try:
                new_transport = UdpOscTransport(settings.host, settings.port)
            except Exception as exc:  # pragma: no cover - socket setup failure
                log.error("event=osc_transport_error error=%s", exc)
                self.diagnostics.last_error = str(exc)
            else:
                old_transport = self._transport
                self._transport = new_transport
                close = getattr(old_transport, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception as exc:  # pragma: no cover - defensive cleanup
                        log.warning("event=osc_transport_close_error error=%s", exc)

    def set_enabled(self, enabled: bool) -> None:
        self.settings.enabled = bool(enabled)
        log.info("event=osc_enabled enabled=%s", enabled)

    def set_test_mode(self, enabled: bool) -> None:
        self.settings.test_mode = bool(enabled)
        log.info("event=osc_test_mode enabled=%s", enabled)

    def emergency_stop(self) -> None:
        self._emergency = True
        log.warning("event=osc_emergency_stop")

    def resume(self) -> None:
        self._emergency = False
        log.info("event=osc_resume")

    @property
    def emergency(self) -> bool:
        return self._emergency

    # -- data path ----------------------------------------------------------
    def submit(self, trackers: T.TrackerSet, now: float | None = None) -> None:
        now = self._clock() if now is None else float(now)
        with self._lock:
            if self._latest is not None:
                self.diagnostics.note_dropped()
            self._latest = (trackers, now)

    def pump(self, now: float | None = None) -> int:
        """Perform at most one transmission tick. Returns messages sent."""
        now = self._clock() if now is None else float(now)
        if not self.settings.enabled or self._emergency:
            return 0

        interval = 1.0 / max(1.0, self.settings.rate_hz)
        if self._last_tick and (now - self._last_tick) < interval * 0.9:
            return 0
        self._last_tick = now

        if self.settings.test_mode:
            samples = synthetic_test_samples(now)
            test_mode = True
        else:
            with self._lock:
                latest = self._latest
            if latest is None:
                self.diagnostics.note_frame(now, 0)
                return 0
            tracker_set, submitted_at = latest
            samples = []
            for sample in tracker_set.samples.values():
                age = max(float(sample.age_s), now - float(sample.timestamp))
                if not sample.valid or sample.stale:
                    continue
                if age > self.settings.stale_timeout_s:
                    continue
                samples.append(sample)
            test_mode = False

        messages: list[OscMessage] = self.protocol.messages_for(samples)
        if not messages:
            self.diagnostics.note_frame(now, 0)
            return 0

        sent = 0
        for message in messages:
            try:
                self._transport.send(message.address, message.osc_args)
            except Exception as exc:
                self.diagnostics.record(
                    OscLogEntry(
                        timestamp=now,
                        address=message.address,
                        values=message.values,
                        tracker_id=message.tracker_id,
                        kind=message.kind,
                        role=message.role,
                        ok=False,
                        test_mode=test_mode,
                        error=str(exc),
                    )
                )
                log.error("event=osc_send_error address=%s error=%s", message.address, exc)
                continue
            self.diagnostics.record(
                OscLogEntry(
                    timestamp=now,
                    address=message.address,
                    values=message.values,
                    tracker_id=message.tracker_id,
                    kind=message.kind,
                    role=message.role,
                    ok=True,
                    test_mode=test_mode,
                )
            )
            sent += 1

        self.diagnostics.note_frame(now, sent)
        self._sent_since_reset += sent
        return sent

    def diagnostics_snapshot(self) -> dict:
        snapshot = self.diagnostics.snapshot()
        snapshot.update(
            {
                "enabled": bool(self.settings.enabled),
                "test_mode": bool(self.settings.test_mode),
                "emergency": bool(self._emergency),
                "host": self.settings.host,
                "port": self.settings.port,
                "rate_hz": self.settings.rate_hz,
                "stale_timeout_s": self.settings.stale_timeout_s,
                "running": self.running,
            }
        )
        return snapshot

    # -- thread -------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.pump()
            except Exception as exc:  # never let the OSC thread die silently
                log.exception("event=osc_tick_error error=%s", exc)
                self.diagnostics.last_error = str(exc)
            interval = 1.0 / max(1.0, self.settings.rate_hz)
            self._stop_event.wait(max(0.002, interval * 0.5))
