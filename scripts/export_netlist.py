#!/usr/bin/env python3
"""Export a KiCad schematic netlist in a requested format."""

import json
import os
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_netlist"
LIBRARY_VERSION = "hermod-thor-export-netlist@0.1.0"
FORMATS = ("kicadsexpr", "kicadxml", "cadstar", "orcadpcb2", "spice", "spicemodel", "pads", "allegro")
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)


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
    details = {"projectPath": project_path}
    if not isinstance(project_path, str) or not project_path.strip():
        emit(
            False,
            [{"kind": "input", "detail": "projectPath is required."}],
            [{"code": "INVALID_INPUT", "message": "projectPath must be a non-empty string."}],
            details,
        )
        return 2

    netlist_format = request.get("format", "kicadsexpr")
    if netlist_format not in FORMATS:
        emit(
            False,
            [{"kind": "input", "detail": f"format must be one of {', '.join(FORMATS)}."}],
            [{"code": "INVALID_INPUT", "message": f"Unsupported netlist format: {netlist_format}."}],
            details,
        )
        return 2

    kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
    details["kicadCliPath"] = kicad_cli
    if not kicad_cli:
        emit(
            False,
            [{"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."}],
            [
                {
                    "code": "KICAD_MISSING",
                    "message": "kicad-cli is required for netlist export; install KiCad and retry.",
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

    extension = {
        "kicadxml": "xml",
        "spice": "cir",
        "spicemodel": "lib",
    }.get(netlist_format, "net")
    output_path = request.get("outputPath")
    if not isinstance(output_path, str) or not output_path.strip():
        output_path = f"{os.path.splitext(project_path)[0]}.{extension}"
    details["resolvedOutputPath"] = output_path
    details["format"] = netlist_format
    if os.path.exists(output_path):
        try:
            os.remove(output_path)
        except OSError:
            pass

    command = [
        kicad_cli,
        "sch",
        "export",
        "netlist",
        "--format",
        netlist_format,
        "--output",
        output_path,
        project_path,
    ]

    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - always return evidence
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"netlist invocation failed: {exc}"}],
            [{"code": "NETLIST_EXPORT_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    stderr = (proc.stderr or "").strip()
    details["exitCode"] = proc.returncode
    details["stderr"] = stderr[-2000:]

    if proc.returncode != 0 or not os.path.isfile(output_path):
        emit(
            False,
            [
                {"kind": "kicad_cli", "detail": f"exit code {proc.returncode}"},
                {
                    "kind": "command",
                    "detail": "kicad-cli sch export netlist --format <fmt> --output <file> <schematic>",
                },
            ],
            [
                {
                    "code": "NETLIST_EXPORT_FAILED",
                    "message": stderr or "kicad-cli did not produce the netlist file.",
                }
            ],
            details,
        )
        return 0

    try:
        with open(output_path, "r", encoding="utf-8", errors="replace") as handle:
            line_count = sum(1 for _ in handle)
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "netlist", "detail": f"netlist read failed: {exc}"}],
            [{"code": "NETLIST_EXPORT_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    size = os.path.getsize(output_path)
    details["lineCount"] = line_count
    details["bytes"] = size
    emit(
        True,
        [
            {"kind": "netlist", "detail": f"{output_path} ({size} bytes)"},
            {"kind": "format", "detail": f"{netlist_format}, {line_count} line(s)."},
            {"kind": "kicad_cli", "detail": kicad_cli},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
