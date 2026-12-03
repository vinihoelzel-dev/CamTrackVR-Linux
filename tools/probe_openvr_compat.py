#!/usr/bin/env python3
"""Read-only compatibility probe for the OpenXR/OpenVR bridge path."""

from __future__ import annotations

import argparse
import json

from camtrackvr.openvr_compat import probe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Verifica Monado, xrizer e OpenComposite sem iniciar SteamVR ou jogos. "
            "Nunca modifica runtime, registro ou arquivos de instalação."
        )
    )
    parser.add_argument("--runtime-json", help="arquivo openxr_monado-dev.json a verificar")
    parser.add_argument("--json", action="store_true", help="emitir saída JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = probe(args.runtime_json)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        return 0

    print("CamTrackVR OpenVR compatibility probe")
    print(f"Platform: {report.platform}")
    print(f"SteamVR running: {'yes' if report.steamvr_running else 'no'}")
    for item in (
        report.monado_runtime,
        report.monado_service,
        report.xrizer,
        report.opencomposite,
    ):
        marker = "OK" if item.ok else "MISSING"
        print(f"- [{marker}] {item.name}: {item.detail}")

    if report.steamvr_running:
        print("\nBlocked: stop vrserver, vrmonitor and vrcompositor before a bridge test.")
    elif report.monado_runtime.ok and report.monado_service.ok:
        print("\nNative OpenXR prerequisites are present.")
        if report.xrizer.ok or report.opencomposite.ok:
            print("A bridge appears to be present, but this probe is not an execution test.")
        else:
            print("No xrizer/OpenComposite installation was found.")
    else:
        print("\nNative Monado prerequisites are incomplete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
