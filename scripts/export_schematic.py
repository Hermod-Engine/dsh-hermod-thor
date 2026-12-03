#!/usr/bin/env python3
"""Export a KiCad schematic to SVG and parse its netlist for highlighting.

KiCad's SVG export does not carry net or component ids, so the SVG is only
the visual layer. The kicadsexpr netlist is parsed into deterministic
`nets` / `components` data that the canvas uses to highlight reference
designators by their `<desc>` text.
"""

import hashlib
import json
import math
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
MAX_WIRES = 2000
COORD_EPS = 0.01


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


def parse_netlist(document):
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



def atom_float(node, index):
    if not isinstance(node, list) or len(node) <= index:
        return None
    try:
        return float(node[index])
    except (TypeError, ValueError):
        return None


def collect_lib_pins(document):
    result = {}
    lib_symbols = child(document, "lib_symbols")
    for symbol in children(lib_symbols or [], "symbol"):
        lib_id = symbol[1] if len(symbol) > 1 and isinstance(symbol[1], str) else None
        if lib_id is None:
            continue
        pins = []

        def walk(node):
            for sub in children(node, "symbol"):
                walk(sub)
            for pin in children(node, "pin"):
                at = child(pin, "at")
                number = scalar(child(pin, "number"))
                x = atom_float(at, 1)
                y = atom_float(at, 2)
                if isinstance(number, str) and x is not None and y is not None:
                    pins.append((number, x, y))

        walk(symbol)
        result[lib_id] = pins
    return result


def property_value(symbol, name):
    for prop in children(symbol, "property"):
        if len(prop) > 2 and prop[1] == name and isinstance(prop[2], str):
            return prop[2]
    return None


def instance_pins(document):
    lib_pins = collect_lib_pins(document)
    pins = []
    for symbol in children(document, "symbol"):
        lib_id = scalar(child(symbol, "lib_id"))
        at = child(symbol, "at")
        sx = atom_float(at, 1)
        sy = atom_float(at, 2)
        angle = atom_float(at, 3) or 0.0
        if lib_id is None or sx is None or sy is None:
            continue
        mirror_node = child(symbol, "mirror")
        mirror = (
            mirror_node[1]
            if mirror_node is not None and len(mirror_node) > 1 and isinstance(mirror_node[1], str)
            else None
        )
        reference = property_value(symbol, "Reference")
        if reference is None:
            instances = child(symbol, "instances")
            for project in children(instances or [], "project"):
                for path in children(project, "path"):
                    ref = scalar(child(path, "reference"))
                    if isinstance(ref, str):
                        reference = ref
                        break
        if reference is None:
            continue
        pin_uuids = {}
        for pin_node in children(symbol, "pin"):
            number = scalar(pin_node)
            uuid = scalar(child(pin_node, "uuid"))
            if isinstance(number, str) and isinstance(uuid, str):
                pin_uuids[number] = uuid
        theta = math.radians(angle)
        cos = math.cos(theta)
        sin = math.sin(theta)
        for number, px, py in lib_pins.get(lib_id, []):
            mx, my = px, py
            if mirror == "x":
                my = -my
            elif mirror == "y":
                mx = -mx
            rx = mx * cos - my * sin
            ry = mx * sin + my * cos
            pins.append(
                {
                    "ref": reference,
                    "pin": number,
                    "x": round(sx + rx, 4),
                    "y": round(sy - ry, 4),
                    "uuid": pin_uuids.get(number, ""),
                }
            )
    return pins


class UnionFind:
    def __init__(self):
        self.parent = {}

    def add(self, key):
        self.parent.setdefault(key, key)

    def find(self, key):
        root = key
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[key] != root:
            self.parent[key], key = root, self.parent[key]
        return root

    def union(self, left, right):
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root


def point_key(x, y):
    return (round(x, 3), round(y, 3))


def point_on_segment(point, start, end):
    px, py = point
    x1, y1 = start
    x2, y2 = end
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1) <= COORD_EPS, 0.0
    t = ((px - x1) * dx + (py - y1) * dy) / length_sq
    if t < -1e-6 or t > 1 + 1e-6:
        return False, 0.0
    cx = x1 + t * dx
    cy = y1 + t * dy
    return math.hypot(px - cx, py - cy) <= COORD_EPS, min(1.0, max(0.0, t))


