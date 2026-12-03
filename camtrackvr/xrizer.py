"""Isolated, official xrizer installation and launch environment helpers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

XRIZER_VERSION = "v0.6"
XRIZER_SHA256 = "9b2105433e48a20f789e20a14113dbd98650afd116bd232419725a4438dd2149"
XRIZER_URL = f"https://github.com/Supreeeme/xrizer/releases/download/{XRIZER_VERSION}/xrizer-v0.6.zip"


def xrizer_base_dir() -> Path:
    return Path.home() / ".local/share/camtrackvr/compat/xrizer"


def xrizer_install_dir() -> Path:
    return xrizer_base_dir() / "current"


def xrizer_metadata_path() -> Path:
    return xrizer_base_dir() / "metadata.json"


def xrizer_previous_dir() -> Path:
    return xrizer_base_dir() / "previous"


def find_xrizer_library(root: str | os.PathLike[str] | None = None) -> Path | None:
    base = xrizer_install_dir() if root is None else Path(root).expanduser()
    for candidate in (
        base / "bin/linux64/vrclient.so",
        base / "xrizer-v0.6/bin/linux64/vrclient.so",
        base / "linux64/vrclient.so",
    ):
        if candidate.is_file():
            return candidate
    matches = sorted(base.rglob("vrclient.so"))
    return matches[0] if matches else None


@dataclass(frozen=True)
class XrizerInfo:
    installed: bool
    version: str | None
    root: str
    library: str | None
    sha256: str | None

    def as_dict(self) -> dict:
        return asdict(self)


def installed_xrizer_info() -> XrizerInfo:
    base = xrizer_base_dir()
    root = xrizer_install_dir()
    metadata: dict = {}
    if xrizer_metadata_path().is_file():
        try:
            metadata = json.loads(xrizer_metadata_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metadata = {}
    library = find_xrizer_library(root)
    zip_sha = None
    if isinstance(metadata.get("archive_sha256"), str):
        zip_sha = metadata["archive_sha256"]
    version = metadata.get("version") or (XRIZER_VERSION if library is not None else None)
    return XrizerInfo(
        installed=library is not None,
        version=str(version) if version else None,
        root=str(root),
        library=str(library) if library else None,
        sha256=zip_sha,
    )


def steamvr_is_running() -> bool:
    if sys.platform != "linux":
        return False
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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def is_linux_x86_64() -> bool:
    return sys.platform.startswith("linux") and os.uname().machine == "x86_64"


def download_archive(destination: Path) -> None:
    request = urllib.request.Request(XRIZER_URL, headers={"User-Agent": "CamTrackVR-Linux"})
    with urllib.request.urlopen(request, timeout=60) as response:
        with destination.open("wb") as stream:
            shutil.copyfileobj(response, stream, length=1024 * 1024)


def _normalise_payload(extracted: Path) -> Path:
    library = sorted(extracted.rglob("bin/linux64/vrclient.so"))
    if len(library) != 1:
        raise RuntimeError("pacote xrizer oficial não contém bin/linux64/vrclient.so único")
    return library[0].parent.parent.parent


def install_xrizer(*, downloader=download_archive) -> XrizerInfo:
    if not is_linux_x86_64():
        raise RuntimeError("xrizer oficial requer Linux x86_64")

    base = xrizer_base_dir()
    base.mkdir(parents=True, exist_ok=True)
    staging_parent = Path(tempfile.mkdtemp(prefix="xrizer-install-", dir=str(base)))
    archive = staging_parent / "xrizer-v0.6.zip"
    extracted = staging_parent / "extracted"
    staged = staging_parent / "current"

    try:
        downloader(archive)
        archive_sha = sha256_file(archive)
        if archive_sha != XRIZER_SHA256:
            raise RuntimeError(
                f"hash SHA-256 inválido: esperado {XRIZER_SHA256}, recebido {archive_sha}"
            )

        extracted.mkdir()
        with zipfile.ZipFile(archive, "r") as archive_zip:
            archive_zip.extractall(extracted)

        payload = _normalise_payload(extracted)
        staged.mkdir()
        for child in payload.iterdir():
            shutil.move(str(child), str(staged / child.name))

        root = xrizer_install_dir()
        previous = xrizer_previous_dir()
        if root.exists():
            if previous.exists():
                shutil.rmtree(previous)
            shutil.move(str(root), str(previous))

        try:
            shutil.move(str(staged), str(root))
        except Exception:
            if previous.exists() and not root.exists():
                shutil.move(str(previous), str(root))
            raise

        metadata = {
            "version": XRIZER_VERSION,
            "source": "https://github.com/Supreeeme/xrizer",
            "archive_url": XRIZER_URL,
            "archive_sha256": archive_sha,
        }
        xrizer_metadata_path().write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _write_isolated_openvrpaths(root)
        return installed_xrizer_info()
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)


def remove_xrizer() -> bool:
    base = xrizer_base_dir()
    removed = False
    for path in (xrizer_install_dir(), xrizer_previous_dir(), xrizer_metadata_path(), base / "openvr_config"):
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
            removed = True
        elif path.is_dir():
            shutil.rmtree(path)
            removed = True
    return removed


def _write_isolated_openvrpaths(root: Path) -> None:
    config_dir = xrizer_base_dir() / "openvr_config"
    openvr_dir = config_dir / "openvr"
    openvr_dir.mkdir(parents=True, exist_ok=True)
    (openvr_dir / "openvrpaths.vrpath").write_text(json.dumps({
        "config": [str(config_dir / "config")],
        "external_drivers": [],
        "jsonid": "vrpathreg",
        "log": [str(config_dir / "logs")],
        "runtime": [str(root)],
        "version": 1,
    }, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")


def build_launch_environment(
    runtime_json: str | os.PathLike[str],
    *,
    xrizer_root: str | os.PathLike[str] | None = None,
) -> dict[str, str]:
    xrizer = Path(xrizer_root).expanduser() if xrizer_root is not None else xrizer_install_dir()
    runtime = Path(runtime_json).expanduser()
    if not find_xrizer_library(xrizer):
        raise RuntimeError("xrizer não está instalado ou vrclient.so não foi encontrado")
    if not runtime.is_file():
        raise RuntimeError(f"runtime OpenXR Monado não encontrado: {runtime}")

    _write_isolated_openvrpaths(xrizer)
    config_dir = xrizer_base_dir() / "openvr_config"
    environment = os.environ.copy()
    environment["VR_OVERRIDE"] = str(xrizer)
    environment["XR_RUNTIME_JSON"] = str(runtime)
    environment["XDG_CONFIG_HOME"] = str(config_dir)

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    pressure_paths: list[str] = [str(xrizer), str(runtime.parent)]
    if runtime_dir:
        pressure_paths.extend((runtime_dir, str(Path(runtime_dir) / "monado_comp_ipc")))
    monado_build = runtime.parent.parent
    while monado_build.name != "build" and monado_build != monado_build.parent:
        monado_build = monado_build.parent
    if monado_build.name == "build":
        pressure_paths.append(str(monado_build))
    environment["PRESSURE_VESSEL_FILESYSTEMS_RW"] = ":".join(dict.fromkeys(pressure_paths))
    return environment
