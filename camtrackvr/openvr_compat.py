"""Safe discovery helpers for OpenVR/OpenComposite/xrizer compatibility.

This module intentionally does not start SteamVR or install or replace runtime
files.  It is a read-only probe used before an explicitly requested launch.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class CompatProbe:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class CompatReport:
    platform: str
    steamvr_running: bool
    monado_runtime: CompatProbe
    monado_service: CompatProbe
    xrizer: CompatProbe
    opencomposite: CompatProbe

    def as_dict(self) -> dict:
        return {
            "platform": self.platform,
            "steamvr_running": self.steamvr_running,
            "monado_runtime": asdict(self.monado_runtime),
            "monado_service": asdict(self.monado_service),
            "xrizer": asdict(self.xrizer),
            "opencomposite": asdict(self.opencomposite),
        }


RUNTIME_OVERRIDE = "XR_RUNTIME_JSON"


def _candidate_paths(environment_names: Iterable[str], relative_roots: Iterable[Path]) -> list[Path]:
    candidates: list[Path] = []
    for name in environment_names:
        value = os.environ.get(name)
        if value:
            candidates.append(Path(value).expanduser())
    candidates.extend(Path(path).expanduser() for path in relative_roots)
    return list(dict.fromkeys(candidates))


def find_runtime(runtime_json: str | os.PathLike[str] | None = None) -> tuple[bool, str]:
    value = str(runtime_json or os.environ.get(RUNTIME_OVERRIDE) or "")
    if not value:
        return False, f"{RUNTIME_OVERRIDE} não definido"

    path = Path(value).expanduser()
    if not path.is_file():
        return False, f"runtime JSON não encontrado: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"runtime JSON inválido: {path}: {exc}"

    runtime = data.get("runtime")
    if not isinstance(runtime, dict):
        return False, f"runtime JSON sem objeto 'runtime': {path}"
    name = runtime.get("name")
    library = runtime.get("library_path")
    if not name or not library:
        return False, f"runtime JSON incompleto: name/library_path ausentes: {path}"
    return True, str(path)


def find_monado_service() -> tuple[bool, str]:
    candidates = _candidate_paths(
        ("MONADO_SERVICE",),
        (
            Path.home() / "src/monado-phone/build/src/xrt/targets/service/monado-service",
            Path("/usr/bin/monado-service"),
        ),
    )
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return True, str(path)
    return False, "monado-service não encontrado em ~/src/monado-phone/build ou /usr/bin"


def _find_bridge(name: str, environment_names: tuple[str, ...], markers: tuple[str, ...]) -> tuple[bool, str]:
    roots = (
        Path.home() / ".local/share" / name,
        Path.home() / ".local/share/Steam/steamapps/common" / name,
        Path.home() / "src" / name,
    )
    candidates = _candidate_paths(environment_names, roots)
    for candidate in candidates:
        if candidate.is_file():
            return True, str(candidate)
        if candidate.is_dir():
            for marker in markers:
                matches = sorted(candidate.rglob(marker))
                if matches:
                    return True, str(matches[0])
    return False, f"{name}: nenhuma instalação ou arquivo de bridge encontrado"


def find_xrizer() -> tuple[bool, str]:
    isolated = Path.home() / ".local/share/camtrackvr/compat/xrizer/current/bin/linux64/vrclient.so"
    if isolated.is_file():
        return True, str(isolated)
    return _find_bridge("xrizer", ("XRIZER_ROOT", "XRIZER_PATH"), ("libxrizer*.so", "xrizer.json", "openvr_api.dll", "vrclient.so"))


def find_opencomposite() -> tuple[bool, str]:
    return _find_bridge("OpenComposite", ("OPENCOMPOSITE_ROOT", "OPENCOMPOSITE_PATH"), ("libopencomposite*.so", "opencomposite.json", "openvr_api.dll"))


def steamvr_is_running() -> bool:
    if sys.platform != "linux":
        return False
    for name in ("vrserver", "vrmonitor", "vrcompositor"):
        if shutil.which(name) is not None:
            # shutil.which only proves an executable exists; process detection
            # is deliberately handled below by /proc to avoid shell injection.
            pass
    try:
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit():
                continue
            try:
                comm = (proc / "comm").read_text(encoding="utf-8").strip()
            except (OSError, PermissionError):
                continue
            if comm in {"vrserver", "vrmonitor", "vrcompositor"}:
                return True
    except OSError:
        return False
    return False


def probe(runtime_json: str | os.PathLike[str] | None = None) -> CompatReport:
    runtime_ok, runtime_detail = find_runtime(runtime_json)
    service_ok, service_detail = find_monado_service()
    xrizer_ok, xrizer_detail = find_xrizer()
    opencomposite_ok, opencomposite_detail = find_opencomposite()
    return CompatReport(
        platform=sys.platform,
        steamvr_running=steamvr_is_running(),
        monado_runtime=CompatProbe("Monado runtime", runtime_ok, runtime_detail),
        monado_service=CompatProbe("Monado service", service_ok, service_detail),
        xrizer=CompatProbe("xrizer", xrizer_ok, xrizer_detail),
        opencomposite=CompatProbe("OpenComposite", opencomposite_ok, opencomposite_detail),
    )


def ready_for_native_openxr(report: CompatReport) -> bool:
    return report.monado_runtime.ok and report.monado_service.ok


def ready_for_openvr_bridge(report: CompatReport) -> bool:
    if report.steamvr_running:
        return False
    return ready_for_native_openxr(report) and (report.xrizer.ok or report.opencomposite.ok)
