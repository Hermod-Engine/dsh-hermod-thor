#!/usr/bin/env python3
"""Export a KiCad manufacturing package through kicad-cli.

Verified against KiCad 10.0.8:
  kicad-cli pcb export gerbers --output <dir> --layers <layers> <board>
  kicad-cli pcb export drill --output <dir> <board>
  kicad-cli pcb export pos --format csv --units mm --output <file> <board>

The script returns one evidence envelope with the produced files, byte sizes,
drill/gerber counts, and parsed position rows. When kicad-cli is absent it
returns structured KICAD_MISSING evidence instead of fabricating output.
"""

import csv
import json
import os
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_manufacturing"
LIBRARY_VERSION = "hermod-thor-export-manufacturing@0.1.0"
COMMAND_TEMPLATE = (
    "kicad-cli pcb export gerbers|drill|pos --output <dir> <board.kicad_pcb>"
)
DEFAULT_LAYERS = "F.Cu,B.Cu,F.Silkscreen,F.Mask,Edge.Cuts"
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_POSITION_BYTES = 16 * 1024 * 1024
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


def fail(code, message, evidence, details, exit_code=0):
    emit(False, evidence, [{"code": code, "message": message}], details)
    return exit_code


def run_command(command, timeout=240):
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc, None
    except Exception as exc:  # noqa: BLE001 - always return evidence
        return None, exc


def collect_files(directory):
    files = []
    total = 0
    if not os.path.isdir(directory):
        return files, total
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        size = os.path.getsize(path)
        files.append({"name": name, "path": path, "bytes": size})
        total += size
    return files, total


