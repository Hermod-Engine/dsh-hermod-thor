#!/usr/bin/env python3
"""Run KiCad ERC or DRC and return structured violation evidence.

Uses `kicad-cli --format json` so the report is machine-readable. Error-level
violations and unconnected items fail the check; warnings and exclusions are
reported as evidence only.
"""

import json
import math
import os
import re
import shutil
import subprocess
import sys

SCHEMA_VERSION = "thor.evidence.v1"
LIBRARY_VERSION = "hermod-thor-kicad-check@0.1.0"
KINDS = ("erc", "drc")
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)


def emit(passed, tool, evidence, errors, details):
    print(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "passed": passed,
                "tool": tool,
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


def command_for(kind, cli, output, project):
    if kind == "erc":
        return [cli, "sch", "erc", "--format", "json", "--severity-all", "--output", output, project]
    return [cli, "pcb", "drc", "--format", "json", "--severity-all", "--output", output, project]


REF_PATTERN = re.compile(r"\b[A-Z]{1,4}\d+\b")
NET_PATTERN = re.compile(r"\[([^\[\],]+)\]")


def refs_from_text(text):
    if not isinstance(text, str):
        return []
    return sorted(set(REF_PATTERN.findall(text)))


def nets_from_text(text):
    if not isinstance(text, str):
        return []
    nets = []
    for match in NET_PATTERN.findall(text):
        value = match.strip()
        if value and " " not in value:
            nets.append(value)
    return sorted(set(nets))



def tokenize_sexpr(text):
    tokens = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char in "()":
            tokens.append(char)
            index += 1
            continue
        if char == '"':
            index += 1
            buffer = []
            while index < length and text[index] != '"':
                if text[index] == "\\" and index + 1 < length:
                    buffer.append(text[index + 1])
                    index += 2
                else:
                    buffer.append(text[index])
                    index += 1
            index += 1
            tokens.append("".join(buffer))
            continue
        buffer = []
        while index < length and not text[index].isspace() and text[index] not in "()":
            buffer.append(text[index])
            index += 1
        tokens.append("".join(buffer))
    return tokens


def parse_sexpr(text):
    tokens = tokenize_sexpr(text)
    position = 0

    def read():
        nonlocal position
        token = tokens[position]
        position += 1
        if token == "(":
            items = []
            while position < len(tokens) and tokens[position] != ")":
                items.append(read())
            position += 1
            return items
        return token

    if not tokens:
        raise ValueError("empty s-expression")
    return read()


def child(node, head):
    if not isinstance(node, list):
        return None
    for item in node:
        if isinstance(item, list) and item and item[0] == head:
            return item
    return None


def children(node, head):
    if not isinstance(node, list):
        return []
    return [item for item in node if isinstance(item, list) and item and item[0] == head]


def scalar(node):
    if isinstance(node, list) and len(node) > 1 and isinstance(node[1], str):
        return node[1]
    return None


def atom_float(node, index):
    if not isinstance(node, list) or len(node) <= index:
        return None
    try:
        return float(node[index])
    except (TypeError, ValueError):
        return None


def property_value(node, name):
    for prop in children(node, "property"):
        if len(prop) > 2 and prop[1] == name and isinstance(prop[2], str):
            return prop[2]
    return None


def parse_pcb(path):
    maps = {"padsByUuid": {}, "footprintsByUuid": {}, "pads": []}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            document = parse_sexpr(handle.read())
    except Exception:  # noqa: BLE001 - DRC still works without pad mapping
        return maps
    for footprint in children(document, "footprint"):
        reference = property_value(footprint, "Reference")
        if reference is None:
            for text_node in children(footprint, "fp_text"):
                if len(text_node) > 2 and text_node[1] == "reference" and isinstance(text_node[2], str):
                    reference = text_node[2]
        at = child(footprint, "at")
        fx = atom_float(at, 1)
        fy = atom_float(at, 2)
        angle = atom_float(at, 3) or 0.0
        footprint_uuid = scalar(child(footprint, "uuid"))
        if reference is not None and footprint_uuid is not None:
            maps["footprintsByUuid"][footprint_uuid] = reference
        if reference is None or fx is None or fy is None:
            continue
        theta = math.radians(angle)
        cos = math.cos(theta)
        sin = math.sin(theta)
        for pad in children(footprint, "pad"):
            number = scalar(pad)
            pad_at = child(pad, "at")
            dx = atom_float(pad_at, 1) or 0.0
            dy = atom_float(pad_at, 2) or 0.0
            net_node = child(pad, "net")
            net = (
                net_node[2]
                if net_node is not None
                and len(net_node) > 2
                and isinstance(net_node[2], str)
                else None
            )
            pad_uuid = scalar(child(pad, "uuid"))
            entry = {
                "ref": reference,
                "pin": number,
                "net": net,
                "x": round(fx + dx * cos - dy * sin, 4),
                "y": round(fy + dx * sin + dy * cos, 4),
            }
            maps["pads"].append(entry)
            if pad_uuid is not None:
                maps["padsByUuid"][pad_uuid] = entry
    return maps


def map_pcb_item(item, pcb):
    if pcb is None or not isinstance(item, dict):
        return None
    uuid = item.get("uuid")
    if isinstance(uuid, str):
        pad = pcb["padsByUuid"].get(uuid)
        if pad is not None:
            return pad
        reference = pcb["footprintsByUuid"].get(uuid)
        if reference is not None:
            return {"ref": reference, "pin": None, "net": None}
    pos = item.get("pos")
    if not isinstance(pos, dict):
        return None
    x = pos.get("x")
    y = pos.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    candidates = [
        pad
        for pad in pcb["pads"]
        if math.hypot(pad["x"] - x, pad["y"] - y) <= 0.05
    ]
    if not candidates:
        return None
    item_nets = set(nets_from_text(item.get("description", "")))
    preferred = [pad for pad in candidates if pad.get("net") in item_nets]
    return (preferred or candidates)[0]

def normalize_items(raw_items, pcb=None):
    items = []
    refs = set()
    nets = set()
    if not isinstance(raw_items, list):
        return items, sorted(refs), sorted(nets)
    for item in raw_items:
        if not isinstance(item, dict):
            items.append(item)
            continue
        description = item.get("description", "")
        item_refs = refs_from_text(description) or refs_from_text(item.get("refDes"))
        item_nets = nets_from_text(description)
        mapped = map_pcb_item(item, pcb)
        if mapped is not None:
            if isinstance(mapped.get("ref"), str):
                item_refs = sorted(set(item_refs) | {mapped["ref"]})
            if isinstance(mapped.get("net"), str):
                item_nets = sorted(set(item_nets) | {mapped["net"]})
        refs.update(item_refs)
        nets.update(item_nets)
        enriched = dict(item)
        if item_refs:
            enriched["refs"] = item_refs
        if item_nets:
            enriched["nets"] = item_nets
        if mapped is not None:
            if isinstance(mapped.get("ref"), str):
                enriched["ref"] = mapped["ref"]
            if isinstance(mapped.get("pin"), str):
                enriched["pin"] = mapped["pin"]
            if isinstance(mapped.get("net"), str):
                enriched["net"] = mapped["net"]
        items.append(enriched)
    return items, sorted(refs), sorted(nets)


def normalize_violation(kind, raw, index, pcb=None):
    severity = raw.get("severity", "unknown") if isinstance(raw, dict) else "unknown"
    violation_type = raw.get("type", "unknown") if isinstance(raw, dict) else "unknown"
    description = raw.get("description", "") if isinstance(raw, dict) else str(raw)
    items, refs, nets = normalize_items(
        raw.get("items", []) if isinstance(raw, dict) else [], pcb
    )
    refs = sorted(set(refs) | set(refs_from_text(description)))
    nets = sorted(set(nets) | set(nets_from_text(description)))
    return {
        "kind": kind,
        "index": index,
        "severity": severity,
        "type": violation_type,
        "description": description,
        "items": items,
        "refs": refs,
        "nets": nets,
    }


def main() -> int:
    raw_input = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw_input)
    except json.JSONDecodeError as exc:
        emit(
            False,
            "thor_kicad_check",
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            [{"code": "INVALID_INPUT", "message": str(exc)}],
            {},
        )
        return 2

    if not isinstance(request, dict):
        emit(
            False,
            "thor_kicad_check",
            [{"kind": "input", "detail": "request must be a JSON object."}],
            [{"code": "INVALID_INPUT", "message": "request must be a JSON object."}],
            {},
        )
        return 2

    kind = request.get("kind")
    if kind not in KINDS:
        emit(
            False,
            "thor_kicad_check",
            [{"kind": "input", "detail": "kind must be erc or drc."}],
            [{"code": "INVALID_INPUT", "message": "kind must be erc or drc."}],
            {},
        )
        return 2

    tool = f"thor_run_{kind}"
    project_path = request.get("projectPath")
    details = {"kind": kind, "projectPath": project_path}
    if not isinstance(project_path, str) or not project_path.strip():
        emit(
            False,
            tool,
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
            tool,
            [
                {"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."},
                {
                    "kind": "command",
                    "detail": f"kicad-cli {'sch erc' if kind == 'erc' else 'pcb drc'} --format json",
                },
            ],
            [
                {
                    "code": "KICAD_MISSING",
                    "message": f"kicad-cli is required for {kind.upper()}; install KiCad and retry.",
                }
            ],
            details,
        )
        return 0

    if not os.path.isfile(project_path):
        emit(
            False,
            tool,
            [{"kind": "input", "detail": f"Project file not found: {project_path}"}],
            [{"code": "INPUT_NOT_FOUND", "message": f"Project file not found: {project_path}"}],
            details,
        )
        return 0

    output_path = request.get("outputPath")
    if not isinstance(output_path, str) or not output_path.strip():
        output_path = f"{os.path.splitext(project_path)[0]}.{kind}.json"
    details["resolvedOutputPath"] = output_path
    if os.path.exists(output_path):
        try:
            os.remove(output_path)
        except OSError:
            pass

    command = command_for(kind, kicad_cli, output_path, project_path)
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - always return evidence
        emit(
            False,
            tool,
            [{"kind": "kicad_cli", "detail": f"{kind.upper()} invocation failed: {exc}"}],
            [{"code": f"{kind.upper()}_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    stderr = (proc.stderr or "").strip()
    details["exitCode"] = proc.returncode
    details["stderr"] = stderr[-2000:]

    report = None
    if os.path.isfile(output_path):
        try:
            with open(output_path, "r", encoding="utf-8") as handle:
                report = json.load(handle)
        except Exception as exc:  # noqa: BLE001
            emit(
                False,
                tool,
                [{"kind": "report", "detail": f"Report is not valid JSON: {exc}"}],
                [{"code": f"{kind.upper()}_FAILED", "message": str(exc)}],
                details,
            )
            return 0

    if not isinstance(report, dict):
        emit(
            False,
            tool,
            [
                {"kind": "kicad_cli", "detail": f"exit code {proc.returncode}"},
                {"kind": "report", "detail": "kicad-cli produced no JSON report."},
            ],
            [
                {
                    "code": f"{kind.upper()}_FAILED",
                    "message": stderr or f"kicad-cli did not produce an {kind.upper()} report.",
                }
            ],
            details,
        )
        return 0

    pcb = parse_pcb(project_path) if kind == "drc" else None
    raw_violations = []
    if kind == "erc":
        sheets = report.get("sheets", []) or []
        for sheet in sheets:
            if not isinstance(sheet, dict):
                continue
            for entry in sheet.get("violations", []) or []:
                raw_violations.append(entry)
    else:
        raw_violations = report.get("violations", []) or []
    violations = [
        normalize_violation(kind, entry, index, pcb)
        for index, entry in enumerate(raw_violations)
    ]
    unconnected = report.get("unconnected_items", []) or []
    parity = report.get("schematic_parity", []) or []

    counts = {"error": 0, "warning": 0, "exclusion": 0, "unknown": 0}
    for violation in violations:
        severity = violation["severity"]
        counts[severity if severity in counts else "unknown"] += 1

    errors = []
    for violation in violations:
        if violation["severity"] != "error":
            continue
        error = {
            "code": f"{kind.upper()}_ERROR",
            "message": f"{violation['type']}: {violation['description']}",
        }
        if violation["refs"]:
            error["refDes"] = violation["refs"][0]
        errors.append(error)
    if unconnected:
        errors.append(
            {
                "code": "DRC_UNCONNECTED",
                "message": f"{len(unconnected)} unconnected item(s) reported by DRC.",
            }
        )
    if parity:
        errors.append(
            {
                "code": "DRC_SCHEMATIC_PARITY",
                "message": f"{len(parity)} schematic parity issue(s) reported by DRC.",
            }
        )

    details.update(
        {
            "kicadVersion": report.get("kicad_version"),
            "counts": counts,
            "unconnectedItems": len(unconnected),
            "schematicParity": len(parity),
            "violations": violations,
            "reportPath": output_path,
        }
    )
    if pcb is not None:
        details["pcbMapping"] = {
            "pads": len(pcb["pads"]),
            "padsWithUuid": len(pcb["padsByUuid"]),
            "footprintsWithUuid": len(pcb["footprintsByUuid"]),
        }

    passed = not errors
    evidence = [
        {
            "kind": "ruleset",
            "detail": f"KiCad {kind.upper()} via kicad-cli JSON report; errors and unconnected items fail.",
        },
        {
            "kind": "count",
            "detail": (
                f"{len(violations)} violation(s): {counts['error']} error, "
                f"{counts['warning']} warning, {counts['exclusion']} exclusion; "
                f"{len(unconnected)} unconnected."
            ),
        },
        {"kind": "report", "detail": output_path},
        {"kind": "kicad_cli", "detail": kicad_cli},
    ]
    emit(passed, tool, evidence, errors, details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
