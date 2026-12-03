import json

from camtrackvr.openvr_compat import (
    CompatProbe,
    CompatReport,
    find_runtime,
    ready_for_native_openxr,
    ready_for_openvr_bridge,
)


def test_find_runtime_accepts_complete_monado_json(tmp_path):
    runtime = tmp_path / "openxr.json"
    runtime.write_text(json.dumps({
        "file_format_version": "1.0.0",
        "runtime": {
            "name": "Monado",
            "library_path": "./libopenxr_monado.so",
        },
    }), encoding="utf-8")

    ok, detail = find_runtime(runtime)

    assert ok is True
    assert detail == str(runtime)


def test_find_runtime_rejects_missing_or_invalid_file(tmp_path):
    missing = tmp_path / "missing.json"

    ok, detail = find_runtime(missing)

    assert ok is False
    assert "não encontrado" in detail


def test_find_runtime_rejects_incomplete_json(tmp_path):
    runtime = tmp_path / "openxr.json"
    runtime.write_text(json.dumps({"runtime": {"name": "Incomplete"}}), encoding="utf-8")

    ok, detail = find_runtime(runtime)

    assert ok is False
    assert "incompleto" in detail


def _report(*, steamvr=False, bridge=False):
    ok = CompatProbe("test", True, "present")
    missing = CompatProbe("test", False, "missing")
    return CompatReport(
        platform="linux",
        steamvr_running=steamvr,
        monado_runtime=ok,
        monado_service=ok,
        xrizer=ok if bridge else missing,
        opencomposite=missing,
    )


def test_native_openxr_requires_runtime_and_service():
    assert ready_for_native_openxr(_report()) is True


def test_openvr_bridge_is_blocked_while_steamvr_runs():
    report = _report(steamvr=True, bridge=True)

    assert ready_for_openvr_bridge(report) is False


def test_openvr_bridge_requires_native_prerequisites_and_bridge():
    assert ready_for_openvr_bridge(_report(bridge=True)) is True
    assert ready_for_openvr_bridge(_report(bridge=False)) is False