def read_position(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = list(reader.fieldnames or [])
        rows = list(reader)
    side_counts = {"top": 0, "bottom": 0}
    for row in rows:
        side = str(row.get("Side", "")).strip().lower()
        if side in side_counts:
            side_counts[side] += 1
    return headers, rows, side_counts


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        return fail(
            "INVALID_INPUT",
            str(exc),
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            {},
            2,
        )

    if not isinstance(request, dict):
        return fail(
            "INVALID_INPUT",
            "request must be a JSON object.",
            [{"kind": "input", "detail": "request must be a JSON object."}],
            {},
            2,
        )

    project_path = request.get("projectPath")
    output_dir = request.get("outputDir")
    layers = request.get("layers")
    details = {"projectPath": project_path, "outputDir": output_dir}
    if not isinstance(project_path, str) or not project_path.strip():
        return fail(
            "INVALID_INPUT",
            "projectPath must be a non-empty string.",
            [{"kind": "input", "detail": "projectPath is required."}],
            details,
            2,
        )
    if not isinstance(layers, str) or not layers.strip():
        layers = DEFAULT_LAYERS
    layer_list = [entry.strip() for entry in layers.split(",") if entry.strip()]
    if not layer_list:
        return fail(
            "INVALID_INPUT",
            "layers must not be empty.",
            [{"kind": "input", "detail": "layers must list at least one KiCad layer."}],
            details,
            2,
        )
    details["layers"] = layer_list

    if not os.path.isfile(project_path):
        return fail(
            "PCB_NOT_FOUND",
            f"PCB file not found: {project_path}",
            [{"kind": "input", "detail": f"PCB file not found: {project_path}"}],
            details,
        )

    kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
    if not kicad_cli:
        return fail(
            "KICAD_MISSING",
            "kicad-cli is required for manufacturing export; install KiCad and retry.",
            [
                {"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."},
                {"kind": "command", "detail": COMMAND_TEMPLATE},
            ],
            details,
        )

    if isinstance(output_dir, str) and output_dir.strip():
        resolved_output = output_dir
    else:
        resolved_output = os.path.splitext(project_path)[0] + "-manufacturing"
    gerber_dir = os.path.join(resolved_output, "gerber")
    drill_dir = os.path.join(resolved_output, "drill")
    os.makedirs(gerber_dir, exist_ok=True)
    os.makedirs(drill_dir, exist_ok=True)
    position_path = os.path.join(resolved_output, "position.csv")
    details["resolvedOutputDir"] = resolved_output

    commands = {
        "gerber": [
            kicad_cli,
            "pcb",
            "export",
            "gerbers",
            "--output",
            gerber_dir,
            "--layers",
            ",".join(layer_list),
            project_path,
        ],
        "drill": [
            kicad_cli,
            "pcb",
            "export",
            "drill",
            "--output",
            drill_dir,
            project_path,
        ],
        "position": [
            kicad_cli,
            "pcb",
            "export",
            "pos",
            "--format",
            "csv",
            "--units",
            "mm",
            "--output",
            position_path,
            project_path,
        ],
    }
    error_codes = {
        "gerber": "GERBER_EXPORT_FAILED",
        "drill": "DRILL_EXPORT_FAILED",
        "position": "POSITION_EXPORT_FAILED",
    }
    for phase in ("gerber", "drill", "position"):
        proc, failure = run_command(commands[phase])
        if failure is not None:
            details["failedPhase"] = phase
            return fail(
                error_codes[phase],
                f"{phase} export invocation failed: {failure}",
                [{"kind": "kicad_cli", "detail": str(failure)}],
                details,
            )
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        details[f"{phase}ExitCode"] = proc.returncode
        if proc.returncode != 0:
            details["failedPhase"] = phase
            details["stderr"] = stderr[-2000:]
            return fail(
                error_codes[phase],
                stderr or stdout or f"kicad-cli {phase} export failed.",
                [
                    {"kind": "kicad_cli", "detail": f"{phase} exit code {proc.returncode}"},
                    {"kind": "command", "detail": " ".join(commands[phase][:5])},
                ],
                details,
            )

    gerber_files, gerber_bytes = collect_files(gerber_dir)
    drill_files, drill_bytes = collect_files(drill_dir)
    if not os.path.isfile(position_path):
        details["failedPhase"] = "position"
        return fail(
            "POSITION_EXPORT_FAILED",
            "kicad-cli did not produce the position CSV.",
            [{"kind": "position", "detail": position_path}],
            details,
        )
    position_bytes = os.path.getsize(position_path)
    if position_bytes > MAX_POSITION_BYTES:
        return fail(
            "POSITION_EXPORT_FAILED",
            f"Position file is too large ({position_bytes} bytes).",
            [{"kind": "position", "detail": f"{position_path} exceeds {MAX_POSITION_BYTES} bytes"}],
            details,
        )

    try:
        headers, rows, side_counts = read_position(position_path)
    except Exception as exc:  # noqa: BLE001
        return fail(
            "POSITION_EXPORT_FAILED",
            f"Position CSV could not be parsed: {exc}",
            [{"kind": "position", "detail": position_path}],
            details,
        )

    total_bytes = gerber_bytes + drill_bytes + position_bytes
    edge_cuts = any("edge_cuts" in entry["name"].lower() for entry in gerber_files)
    position = {
        "path": position_path,
        "bytes": position_bytes,
        "rowCount": len(rows),
        "sideCounts": side_counts,
    }
    details["gerber"] = {
        "directory": gerber_dir,
        "files": gerber_files,
        "fileCount": len(gerber_files),
        "bytes": gerber_bytes,
        "edgeCuts": edge_cuts,
    }
    details["drill"] = {
        "directory": drill_dir,
        "files": drill_files,
        "fileCount": len(drill_files),
        "bytes": drill_bytes,
    }
    details["position"] = position
    details["totalBytes"] = total_bytes

    problems = []
    if len(gerber_files) == 0:
        problems.append(("MANUFACTURING_EMPTY", "No Gerber files were produced."))
    if not edge_cuts:
        problems.append(("MANUFACTURING_EMPTY", "No Edge.Cuts Gerber was produced."))
    if len(drill_files) == 0:
        problems.append(("MANUFACTURING_EMPTY", "No drill files were produced."))
    if len(rows) == 0:
        problems.append(("MANUFACTURING_EMPTY", "The position file has no component rows."))
    if total_bytes > MAX_TOTAL_BYTES:
        problems.append(
            ("MANUFACTURING_EMPTY", f"Package exceeds {MAX_TOTAL_BYTES} bytes.")
        )
    if problems:
        return fail(
            problems[0][0],
            problems[0][1],
            [{"kind": "package", "detail": message} for _, message in problems],
            details,
        )

    emit(
        True,
        [
            {"kind": "gerber", "detail": f"{len(gerber_files)} files ({gerber_bytes} bytes)"},
            {"kind": "drill", "detail": f"{len(drill_files)} files ({drill_bytes} bytes)"},
            {
                "kind": "position",
                "detail": f"{len(rows)} rows ({position_bytes} bytes, top {side_counts['top']} / bottom {side_counts['bottom']})",
            },
            {"kind": "package", "detail": f"{resolved_output} ({total_bytes} bytes)"},
            {"kind": "kicad_cli", "detail": kicad_cli},
            {"kind": "layers", "detail": ",".join(layer_list)},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
