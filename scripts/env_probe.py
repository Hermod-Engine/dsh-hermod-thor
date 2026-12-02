#!/usr/bin/env python3
"""Report the local electrical toolchain as one JSON evidence object.

Reads a JSON object on stdin (currently unused), writes one JSON object on
stdout. Never exits non-zero for a domain result: a missing KiCad installation
is evidence, not a crash.
"""

import contextlib
import importlib.util
import io
import json
import os
import platform
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_check_environment"
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)


def locate_kicad_cli():
    """Find kicad-cli on PATH, via KICAD_CLI_PATH, or in the macOS app bundle."""
    explicit = os.environ.get("KICAD_CLI_PATH")
    if explicit:
        resolved = shutil.which(explicit)
        if resolved:
            return resolved
        if os.path.isfile(explicit) and os.access(explicit, os.X_OK):
            return explicit
    found = shutil.which("kicad-cli")
    if found:
        return found
    for candidate in KICAD_CLI_CANDIDATES:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def probe_kicad_cli():
    path = locate_kicad_cli()
    if not path:
        return {"present": False, "path": None, "version": None}
    try:
        proc = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip()
        return {
            "present": True,
            "path": path,
            "version": raw.splitlines()[0] if raw else "unknown",
            "exit_code": proc.returncode,
        }
    except Exception as exc:  # noqa: BLE001 - probe must never crash the gate
        return {"present": True, "path": path, "version": None, "error": str(exc)}


def probe_pcbnew():
    try:
        spec = importlib.util.find_spec("pcbnew")
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "version": None, "error": str(exc)}
    if spec is None:
        return {"present": False, "version": None}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            import pcbnew  # type: ignore[import-not-found]
        version = getattr(pcbnew, "Version", lambda: "unknown")()
        return {"present": True, "version": str(version)}
    except Exception as exc:  # noqa: BLE001
        return {"present": True, "version": None, "error": str(exc)}


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "passed": False,
                    "tool": TOOL,
                    "library_version": "unknown",
                    "evidence": [{"kind": "input", "detail": "stdin was not valid JSON."}],
                    "errors": [{"code": "INVALID_INPUT", "message": str(exc)}],
                    "details": {},
                },
                ensure_ascii=False,
            )
        )
        return 2

    python_version = platform.python_version()
    kicad_cli = probe_kicad_cli()
    pcbnew = probe_pcbnew()
    capabilities = {
        "kicad_cli": bool(kicad_cli["present"]),
        "pcbnew": bool(pcbnew["present"]),
    }
    passed = capabilities["kicad_cli"] or capabilities["pcbnew"]

    errors = []
    if not passed:
        errors.append(
            {
                "code": "KICAD_MISSING",
                "message": "Neither kicad-cli nor pcbnew is available; KiCad-backed tools cannot run.",
            }
        )

    kicad_detail = (
        f"kicad-cli {kicad_cli['version']} at {kicad_cli['path']}"
        if kicad_cli["present"]
        else "kicad-cli not found on PATH"
    )
    pcbnew_detail = (
        f"pcbnew {pcbnew['version']}" if pcbnew["present"] else "pcbnew module not importable"
    )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "passed": passed,
        "tool": TOOL,
        "library_version": (
            f"python={python_version}; "
            f"kicad-cli={kicad_cli['version'] or 'missing'}; "
            f"pcbnew={pcbnew['version'] or 'missing'}"
        ),
        "evidence": [
            {"kind": "python", "detail": f"Python {python_version} at {sys.executable}"},
            {"kind": "kicad_cli", "detail": kicad_detail},
            {"kind": "pcbnew", "detail": pcbnew_detail},
            {"kind": "platform", "detail": platform.platform()},
        ],
        "errors": errors,
        "details": {
            "capabilities": capabilities,
            "python": {"version": python_version, "executable": sys.executable},
            "kicad_cli": kicad_cli,
            "pcbnew": pcbnew,
        },
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
