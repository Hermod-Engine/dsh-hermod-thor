#!/usr/bin/env python3
"""Export a KiCad schematic BOM to CSV and return parsed rows as evidence."""

import csv
import json
import os
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_bom"
LIBRARY_VERSION = "hermod-thor-export-bom@0.1.0"
DEFAULT_FIELDS = "Reference,Value,Footprint,QUANTITY"
DEFAULT_LABELS = "Refs,Value,Footprint,Qty"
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

    kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
    details["kicadCliPath"] = kicad_cli
    if not kicad_cli:
        emit(
            False,
            [{"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."}],
            [
                {
                    "code": "KICAD_MISSING",
                    "message": "kicad-cli is required for BOM export; install KiCad and retry.",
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

    fields = request.get("fields", DEFAULT_FIELDS)
    labels = request.get("labels", DEFAULT_LABELS)
    if not isinstance(fields, str) or not isinstance(labels, str):
        emit(
            False,
            [{"kind": "input", "detail": "fields and labels must be strings."}],
            [{"code": "INVALID_INPUT", "message": "fields and labels must be strings."}],
            details,
        )
        return 2

    output_path = request.get("outputPath")
    if not isinstance(output_path, str) or not output_path.strip():
        output_path = f"{os.path.splitext(project_path)[0]}.bom.csv"
    details["resolvedOutputPath"] = output_path
    if os.path.exists(output_path):
        try:
            os.remove(output_path)
        except OSError:
            pass

    command = [
        kicad_cli,
        "sch",
        "export",
        "bom",
        "--output",
        output_path,
        "--fields",
        fields,
        "--labels",
        labels,
    ]
    if request.get("excludeDnp") is True:
        command.append("--exclude-dnp")
    command.append(project_path)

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
            [{"kind": "kicad_cli", "detail": f"BOM invocation failed: {exc}"}],
            [{"code": "BOM_EXPORT_FAILED", "message": str(exc)}],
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
                    "detail": "kicad-cli sch export bom --output <bom.csv> <schematic>",
                },
            ],
            [
                {
                    "code": "BOM_EXPORT_FAILED",
                    "message": stderr or "kicad-cli did not produce the BOM file.",
                }
            ],
            details,
        )
        return 0

    try:
        with open(output_path, "r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
            handle.seek(0)
            columns = handle.readline().strip()
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "bom", "detail": f"BOM parse failed: {exc}"}],
            [{"code": "BOM_PARSE_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    size = os.path.getsize(output_path)
    details.update(
        {
            "rowCount": len(rows),
            "rows": rows,
            "columns": columns,
            "fields": fields,
            "labels": labels,
        }
    )
    emit(
        True,
        [
            {"kind": "bom", "detail": f"{output_path} ({size} bytes)"},
            {"kind": "count", "detail": f"{len(rows)} BOM row(s)."},
            {"kind": "kicad_cli", "detail": kicad_cli},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
