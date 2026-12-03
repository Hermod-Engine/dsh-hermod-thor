#!/usr/bin/env python3
"""Export a KiCad schematic to SVG and parse its netlist for highlighting.

KiCad's SVG export does not carry net or component ids, so the SVG is only
the visual layer. The kicadsexpr netlist is parsed into deterministic
`nets` / `components` data that the canvas uses to highlight reference
designators by their `<desc>` text.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_export_schematic"
LIBRARY_VERSION = "hermod-thor-export-schematic@0.1.0"
KICAD_CLI_CANDIDATES = (
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
    "/usr/local/bin/kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
)
MAX_NETS = 400
MAX_COMPONENTS = 400
MAX_PAGES = 20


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


def tokenize(text):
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
    tokens = tokenize(text)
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
        raise ValueError("empty netlist")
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


def parse_netlist(text):
    document = parse_sexpr(text)
    components_node = child(document, "components")
    components = []
    for comp in children(components_node or [], "comp"):
        components.append(
            {
                "ref": scalar(child(comp, "ref")),
                "value": scalar(child(comp, "value")),
                "footprint": scalar(child(comp, "footprint")),
            }
        )

    nets_node = child(document, "nets")
    nets = []
    for net in children(nets_node or [], "net"):
        nodes = []
        for node in children(net, "node"):
            nodes.append(
                {
                    "ref": scalar(child(node, "ref")),
                    "pin": scalar(child(node, "pin")),
                    "pintype": scalar(child(node, "pintype")),
                }
            )
        nets.append(
            {
                "code": scalar(child(net, "code")),
                "name": scalar(child(net, "name")),
                "class": scalar(child(net, "class")),
                "nodes": nodes,
            }
        )
    return components, nets


def render_output_dir(project_path):
    stem = os.path.splitext(os.path.basename(project_path))[0] or "schematic"
    digest = hashlib.sha1(os.path.abspath(project_path).encode("utf-8")).hexdigest()[:8]
    return os.path.join(tempfile.gettempdir(), "hermod-schematic", f"{stem}-{digest}")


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

    output_dir = request.get("outputDir")
    if output_dir is None or (isinstance(output_dir, str) and not output_dir.strip()):
        output_dir = render_output_dir(project_path)
    if not isinstance(output_dir, str):
        emit(
            False,
            [{"kind": "input", "detail": "outputDir must be a path string."}],
            [{"code": "INVALID_INPUT", "message": "outputDir must be a string."}],
            details,
        )
        return 2
    details["resolvedOutputDir"] = output_dir

    kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
    details["kicadCliPath"] = kicad_cli
    if not kicad_cli:
        emit(
            False,
            [{"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."}],
            [
                {
                    "code": "KICAD_MISSING",
                    "message": "kicad-cli is required for schematic export; install KiCad and retry.",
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

    os.makedirs(output_dir, exist_ok=True)
    svg_command = [
        kicad_cli,
        "sch",
        "export",
        "svg",
        "--output",
        output_dir,
        "--exclude-drawing-sheet",
        "--no-background-color",
        project_path,
    ]
    try:
        svg_proc = subprocess.run(
            svg_command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - always return evidence
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"SVG invocation failed: {exc}"}],
            [{"code": "SCHEMATIC_EXPORT_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    svg_stderr = (svg_proc.stderr or "").strip()
    details["svgExitCode"] = svg_proc.returncode
    details["svgStderr"] = svg_stderr[-2000:]

    svg_files = sorted(
        os.path.join(output_dir, name)
        for name in os.listdir(output_dir)
        if name.lower().endswith(".svg")
    )
    if svg_proc.returncode != 0 or not svg_files:
        emit(
            False,
            [
                {"kind": "kicad_cli", "detail": f"exit code {svg_proc.returncode}"},
                {
                    "kind": "command",
                    "detail": "kicad-cli sch export svg --output <dir> <schematic>",
                },
            ],
            [
                {
                    "code": "SCHEMATIC_EXPORT_FAILED",
                    "message": svg_stderr or "kicad-cli did not produce an SVG file.",
                }
            ],
            details,
        )
        return 0

    pages = [
        {"file": path, "bytes": os.path.getsize(path)}
        for path in svg_files[:MAX_PAGES]
    ]
    svg_path = svg_files[0]
    details["format"] = "svg"
    details["svgPath"] = svg_path
    details["svgBytes"] = os.path.getsize(svg_path)
    details["pages"] = pages

    netlist_path = os.path.join(output_dir, "netlist.kicadsexpr")
    if os.path.exists(netlist_path):
        try:
            os.remove(netlist_path)
        except OSError:
            pass
    netlist_command = [
        kicad_cli,
        "sch",
        "export",
        "netlist",
        "--format",
        "kicadsexpr",
        "--output",
        netlist_path,
        project_path,
    ]
    try:
        netlist_proc = subprocess.run(
            netlist_command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"netlist invocation failed: {exc}"}],
            [{"code": "NETLIST_EXPORT_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    netlist_stderr = (netlist_proc.stderr or "").strip()
    details["netlistExitCode"] = netlist_proc.returncode
    details["netlistStderr"] = netlist_stderr[-2000:]
    if netlist_proc.returncode != 0 or not os.path.isfile(netlist_path):
        emit(
            False,
            [{"kind": "kicad_cli", "detail": f"exit code {netlist_proc.returncode}"}],
            [
                {
                    "code": "NETLIST_EXPORT_FAILED",
                    "message": netlist_stderr or "kicad-cli did not produce the netlist file.",
                }
            ],
            details,
        )
        return 0

    try:
        with open(netlist_path, "r", encoding="utf-8", errors="replace") as handle:
            components, nets = parse_netlist(handle.read())
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "netlist", "detail": f"netlist parse failed: {exc}"}],
            [{"code": "NETLIST_PARSE_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    truncated = len(nets) > MAX_NETS or len(components) > MAX_COMPONENTS
    details["netlistPath"] = netlist_path
    details["componentCount"] = len(components)
    details["netCount"] = len(nets)
    details["components"] = components[:MAX_COMPONENTS]
    details["nets"] = nets[:MAX_NETS]
    details["truncated"] = truncated

    emit(
        True,
        [
            {"kind": "schematic", "detail": f"{svg_path} ({details['svgBytes']} bytes)"},
            {
                "kind": "netlist",
                "detail": f"{len(components)} component(s), {len(nets)} net(s).",
            },
            {"kind": "kicad_cli", "detail": kicad_cli},
        ],
        [],
        details,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
