#!/usr/bin/env python3
"""Export a KiCad PCB to STEP through kicad-cli.

The KiCad-backed branch is intentionally guarded by a toolchain probe: when
kicad-cli is absent the script returns structured KICAD_MISSING evidence
instead of guessing a command that cannot run.
"""

import json
import os
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_step"
LIBRARY_VERSION = "hermod-thor-export-step@0.1.0"
COMMAND_TEMPLATE = "kicad-cli pcb export step --output <out.step> <board.kicad_pcb>"
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)


def locate_kicad_cli(explicit=None):
    """Find kicad-cli on PATH, at an explicit path, or in the macOS app bundle."""
    for candidate in (explicit, os.environ.get("KICAD_CLI_PATH")):
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("kicad-cli")
    if found:
        return found
    for candidate in KICAD_CLI_CANDIDATES:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def emit(passed, evidence, errors, details):
    print(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "passed": passed,
                "tool": TOOL,
                "library_version": LIBRARY_VERSION,
                "evidence": evidence,
                "errors": errors,
                "details": details,
            },
            ensure_ascii=False,
        )
    )


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        emit(
            False,
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            [{"code": "INVALID_INPUT", "message": str(exc)}],
            {},
        )
        return 2

    if not isinstance(request, dict):
        emit(
            False,
            [{"kind": "input", "detail": "request must be a JSON object."}],
            [{"code": "INVALID_INPUT", "message": "request must be a JSON object."}],
            {},
        )
        return 2

    project_path = request.get("projectPath")
    output_path = request.get("outputPath")
    details = {"projectPath": project_path, "outputPath": output_path}

    if not isinstance(project_path, str) or not project_path.strip():
        emit(
            False,
            [{"kind": "input", "detail": "projectPath is required."}],
            [{"code": "INVALID_INPUT", "message": "projectPath must be a non-empty string."}],
            details,
        )
        return 2

    kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
    if not kicad_cli:
        emit(
            False,
            [
                {"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."},
                {"kind": "command", "detail": COMMAND_TEMPLATE},
            ],
            [
                {
                    "code": "KICAD_MISSING",
                    "message": "kicad-cli is required for STEP export; install KiCad and retry.",
                }
            ],
            details,
        )
        return 0

    if not os.path.isfile(project_path):
        emit(
            False,
            [{"kind": "input", "detail": f"Project file not found: {project_path}"}],
            [{"code": "INPUT_NOT_FOUND", "message": f"Project file not found: {project_path}"}],
            details,
        )
        return 0

    output = output_path if isinstance(output_path, str) and output_path.strip() else os.path.splitext(project_path)[0] + ".step"
    details["resolvedOutputPath"] = output

    try:
        proc = subprocess.run(
            [kicad_cli, "pcb", "export", "step", "--output", output, project_path],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - always return evidence
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"export invocation failed: {exc}"}],
            [{"code": "KICAD_EXPORT_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    details["exitCode"] = proc.returncode
    details["stdout"] = stdout[-2000:]
    details["stderr"] = stderr[-2000:]

    if proc.returncode != 0 or not os.path.isfile(output):
        emit(
            False,
            [
                {"kind": "kicad_cli", "detail": f"exit code {proc.returncode}"},
                {"kind": "command", "detail": COMMAND_TEMPLATE},
            ],
            [
                {
                    "code": "KICAD_EXPORT_FAILED",
                    "message": stderr or stdout or "kicad-cli did not produce the STEP file.",
                }
            ],
            details,
        )
        return 0

    size = os.path.getsize(output)
    emit(
        True,
        [
            {"kind": "step", "detail": f"{output} ({size} bytes)"},
            {"kind": "kicad_cli", "detail": kicad_cli},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
