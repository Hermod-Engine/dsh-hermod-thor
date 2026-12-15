#!/usr/bin/env python3
"""Generate a deterministic two-layer KiCad PCB from a design specification.

The board uses the same circuit model as the schematic generator: power input,
optional 3.3 V LDO, MCU, I2C devices, pull-ups, decoupling capacitors and
ground flag. Without a mechanical envelope components are placed in one row;
with an envelope a deterministic grid is chosen and parts are assigned to cells
by connection weight (GND and high-fanout rails are down-weighted), anchoring
the connector at the first cell and placing decoupling capacitors next to their
rails. Every pad is a through-hole pad with a short vertical F.Cu riser to a
per-net B.Cu bus; bus lanes are ordered by descending pad count so high-fanout
nets get the shortest risers. This remains a scaffold router, not a production
layout: it guarantees connectivity and DRC-clean geometry for the beta
vocabulary without pretending to handle impedance, return paths or thermal
behavior.

The generated board is validated with `kicad-cli pcb drc --format json`.
Error-level violations or unconnected items fail the result; warnings remain
evidence. When KiCad is absent the script returns structured `KICAD_MISSING`.
"""

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate_schematic import build_circuit, esc, uid  # noqa: E402
from toolchain import locate_kicad_cli  # noqa: E402

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_generate_board"
LIBRARY_VERSION = "hermod-thor-generate-board@0.1.0"
MAX_BOARD_BYTES = 8 * 1024 * 1024
PAD_PITCH = 2.54
PAD_Y = 8.0
COMPONENT_SPACING = 32.0
FIRST_X = 30.0
COMPONENT_Y = 50.0
BUS_START_Y = 80.0
BUS_GAP = 8.0
GRID_CELL_X = 16.0
GRID_CELL_Y = 16.0
GRID_ROW_OFFSET_X = 1.3
BOARD_MARGIN = 8.0
ENVELOPE_CLEARANCE = 4.0
TRACK_WIDTH = 0.25
VIA_SIZE = 0.8
VIA_DRILL = 0.4

# Nominal connector envelopes for scaffold parts. These are deterministic
# placement footprints (not datasheet dimensions): width/depth follow the
# 10 x 10 mm footprint outline, height is the space above the board top that
# enclosure openings must leave free.
CONNECTOR_PROFILES = {
    "hermod:PowerInput": {
        "kind": "power-input",
        "widthMm": 10.0,
        "depthMm": 10.0,
        "heightMm": 6.0,
    },
    "hermod:USBConnector": {
        "kind": "usb",
        "widthMm": 9.0,
        "depthMm": 7.5,
        "heightMm": 3.4,
    },
}
EDGE_ORDER = ("left", "right", "front", "back")
DECOUPLING_WEIGHT = 4.0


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


def is_object(value):
    return isinstance(value, dict)


