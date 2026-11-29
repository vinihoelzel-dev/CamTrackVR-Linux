"""OSC diagnostics: bounded log of the last generated/sent messages."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class OscLogEntry:
    timestamp: float
    address: str
    values: tuple[float, float, float]
    tracker_id: int
    kind: str
    role: str
    ok: bool
    test_mode: bool = False
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "time": self.timestamp,
            "address": self.address,
            "x": round(self.values[0], 4),
            "y": round(self.values[1], 4),
            "z": round(self.values[2], 4),
            "tracker_id": self.tracker_id,
            "kind": self.kind,
            "role": self.role,
            "ok": self.ok,
            "test_mode": self.test_mode,
            "error": self.error,
        }


class OscDiagnostics:
    def __init__(self, max_entries: int = 300) -> None:
        self._lock = threading.Lock()
        self._entries: deque[OscLogEntry] = deque(maxlen=max_entries)
        self.sent_messages = 0
        self.sent_frames = 0
        self.errors = 0
        self.skipped_no_data = 0
        self.dropped_updates = 0
        self.last_send_time = 0.0
        self.last_error = ""
        self.effective_rate = 0.0
        self._last_frame_time = 0.0

    def record(self, entry: OscLogEntry) -> None:
        with self._lock:
            self._entries.append(entry)
            if entry.ok:
                self.sent_messages += 1
                self.last_send_time = entry.timestamp
            else:
                self.errors += 1
                self.last_error = entry.error

    def note_frame(self, now: float, message_count: int) -> None:
        with self._lock:
            if message_count <= 0:
                self.skipped_no_data += 1
                return
            if self._last_frame_time > 0:
                delta = now - self._last_frame_time
                if delta > 1e-6:
                    instantaneous = 1.0 / delta
                    self.effective_rate = (
                        instantaneous if self.effective_rate <= 0 else
                        self.effective_rate * 0.9 + instantaneous * 0.1
                    )
            self._last_frame_time = now
            self.sent_frames += 1

    def note_dropped(self) -> None:
        with self._lock:
            self.dropped_updates += 1

    def recent(self, count: int = 8) -> list[OscLogEntry]:
        with self._lock:
            return list(self._entries)[-count:]

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "sent_messages": self.sent_messages,
                "sent_frames": self.sent_frames,
                "errors": self.errors,
                "skipped_no_data": self.skipped_no_data,
                "dropped_updates": self.dropped_updates,
                "last_send_time": self.last_send_time,
                "last_error": self.last_error,
                "effective_rate": self.effective_rate,
                "recent": [e.to_dict() for e in list(self._entries)[-10:]],
            }

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
