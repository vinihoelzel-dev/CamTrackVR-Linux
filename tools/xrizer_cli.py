#!/usr/bin/env python3
"""CamTrackVR xrizer installation and launch helper."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from camtrackvr.xrizer import (
    XRIZER_VERSION,
    build_launch_environment,
    installed_xrizer_info,
    remove_xrizer,
    steamvr_is_running,
    install_xrizer,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Gerencia xrizer isolado no usuário")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install")
    sub.add_parser("check")
    sub.add_parser("remove")

    launch = sub.add_parser("launch")
    launch.add_argument("--runtime-json", required=True)
    launch.add_argument("--allow-steamvr", action="store_true", help=argparse.SUPPRESS)
    launch.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.action == "install":
        try:
            info = install_xrizer()
        except Exception as exc:
            print(f"error: falha na instalação do xrizer: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(info.as_dict(), ensure_ascii=False, indent=2))
        return 0

    if args.action == "remove":
        removed = remove_xrizer()
        print("xrizer removido." if removed else "xrizer não estava instalado.")
        return 0

    if args.action == "check":
        info = installed_xrizer_info()
        print(json.dumps({
            "expected_version": XRIZER_VERSION,
            "steamvr_running": steamvr_is_running(),
            **info.as_dict(),
        }, ensure_ascii=False, indent=2))
        return 0

    if args.action == "launch":
        if steamvr_is_running() and not args.allow_steamvr:
            print("error: SteamVR está em execução; interrompa vrserver/vrmonitor/vrcompositor antes do teste.", file=sys.stderr)
            return 2
        command = list(args.command)
        if command and command[0] == "--":
            command = command[1:]
        if not command:
            print("error: informe o executável/jogo após --", file=sys.stderr)
            return 2
        try:
            environment = build_launch_environment(args.runtime_json)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print("Launch xrizer/Monado:")
        print("  VR_OVERRIDE=" + environment["VR_OVERRIDE"])
        print("  XR_RUNTIME_JSON=" + environment["XR_RUNTIME_JSON"])
        print("  PRESSURE_VESSEL_FILESYSTEMS_RW=" + environment["PRESSURE_VESSEL_FILESYSTEMS_RW"])
        subprocess.run(command, env=environment, check=False)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