def object_list(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def text(value, default=""):
    return value.strip() if isinstance(value, str) else default


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def read_envelope(spec):
    """Read the design spec's mechanical envelope, if it is usable."""
    mechanical = spec.get("mechanical")
    if not is_object(mechanical):
        return None
    envelope = mechanical.get("envelope")
    if not is_object(envelope):
        return None
    low = envelope.get("min")
    high = envelope.get("max")
    if not isinstance(low, list) or not isinstance(high, list):
        return None
    if len(low) != 3 or len(high) != 3:
        return None
    if not all(is_number(value) for value in low + high):
        return None
    width = high[0] - low[0]
    depth = high[1] - low[1]
    height = high[2] - low[2]
    if width <= 0 or depth <= 0 or height <= 0:
        return None
    return {
        "min": low,
        "max": high,
        "widthMm": round(width, 2),
        "depthMm": round(depth, 2),
        "heightMm": round(height, 2),
    }


class EnvelopeTooSmall(Exception):
    def __init__(self, envelope, required_width, required_depth):
        super().__init__(
            f"design needs at least {required_width:.2f} x {required_depth:.2f} mm "
            f"inside a {envelope['widthMm']} x {envelope['depthMm']} mm envelope"
        )
        self.envelope = envelope
        self.required_width = required_width
        self.required_depth = required_depth


def net_weights(parts, connections):
    """Pairwise connection weights between parts.

    Each shared net contributes 1 / (fanout - 1), so two-pin signal nets have
    full weight while high-fanout rails such as GND are down-weighted instead
    of collapsing every part onto one cell.
    """
    references = [part.reference for part in parts]
    members = {}
    part_nets = {reference: set() for reference in references}
    for part, _side, _index, net in connections or []:
        if part.reference not in part_nets:
            continue
        members.setdefault(net, set()).add(part.reference)
        part_nets[part.reference].add(net)
    weights = {}
    for left_index, left in enumerate(references):
        for right in references[left_index + 1 :]:
            shared = part_nets[left] & part_nets[right]
            if not shared:
                continue
            weight = sum(1.0 / max(1, len(members[net]) - 1) for net in shared)
            if weight > 0:
                weights[(left, right)] = weight
    return weights


def pair_weight(weights, left, right):
    return weights.get((left, right), weights.get((right, left), 0.0))


def decoupling_targets(parts, connections):
    """Map each decoupling capacitor to the IC it should sit next to."""
    input_net = None
    for part, _side, index, net in connections or []:
        if part.lib_id == "hermod:PowerInput" and index == 0:
            input_net = net
            break
    part_nets = {}
    for part, _side, _index, net in connections or []:
        part_nets.setdefault(part.reference, set()).add(net)
    targets = {}
    for part in parts:
        if part.lib_id != "hermod:C":
            continue
        nets = sorted(part_nets.get(part.reference, set()) - {"GND"})
        for net in nets:
            candidates = [
                other
                for other in parts
                if other.reference != part.reference
                and other.lib_id != "hermod:C"
                and net in part_nets.get(other.reference, set())
            ]
            priority = (
                ("hermod:LDO3V3", "hermod:PowerInput")
                if net == input_net
                else ("hermod:MCU", "hermod:LDO3V3", "hermod:PowerInput")
            )
            match = None
            for lib_id in priority:
                match = next(
                    (other for other in candidates if other.lib_id == lib_id), None
                )
                if match is not None:
                    break
            if match is not None:
                targets[part.reference] = match.reference
                break
    return targets


def assign_grid(parts, columns, rows, connections):
    """Greedy deterministic placement: anchor, connectivity, nearest free cell."""
    weights = net_weights(parts, connections)
    for capacitor, target in decoupling_targets(parts, connections).items():
        key = (capacitor, target) if capacitor < target else (target, capacitor)
        weights[key] = weights.get(key, 0.0) + DECOUPLING_WEIGHT
    order = {part.reference: index for index, part in enumerate(parts)}
    free_cells = [(row, column) for row in range(rows) for column in range(columns)]
    assignment = {}
    placed = []
    remaining = [part.reference for part in parts]
    anchor = next(
        (part.reference for part in parts if part.lib_id in CONNECTOR_PROFILES),
        remaining[0],
    )
    while remaining:
        if not placed:
            reference = anchor if anchor in remaining else remaining[0]
            cell = free_cells[0]
        else:
            reference = max(
                remaining,
                key=lambda ref: (
                    round(
                        sum(pair_weight(weights, ref, other) for other in placed), 6
                    ),
                    -order[ref],
                ),
            )

            def cell_cost(cell):
                row, column = cell
                cost = 0.0
                for other in placed:
                    other_row, other_column = assignment[other]
                    cost += pair_weight(weights, reference, other) * (
                        abs(row - other_row) + abs(column - other_column)
                    )
                return (round(cost, 6), cell[0], cell[1])

            cell = min(free_cells, key=cell_cost)
        assignment[reference] = cell
        free_cells.remove(cell)
        placed.append(reference)
        remaining.remove(reference)
    return assignment


def place_parts(parts, envelope, net_count, connections=None):
    """Assign part origins, using a grid when a mechanical envelope is present."""
    if envelope is None:
        for index, part in enumerate(parts):
            part.pcb_x = FIRST_X + index * COMPONENT_SPACING
            part.pcb_y = COMPONENT_Y
        return {
            "placement": "row",
            "columns": len(parts),
            "rows": 1,
            "fitsEnvelope": None,
            "envelope": None,
        }

    inner_width = envelope["widthMm"] - 2 * ENVELOPE_CLEARANCE
    inner_depth = envelope["depthMm"] - 2 * ENVELOPE_CLEARANCE
    inner_height = envelope["heightMm"] - 2 * ENVELOPE_CLEARANCE
    if inner_width <= 0 or inner_depth <= 0 or inner_height < 1.6:
        raise EnvelopeTooSmall(envelope, 1, 1)

    max_pad_span = max(
        (len(part.left) + len(part.right) - 1) * PAD_PITCH for part in parts
    )
    # Keep 2 mm pad-to-cell clearance so six-pin devices still use the base grid.
    cell_x = max(GRID_CELL_X, max_pad_span + 2.0)
    cell_y = GRID_CELL_Y
    candidates = []
    for columns in range(1, len(parts) + 1):
        rows = (len(parts) + columns - 1) // columns
        width = (
            (columns - 1) * cell_x
            + max_pad_span
            + 2 * BOARD_MARGIN
            + (rows - 1) * GRID_ROW_OFFSET_X
        )
        depth = (
            (rows - 1) * cell_y
            + PAD_Y
            + BUS_GAP
            + (max(1, net_count) - 1) * PAD_PITCH
            + 2 * BOARD_MARGIN
        )
        candidates.append(
            {
                "columns": columns,
                "rows": rows,
                "width": width,
                "depth": depth,
                "area": width * depth,
            }
        )
    fitting = [
        candidate
        for candidate in candidates
        if candidate["width"] <= inner_width and candidate["depth"] <= inner_depth
    ]
    if not fitting:
        best = min(candidates, key=lambda item: (item["area"], item["rows"], item["columns"]))
        raise EnvelopeTooSmall(envelope, best["width"], best["depth"])
    choice = min(fitting, key=lambda item: (item["area"], item["rows"], item["columns"]))

    assignment = assign_grid(parts, choice["columns"], choice["rows"], connections)
    for part in parts:
        row, column = assignment[part.reference]
        part.pcb_x = column * cell_x + row * GRID_ROW_OFFSET_X
        part.pcb_y = row * cell_y
    return {
        "placement": "grid",
        "columns": choice["columns"],
        "rows": choice["rows"],
        "fitsEnvelope": True,
        "envelope": envelope,
        "cellWidthMm": round(cell_x, 2),
        "cellDepthMm": round(cell_y, 2),
        "envelopeClearanceMm": ENVELOPE_CLEARANCE,
    }


def board_rows(parts, connections):
    """Return placed pads.

    Each row is (part, pin_number, pin_name, local_x, local_y, absolute_x,
    absolute_y, net_name).
    """
    pin_net = {}
    for part, side, index, net in connections:
        pins = part.left if side == "left" else part.right
        pin_net[(part.reference, pins[index][0])] = net

    rows = []
    for part in parts:
        pins = part.left + part.right
        total = len(pins)
        for index, (number, name, _type) in enumerate(pins):
            local_x = (index - (total - 1) / 2) * PAD_PITCH
            local_y = PAD_Y
            rows.append(
                (
                    part,
                    number,
                    name,
                    local_x,
                    local_y,
                    part.pcb_x + local_x,
                    part.pcb_y + local_y,
                    pin_net[(part.reference, number)],
                )
            )
    return rows


def connector_descriptors(parts, xmin, xmax, ymin, ymax):
    """Describe connector parts in final board coordinates.

    Each connector reports which board edge it sits nearest to, the coordinate
    along that edge and a nominal body envelope. Enclosure generation uses the
    same board/STEP coordinate frame, so openings can be placed directly.
    """
    connectors = []
    for part in parts:
        profile = CONNECTOR_PROFILES.get(part.lib_id)
        if profile is None:
            continue
        cx = part.pcb_x
        cy = part.pcb_y
        distances = {
            "left": cx - xmin,
            "right": xmax - cx,
            "front": cy - ymin,
            "back": ymax - cy,
        }
        edge = min(EDGE_ORDER, key=lambda name: (round(distances[name], 6), EDGE_ORDER.index(name)))
        position = cy if edge in ("left", "right") else cx
        connectors.append(
            {
                "id": part.reference,
                "reference": part.reference,
                "kind": profile["kind"],
                "edge": edge,
                "positionMm": round(position, 2),
                "widthMm": profile["widthMm"],
                "depthMm": profile["depthMm"],
                "heightMm": profile["heightMm"],
                "centerMm": [round(cx, 2), round(cy, 2)],
            }
        )
    return connectors


def render_board(parts, rows, nets, net_codes, layout):
    xs = [row[5] for row in rows]
    if layout["placement"] == "grid":
        bus_start = max(row[6] for row in rows) + BUS_GAP
        xmin = min(xs) - BOARD_MARGIN
        xmax = max(xs) + BOARD_MARGIN
        ymin = min(part.pcb_y for part in parts) - BOARD_MARGIN
        ymax = bus_start + (max(1, len(nets)) - 1) * PAD_PITCH + BOARD_MARGIN
        dx = -(xmin + xmax) / 2
        dy = -(ymin + ymax) / 2
    else:
        bus_start = BUS_START_Y
        xmin = min(xs) - 18.0
        xmax = max(xs) + 18.0
        ymin = 30.0
        ymax = bus_start + (max(1, len(nets)) - 1) * PAD_PITCH + 12.0
        dx = 0.0
        dy = 0.0

    if dx != 0.0 or dy != 0.0:
        for part in parts:
            part.pcb_x += dx
            part.pcb_y += dy
        rows = [
            (part, number, name, lx, ly, ax + dx, ay + dy, net)
            for part, number, name, lx, ly, ax, ay, net in rows
        ]
        xs = [row[5] for row in rows]
    xmin += dx
    xmax += dx
    ymin += dy
    ymax += dy
    connected_by_net = {
        name: [row for row in rows if row[7] == name] for name in nets
    }
    lane_order = sorted(
        [name for name in nets if len(connected_by_net[name]) >= 2],
        key=lambda name: (-len(connected_by_net[name]), nets.index(name)),
    )
    lane_y = {
        name: bus_start + index * PAD_PITCH + dy for index, name in enumerate(lane_order)
    }

    footprints = []
    for part in parts:
        pins = part.left + part.right
        total = len(pins)
        footprint_uuid = uid("pcb:footprint:" + part.reference)
        lines = [
            f'  (footprint "hermod:THT_{esc(part.reference)}" (layer "F.Cu") '
            f"(at {part.pcb_x:.2f} {part.pcb_y:.2f}) (uuid \"{footprint_uuid}\")",
            f'    (property "Reference" "{esc(part.reference)}" (at 0 -12 0) '
            '(layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
            f'    (property "Value" "{esc(part.value)}" (at 0 13 0) '
            '(layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))',
            '    (fp_rect (start -5 -5) (end 5 5) (stroke (width 0.1) (type default)) '
            '(fill none) (layer "F.SilkS"))',
        ]
        for index, (number, _name, _type) in enumerate(pins):
            local_x = (index - (total - 1) / 2) * PAD_PITCH
            net = next(
                row[7]
                for row in rows
                if row[0] is part and row[1] == number
            )
            lines.append(
                f'    (pad "{esc(number)}" thru_hole circle (at {local_x:.2f} {PAD_Y:.2f}) '
                f"(size 1.6 1.6) (drill 0.8) (layers \"*.Cu\" \"*.Mask\") "
                f'(net {net_codes[net]} "{esc(net)}") '
                f'(uuid "{uid("pcb:pad:" + part.reference + ":" + number)}"))'
            )
        lines.append("  )")
        footprints.append("\n".join(lines))

    tracks = []
    vias = []
    riser_length = 0.0
    bus_length = 0.0
    for name in nets:
        connected = connected_by_net[name]
        if len(connected) < 2:
            continue
        lane = lane_y[name]
        for _part, _number, _pin_name, _lx, _ly, ax, ay, _net in connected:
            riser_length += abs(lane - ay)
            tracks.append(
                f"  (segment (start {ax:.2f} {ay:.2f}) (end {ax:.2f} {lane:.2f}) "
                f'(width {TRACK_WIDTH}) (layer "F.Cu") (net {net_codes[name]}) '
                f'(uuid "{uid(f"pcb:riser:{name}:{ax}:{ay}")}"))'
            )
            vias.append(
                f"  (via (at {ax:.2f} {lane:.2f}) (size {VIA_SIZE}) (drill {VIA_DRILL}) "
                f'(layers "F.Cu" "B.Cu") (net {net_codes[name]}) '
                f'(uuid "{uid(f"pcb:via:{name}:{ax}:{lane}")}"))'
            )
        bus_xs = [row[5] for row in connected]
        bus_length += max(bus_xs) - min(bus_xs)
        tracks.append(
            f"  (segment (start {min(bus_xs):.2f} {lane:.2f}) (end {max(bus_xs):.2f} {lane:.2f}) "
            f'(width {TRACK_WIDTH}) (layer "B.Cu") (net {net_codes[name]}) '
            f'(uuid "{uid(f"pcb:bus:{name}:{lane}")}"))'
        )

    lines = [
        "(kicad_pcb",
        "  (version 20240108)",
        '  (generator "hermod-pcb-synth")',
        '  (generator_version "0.1.0")',
        "  (general (thickness 1.6))",
        '  (paper "A4")',
        "  (layers",
        '    (0 "F.Cu" signal)',
        '    (31 "B.Cu" signal)',
        '    (37 "F.SilkS" user "F.Silkscreen")',
        '    (39 "F.Mask" user)',
        '    (44 "Edge.Cuts" user)',
        "  )",
        "  (setup (pad_to_mask_clearance 0))",
        '  (net 0 "")',
    ]
    for name in nets:
        lines.append(f'  (net {net_codes[name]} "{esc(name)}")')
    lines.extend(footprints)
    lines.extend(tracks)
    lines.extend(vias)
    lines.append(
        f"  (gr_rect (start {xmin:.2f} {ymin:.2f}) (end {xmax:.2f} {ymax:.2f}) "
        '(stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts") '
        f'(uuid "{uid("pcb:outline")}"))'
    )
    lines.append(")")
    connectors = connector_descriptors(parts, xmin, xmax, ymin, ymax)
    hpwl = 0.0
    for name in nets:
        connected = connected_by_net[name]
        if len(connected) < 2:
            continue
        net_xs = [row[5] for row in connected]
        net_ys = [row[6] for row in connected]
        hpwl += (max(net_xs) - min(net_xs)) + (max(net_ys) - min(net_ys))
    return "\n".join(lines) + "\n", {
        "widthMm": round(xmax - xmin, 2),
        "heightMm": round(ymax - ymin, 2),
        "bounds": {
            "min": [round(xmin, 2), round(ymin, 2)],
            "max": [round(xmax, 2), round(ymax, 2)],
        },
        "trackCount": len(tracks),
        "viaCount": len(vias),
        "componentCount": len(parts),
        "netCount": len(nets),
        "connectorCount": len(connectors),
        "connectors": connectors,
        "placement": layout["placement"],
        "columns": layout["columns"],
        "rows": layout["rows"],
        "fitsEnvelope": layout["fitsEnvelope"],
        "envelope": layout["envelope"],
        "partPlacements": [
            {
                "reference": part.reference,
                "xMm": round(part.pcb_x, 2),
                "yMm": round(part.pcb_y, 2),
            }
            for part in parts
        ],
        "laneOrder": lane_order,
        "routingMetrics": {
            "hpwlMm": round(hpwl, 2),
            "riserLengthMm": round(riser_length, 2),
            "busLengthMm": round(bus_length, 2),
            "totalTrackLengthMm": round(riser_length + bus_length, 2),
        },
    }


def validate_with_kicad(path, kicad_cli, output_dir):
    report_path = os.path.join(output_dir, "board-drc.json")
    command = [
        kicad_cli,
        "pcb",
        "drc",
        "--format",
        "json",
        "--severity-all",
        "--output",
        report_path,
        path,
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
    except Exception as exc:  # noqa: BLE001 - return structured evidence
        return {
            "passed": False,
            "errors": [{"code": "DRC_FAILED", "message": str(exc)}],
            "warnings": [],
            "unconnected": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    if not os.path.isfile(report_path):
        return {
            "passed": False,
            "errors": [
                {
                    "code": "DRC_FAILED",
                    "message": (proc.stderr or proc.stdout or "kicad-cli produced no DRC report.").strip(),
                }
            ],
            "warnings": [],
            "unconnected": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    try:
        with open(report_path, "r", encoding="utf-8") as handle:
            report = json.load(handle)
    except Exception as exc:  # noqa: BLE001
        return {
            "passed": False,
            "errors": [{"code": "DRC_FAILED", "message": f"DRC report is not JSON: {exc}"}],
            "warnings": [],
            "unconnected": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    errors = []
    warnings = []
    for violation in object_list(report.get("violations")):
        severity = text(violation.get("severity"), "unknown")
        entry = {
            "type": text(violation.get("type"), "unknown"),
            "severity": severity,
            "description": text(violation.get("description")),
        }
        if severity == "error":
            errors.append(entry)
        else:
            warnings.append(entry)

    unconnected = []
    for item in object_list(report.get("unconnected_items")):
        unconnected.append(text(item.get("description"), "unconnected item"))
    for entry in unconnected:
        errors.append({"type": "unconnected_items", "severity": "error", "description": entry})

    return {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "unconnected": unconnected,
        "reportPath": report_path,
        "command": " ".join(command),
        "kicadVersion": text(report.get("kicad_version")),
    }


def main():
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

    if not is_object(request):
        emit(
            False,
            [{"kind": "input", "detail": "request must be a JSON object."}],
            [{"code": "INVALID_INPUT", "message": "request must be a JSON object."}],
            {},
        )
        return 2

    spec = request.get("spec")
    if not is_object(spec):
        emit(
            False,
            [{"kind": "input", "detail": "spec must be the design specification object."}],
            [{"code": "INVALID_DESIGN_SPEC", "message": "spec is required."}],
            {},
        )
        return 2

    output_path = request.get("outputPath")
    output_dir = request.get("outputDir")
    if not isinstance(output_path, str) or not output_path.strip():
        if isinstance(output_dir, str) and output_dir.strip():
            output_path = os.path.join(output_dir, "board.kicad_pcb")
        else:
            output_path = os.path.join(tempfile.gettempdir(), "hermod-design", "board.kicad_pcb")
    output_path = os.path.abspath(output_path)
    if not output_path.lower().endswith(".kicad_pcb"):
        emit(
            False,
            [{"kind": "input", "detail": "outputPath must end with .kicad_pcb."}],
            [{"code": "INVALID_INPUT", "message": "outputPath must end with .kicad_pcb."}],
            {"outputPath": output_path},
        )
        return 2

    try:
        parts, connections, notes, _input_net, _regulated_net, _sensor_net = build_circuit(spec)
        # Power flags are schematic-only; they have no physical footprint.
        parts = [part for part in parts if not part.reference.startswith("#")]
        envelope = read_envelope(spec)
        net_count = len({net for _part, _side, _index, net in connections})
        layout = place_parts(parts, envelope, net_count, connections)
        rows = board_rows(parts, connections)
        nets = sorted({row[7] for row in rows})
        net_codes = {name: index + 1 for index, name in enumerate(nets)}
        document, facts = render_board(parts, rows, nets, net_codes, layout)
    except EnvelopeTooSmall as exc:
        emit(
            False,
            [
                {
                    "kind": "envelope",
                    "detail": (
                        f"mechanical envelope {exc.envelope['widthMm']} x "
                        f"{exc.envelope['depthMm']} mm is too small for the supported circuit"
                    ),
                }
            ],
            [
                {
                    "code": "BOARD_ENVELOPE_TOO_SMALL",
                    "message": str(exc),
                }
            ],
            {
                "outputPath": output_path,
                "envelope": exc.envelope,
                "requiredWidthMm": round(exc.required_width, 2),
                "requiredDepthMm": round(exc.required_depth, 2),
                "envelopeClearanceMm": ENVELOPE_CLEARANCE,
            },
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - report specification errors
        emit(
            False,
            [{"kind": "input", "detail": "design spec could not be mapped to a board."}],
            [{"code": "INVALID_DESIGN_SPEC", "message": str(exc)}],
            {"outputPath": output_path},
        )
        return 2

    encoded = document.encode("utf-8")
    if len(encoded) > MAX_BOARD_BYTES:
        emit(
            False,
            [{"kind": "board", "detail": f"generated board exceeds {MAX_BOARD_BYTES} bytes"}],
            [{"code": "BOARD_TOO_LARGE", "message": "generated board is too large."}],
            {"outputPath": output_path, "bytes": len(encoded)},
        )
        return 0

    directory = os.path.dirname(output_path)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".hermod-pcb-", suffix=".kicad_pcb", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(document)
        os.replace(temp_path, output_path)
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "board", "detail": "board could not be written."}],
            [{"code": "BOARD_WRITE_FAILED", "message": str(exc)}],
            {"outputPath": output_path},
        )
        return 0

    details = {
        "boardPath": output_path,
        "bytes": os.path.getsize(output_path),
        **facts,
        "layers": ["F.Cu", "B.Cu"],
        "components": [part.reference for part in parts],
        "nets": nets,
        "notes": notes,
    }
    evidence = [
        {"kind": "board", "detail": f"{output_path} ({details['bytes']} bytes)"},
        {"kind": "routing", "detail": f"{facts['trackCount']} tracks, {facts['viaCount']} vias"},
        {
            "kind": "layout",
            "detail": (
                f"{facts['placement']} placement, HPWL {facts['routingMetrics']['hpwlMm']} mm, "
                f"{facts['routingMetrics']['totalTrackLengthMm']} mm track"
            ),
        },
        {"kind": "generator", "detail": "deterministic two-layer scaffold layout"},
    ]
    if facts["connectors"]:
        evidence.append(
            {
                "kind": "connectors",
                "detail": ", ".join(
                    f"{entry['id']} ({entry['kind']}, {entry['edge']})"
                    for entry in facts["connectors"]
                ),
            }
        )

    if request.get("validate", True) is not False:
        kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
        if not kicad_cli:
            details["drc"] = {"passed": False, "skipped": "KICAD_MISSING"}
            emit(
                False,
                evidence + [{"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."}],
                [
                    {
                        "code": "KICAD_MISSING",
                        "message": "kicad-cli is required to validate the generated board; install KiCad and retry.",
                    }
                ],
                details,
            )
            return 0
        drc = validate_with_kicad(output_path, kicad_cli, directory)
        details["drc"] = drc
        evidence.append(
            {
                "kind": "drc",
                "detail": f"{len(drc['errors'])} error(s), {len(drc['warnings'])} warning(s), {len(drc['unconnected'])} unconnected",
            }
        )
        if not drc["passed"]:
            errors = [
                {"code": "DRC_ERROR", "message": f"{entry['type']}: {entry['description']}"}
                for entry in drc["errors"]
                if entry["type"] != "unconnected_items"
            ]
            errors.extend(
                {"code": "DRC_UNCONNECTED", "message": entry}
                for entry in drc["unconnected"]
            )
            emit(False, evidence, errors, details)
            return 0

    emit(True, evidence, [], details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