def extract_geometry(document, nets):
    pins = instance_pins(document)
    wires = []
    for wire in children(document, "wire"):
        pts = child(wire, "pts")
        coordinates = children(pts or [], "xy")
        if len(coordinates) < 2:
            continue
        start = (atom_float(coordinates[0], 1), atom_float(coordinates[0], 2))
        end = (atom_float(coordinates[1], 1), atom_float(coordinates[1], 2))
        if None in start or None in end:
            continue
        wires.append((start, end))

    junctions = []
    for junction in children(document, "junction"):
        at = child(junction, "at")
        x = atom_float(at, 1)
        y = atom_float(at, 2)
        if x is not None and y is not None:
            junctions.append((x, y))

    labels = []
    for head in ("label", "global_label", "hierarchical_label"):
        for node in children(document, head):
            name = node[1] if len(node) > 1 and isinstance(node[1], str) else None
            at = child(node, "at")
            x = atom_float(at, 1)
            y = atom_float(at, 2)
            if name and x is not None and y is not None:
                labels.append({"name": name, "x": x, "y": y})

    uf = UnionFind()
    attachment_points = [(pin["x"], pin["y"]) for pin in pins]
    attachment_points.extend((label["x"], label["y"]) for label in labels)
    attachment_points.extend(junctions)
    for start, end in wires:
        attachment_points.extend((start, end))
    for x, y in attachment_points:
        uf.add(point_key(x, y))

    split_segments = []
    for start, end in wires:
        ts = [0.0, 1.0]
        for point in attachment_points:
            on_segment, t = point_on_segment(point, start, end)
            if on_segment and 0.0 < t < 1.0:
                ts.append(t)
        ts = sorted({round(t, 6) for t in ts})
        for left, right in zip(ts, ts[1:]):
            if right - left < 1e-9:
                continue
            p1 = (start[0] + (end[0] - start[0]) * left, start[1] + (end[1] - start[1]) * left)
            p2 = (start[0] + (end[0] - start[0]) * right, start[1] + (end[1] - start[1]) * right)
            uf.union(point_key(p1[0], p1[1]), point_key(p2[0], p2[1]))
            split_segments.append((p1, p2))

    group_pins = {}
    for pin in pins:
        root = uf.find(point_key(pin["x"], pin["y"]))
        group_pins.setdefault(root, set()).add((pin["ref"], pin["pin"]))
    group_labels = {}
    for label in labels:
        root = uf.find(point_key(label["x"], label["y"]))
        group_labels.setdefault(root, set()).add(label["name"])

    net_by_nodes = {}
    net_by_name = {}
    for net in nets:
        node_set = frozenset(
            (node.get("ref"), node.get("pin"))
            for node in net.get("nodes", [])
            if node.get("ref") is not None and node.get("pin") is not None
        )
        if node_set:
            net_by_nodes.setdefault(node_set, net)
        name = net.get("name")
        if isinstance(name, str):
            net_by_name.setdefault(name, net)

    cache = {}

    def net_for_group(root):
        if root in cache:
            return cache[root]
        node_set = frozenset(group_pins.get(root, set()))
        if node_set and node_set in net_by_nodes:
            cache[root] = net_by_nodes[node_set]
            return cache[root]
        for name in group_labels.get(root, set()):
            if name in net_by_name:
                cache[root] = net_by_name[name]
                return cache[root]
        best = None
        best_hits = 0
        if node_set:
            for candidate_set, net in net_by_nodes.items():
                if not node_set <= candidate_set:
                    continue
                hits = len(node_set & candidate_set)
                if hits > best_hits:
                    best = net
                    best_hits = hits
        cache[root] = best
        return best

    wire_out = []
    for p1, p2 in split_segments:
        root = uf.find(point_key(p1[0], p1[1]))
        net = net_for_group(root)
        wire_out.append(
            {
                "code": net.get("code") if net else "",
                "name": net.get("name") if net else "",
                "x1": round(p1[0], 4),
                "y1": round(p1[1], 4),
                "x2": round(p2[0], 4),
                "y2": round(p2[1], 4),
            }
        )

    pin_out = []
    for pin in pins:
        root = uf.find(point_key(pin["x"], pin["y"]))
        net = net_for_group(root)
        pin_out.append(
            {
                **pin,
                "netCode": net.get("code") if net else "",
                "netName": net.get("name") if net else "",
            }
        )

    return {
        "wires": wire_out[:MAX_WIRES],
        "pins": pin_out[:MAX_WIRES],
        "wireCount": len(wire_out),
        "geometryTruncated": len(wire_out) > MAX_WIRES or len(pin_out) > MAX_WIRES,
    }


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
            netlist_document = parse_sexpr(handle.read())
        components, nets = parse_netlist(netlist_document)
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

    try:
        with open(project_path, "r", encoding="utf-8", errors="replace") as handle:
            schematic_document = parse_sexpr(handle.read())
        geometry = extract_geometry(schematic_document, nets)
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "schematic", "detail": f"schematic geometry parse failed: {exc}"}],
            [{"code": "SCHEMATIC_PARSE_FAILED", "message": str(exc)}],
            details,
        )
        return 0

    details["wires"] = geometry["wires"]
    details["pins"] = geometry["pins"]
    details["wireCount"] = geometry["wireCount"]
    details["geometryTruncated"] = geometry["geometryTruncated"]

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
