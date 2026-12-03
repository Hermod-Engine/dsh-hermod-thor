#!/usr/bin/env python3
"""Export a KiCad PCB layer drawing to SVG through kicad-cli.

Verified against KiCad 10.0.8: `kicad-cli pcb export svg --mode-single
--layers F.Cu,B.Cu,F.Silkscreen,Edge.Cuts --output <file.svg> <board>`.
When kicad-cli is absent the script returns structured KICAD_MISSING evidence.
"""

import json
import os
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_pcb"
LIBRARY_VERSION = "hermod-thor-export-pcb@0.1.0"
COMMAND_TEMPLATE = (
    "kicad-cli pcb export svg --mode-single "
    "--layers F.Cu,B.Cu,F.Silkscreen,Edge.Cuts --output <out.svg> <board.kicad_pcb>"
)
DEFAULT_LAYERS = "F.Cu,B.Cu,F.Silkscreen,Edge.Cuts"
MAX_SVG_BYTES = 16 * 1024 * 1024
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)


def locate_kicad_cli(explicit=None):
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
    layers = request.get("layers")
    details = {"projectPath": project_path, "outputPath": output_path}
    if not isinstance(project_path, str) or not project_path.strip():
        emit(
            False,
            [{"kind": "input", "detail": "projectPath is required."}],
            [{"code": "INVALID_INPUT", "message": "projectPath must be a non-empty string."}],
            details,
        )
        return 2
    if not isinstance(layers, str) or not layers.strip():
        layers = DEFAULT_LAYERS
    layer_list = [entry.strip() for entry in layers.split(",") if entry.strip()]
    if not layer_list:
        emit(
            False,
            [{"kind": "input", "detail": "layers must list at least one KiCad layer."}],
            [{"code": "INVALID_INPUT", "message": "layers must not be empty."}],
            details,
        )
        return 2
    details["layers"] = layer_list
    details["layerCount"] = len(layer_list)

    if not os.path.isfile(project_path):
        emit(
            False,
            [{"kind": "input", "detail": f"PCB file not found: {project_path}"}],
            [{"code": "PCB_NOT_FOUND", "message": f"PCB file not found: {project_path}"}],
            details,
        )
        return 0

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
                    "message": "kicad-cli is required for PCB drawing export; install KiCad and retry.",
                }
            ],
            details,
        )
        return 0

    if isinstance(output_path, str) and output_path.strip():
        output = output_path
    else:
        output = os.path.splitext(project_path)[0] + "-pcb.svg"
    output_dir = os.path.dirname(output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    details["resolvedOutputPath"] = output

    try:
        proc = subprocess.run(
            [
                kicad_cli,
                "pcb",
                "export",
                "svg",
                "--mode-single",
                "--layers",
                ",".join(layer_list),
                "--output",
                output,
                project_path,
            ],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - always return evidence
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"export invocation failed: {exc}"}],
            [{"code": "PCB_EXPORT_FAILED", "message": str(exc)}],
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
                    "code": "PCB_EXPORT_FAILED",
                    "message": stderr or stdout or "kicad-cli did not produce the SVG file.",
                }
            ],
            details,
        )
        return 0

    size = os.path.getsize(output)
    details["bytes"] = size
    details["svgPath"] = output
    if size > MAX_SVG_BYTES:
        emit(
            False,
            [{"kind": "pcb_svg", "detail": f"{output} exceeds {MAX_SVG_BYTES} bytes"}],
            [
                {
                    "code": "PCB_EXPORT_FAILED",
                    "message": f"PCB SVG is too large ({size} bytes).",
                }
            ],
            details,
        )
        return 0

    emit(
        True,
        [
            {"kind": "pcb_svg", "detail": f"{output} ({size} bytes)"},
            {"kind": "kicad_cli", "detail": kicad_cli},
            {"kind": "layers", "detail": ",".join(layer_list)},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
