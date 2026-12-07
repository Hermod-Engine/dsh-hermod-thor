#!/usr/bin/env python3
"""Deterministic manufacturing DFM preflight.

Reads a `.kicad_pcb` board and checks:
  - Edge.Cuts presence, closure, and bounding-box size
  - panelization fit (columns/rows/count/utilization, edge rail)
  - microstrip impedance against a declared stackup and rules

Everything is local and explainable: no board-house upload, no inference from
titles, no network access. Unknown or missing specs are reported as skipped
checks rather than guessed values.
"""

import json
import math
import os
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_check_dfm"
LIBRARY_VERSION = "hermod-thor-dfm@0.1.0"
EDGE_TOLERANCE_MM = 0.02
DEFAULT_RAIL_MM = 5.0
DEFAULT_GAP_MM = 2.0
MIN_RAIL_MM = 2.0
DEFAULT_TOLERANCE_RATIO = 0.1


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


def fail(code, message, details, evidence=None, exit_code=0):
    emit(
        False,
        evidence or [{"kind": "dfm", "detail": message}],
        [{"code": code, "message": message}],
        details,
    )
    return exit_code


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


def xyz(node, head):
    item = child(node, head)
    if item is None or len(item) < 3:
        return None
    try:
        return (float(item[1]), float(item[2]))
    except (TypeError, ValueError):
        return None


def points_of(node):
    pts = child(node, "pts")
    if pts is None:
        return []
    result = []
    for xy in children(pts, "xy"):
        if len(xy) >= 3:
            try:
                result.append((float(xy[1]), float(xy[2])))
            except (TypeError, ValueError):
                continue
    return result


def is_edge_cuts(node):
    layer = child(node, "layer")
    if layer is None or len(layer) < 2:
        return False
    return str(layer[1]) == "Edge.Cuts"


def edge_geometry(board):
    """Return segments, closed primitives and all outline points."""
    segments = []
    closed_primitives = 0
    points = []
    for head in ("gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly"):
        for node in children(board, head):
            if not is_edge_cuts(node):
                continue
            if head == "gr_line":
                start = xyz(node, "start")
                end = xyz(node, "end")
                if start is not None and end is not None:
                    segments.append((start, end))
                    points.extend([start, end])
            elif head == "gr_arc":
                start = xyz(node, "start")
                mid = xyz(node, "mid")
                end = xyz(node, "end")
                if start is not None and end is not None:
                    if mid is not None:
                        segments.append((start, mid))
                        segments.append((mid, end))
                        points.extend([start, mid, end])
                    else:
                        segments.append((start, end))
                        points.extend([start, end])
            elif head == "gr_rect":
                start = xyz(node, "start")
                end = xyz(node, "end")
                if start is not None and end is not None:
                    x1, y1 = start
                    x2, y2 = end
                    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                    for index in range(4):
                        segments.append((corners[index], corners[(index + 1) % 4]))
                    points.extend(corners)
                    closed_primitives += 1
            elif head == "gr_circle":
                center = xyz(node, "center")
                end = xyz(node, "end")
                if center is not None and end is not None:
                    radius = math.hypot(end[0] - center[0], end[1] - center[1])
                    points.extend(
                        [
                            (center[0] - radius, center[1] - radius),
                            (center[0] + radius, center[1] + radius),
                        ]
                    )
                    closed_primitives += 1
            elif head == "gr_poly":
                pts = points_of(node)
                if len(pts) >= 3:
                    for index in range(len(pts)):
                        segments.append((pts[index], pts[(index + 1) % len(pts)]))
                    points.extend(pts)
                    closed_primitives += 1
    return segments, closed_primitives, points


def cluster_points(segments, tolerance):
    """Merge endpoints closer than tolerance; return degree counts."""
    merged = []

    def find(point):
        for entry in merged:
            if math.hypot(entry["point"][0] - point[0], entry["point"][1] - point[1]) <= tolerance:
                return entry
        return None

    for start, end in segments:
        for point in (start, end):
            entry = find(point)
            if entry is None:
                entry = {"point": point, "degree": 0}
                merged.append(entry)
            entry["degree"] += 1
    return merged


def round2(value):
    return round(float(value), 4)


def check_board(board_path, panel, impedance):
    details = {"projectPath": board_path}
    checks = []
    errors = []
    warnings = []

    try:
        with open(board_path, "r", encoding="utf-8") as handle:
            text = handle.read()
        root = parse_sexpr(text)
        board = root
    except Exception as exc:  # noqa: BLE001 - always return evidence
        return fail("PCB_PARSE_FAILED", f"Could not parse the PCB: {exc}", details)

    segments, closed_primitives, points = edge_geometry(board)
    if not segments and not closed_primitives:
        errors.append(
            {"code": "EDGE_CUTS_MISSING", "message": "No Edge.Cuts graphics were found on the board."}
        )
        board_info = {"segments": 0, "closed": False, "closedPrimitives": 0}
    else:
        clusters = cluster_points(segments, EDGE_TOLERANCE_MM)
        open_endpoints = [entry for entry in clusters if entry["degree"] != 2]
        closed = bool(not open_endpoints or closed_primitives > 0) and bool(
            segments or closed_primitives
        )
        if segments and open_endpoints and closed_primitives == 0:
            closed = False
        if not closed:
            errors.append(
                {
                    "code": "EDGE_CUTS_OPEN",
                    "message": f"Edge.Cuts is not a closed loop ({len(open_endpoints)} open endpoints).",
                }
            )
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        width = max(xs) - min(xs) if xs else 0.0
        height = max(ys) - min(ys) if ys else 0.0
        board_info = {
            "segments": len(segments),
            "closedPrimitives": closed_primitives,
            "closed": closed,
            "widthMm": round2(width),
            "heightMm": round2(height),
            "bboxAreaMm2": round2(width * height),
            "origin": [round2(min(xs)), round2(min(ys))] if xs else None,
        }
    details["board"] = board_info
    checks.append(
        {
            "code": "EDGE_CUTS",
            "passed": board_info["closed"],
            "detail": f"{board_info['segments']} segments, closed={board_info['closed']}, "
            f"{board_info.get('widthMm', 0)} x {board_info.get('heightMm', 0)} mm",
        }
    )

    details["panel"] = {"checked": False, "reason": "no panel spec"}
    if isinstance(panel, dict):
        try:
            panel_width = float(panel.get("widthMm", 0))
            panel_height = float(panel.get("heightMm", 0))
        except (TypeError, ValueError):
            panel_width = panel_height = 0
        if panel_width <= 0 or panel_height <= 0:
            errors.append(
                {"code": "PANEL_SPEC_INVALID", "message": "Panel widthMm/heightMm must be positive."}
            )
            details["panel"] = {"checked": False, "reason": "invalid spec"}
        else:
            try:
                gap = float(panel.get("gapMm", DEFAULT_GAP_MM))
                rail = float(panel.get("edgeRailMm", DEFAULT_RAIL_MM))
                min_rail = float(panel.get("minEdgeRailMm", MIN_RAIL_MM))
                min_panels = panel.get("minPanels")
            except (TypeError, ValueError):
                gap = DEFAULT_GAP_MM
                rail = DEFAULT_RAIL_MM
                min_rail = MIN_RAIL_MM
                min_panels = None
            board_width = board_info.get("widthMm", 0)
            board_height = board_info.get("heightMm", 0)
            usable_width = panel_width - 2 * rail
            usable_height = panel_height - 2 * rail
            checks_for_panel = []
            if rail < min_rail:
                errors.append(
                    {
                        "code": "EDGE_RAIL_TOO_SMALL",
                        "message": f"Edge rail {rail} mm is below the {min_rail} mm process minimum.",
                    }
                )
                checks_for_panel.append(("EDGE_RAIL", False))
            else:
                checks_for_panel.append(("EDGE_RAIL", True))
            columns = rows = 0
            if board_width > 0 and board_height > 0 and usable_width > 0 and usable_height > 0:
                columns = int(math.floor((usable_width + gap) / (board_width + gap)))
                rows = int(math.floor((usable_height + gap) / (board_height + gap)))
            count = max(0, columns) * max(0, rows)
            utilization = (
                count * board_width * board_height / (panel_width * panel_height)
                if board_width > 0 and board_height > 0
                else 0
            )
            if count < 1:
                errors.append(
                    {
                        "code": "PANEL_FIT_FAILED",
                        "message": f"Board {board_width} x {board_height} mm does not fit the panel.",
                    }
                )
            if min_panels is not None:
                try:
                    required = int(min_panels)
                except (TypeError, ValueError):
                    required = 0
                if required > 0 and count < required:
                    errors.append(
                        {
                            "code": "PANEL_TOO_FEW",
                            "message": f"Panel yields {count} boards, below the requested {required}.",
                        }
                    )
            if count > 0 and utilization < 0.5:
                warnings.append(
                    {
                        "code": "PANEL_LOW_UTILIZATION",
                        "message": f"Panel utilization is {round(utilization * 100, 1)}%.",
                    }
                )
            details["panel"] = {
                "checked": True,
                "widthMm": round2(panel_width),
                "heightMm": round2(panel_height),
                "gapMm": round2(gap),
                "edgeRailMm": round2(rail),
                "usableWidthMm": round2(usable_width),
                "usableHeightMm": round2(usable_height),
                "columns": columns,
                "rows": rows,
                "count": count,
                "utilization": round2(utilization),
            }
            checks.append(
                {
                    "code": "PANEL_FIT",
                    "passed": count >= 1
                    and all(entry[1] for entry in checks_for_panel),
                    "detail": f"{columns} x {rows} = {count} boards, "
                    f"utilization {round(utilization * 100, 1)}%",
                }
            )

    details["impedance"] = {"checked": False, "reason": "no impedance rules"}
    rules = impedance.get("rules") if isinstance(impedance, dict) else None
    stackup = impedance.get("stackup") if isinstance(impedance, dict) else None
    if isinstance(rules, list) and len(rules) > 0:
        if not isinstance(stackup, dict):
            errors.append(
                {
                    "code": "STACKUP_MISSING",
                    "message": "Impedance rules require a stackup with dielectricHeightMm, "
                    "traceThicknessMm and dielectricConstant.",
                }
            )
            details["impedance"] = {"checked": False, "reason": "stackup missing"}
        else:
            try:
                height = float(stackup.get("dielectricHeightMm"))
                thickness = float(stackup.get("traceThicknessMm"))
                er = float(stackup.get("dielectricConstant"))
            except (TypeError, ValueError):
                height = thickness = er = 0
            if height <= 0 or thickness <= 0 or er <= 0:
                errors.append(
                    {
                        "code": "STACKUP_INVALID",
                        "message": "Stackup values must be positive numbers.",
                    }
                )
                details["impedance"] = {"checked": False, "reason": "invalid stackup"}
            else:
                results = []
                for index, rule in enumerate(rules):
                    if not isinstance(rule, dict):
                        continue
                    try:
                        width = float(rule.get("traceWidthMm"))
                        target = float(rule.get("targetOhm"))
                    except (TypeError, ValueError):
                        errors.append(
                            {
                                "code": "IMPEDANCE_SPEC_INVALID",
                                "message": f"Impedance rule #{index + 1} needs traceWidthMm and targetOhm.",
                            }
                        )
                        continue
                    if width <= 0 or target <= 0:
                        errors.append(
                            {
                                "code": "IMPEDANCE_SPEC_INVALID",
                                "message": f"Impedance rule #{index + 1} values must be positive.",
                            }
                        )
                        continue
                    argument = 5.98 * height / (0.8 * width + thickness)
                    if argument <= 0:
                        continue
                    computed = 87.0 / math.sqrt(er + 1.41) * math.log(argument)
                    tolerance = rule.get("toleranceOhm")
                    if tolerance is None:
                        tolerance = target * DEFAULT_TOLERANCE_RATIO
                    else:
                        try:
                            tolerance = float(tolerance)
                        except (TypeError, ValueError):
                            tolerance = target * DEFAULT_TOLERANCE_RATIO
                    passed = abs(computed - target) <= tolerance
                    results.append(
                        {
                            "name": rule.get("name"),
                            "net": rule.get("net"),
                            "traceWidthMm": round2(width),
                            "targetOhm": round2(target),
                            "toleranceOhm": round2(tolerance),
                            "computedOhm": round2(computed),
                            "passed": passed,
                        }
                    )
                    if not passed:
                        errors.append(
                            {
                                "code": "IMPEDANCE_OUT_OF_TOLERANCE",
                                "message": f"Rule {rule.get('name') or rule.get('net') or index + 1}: "
                                f"{round(computed, 2)} ohm vs target {target} ± {round(tolerance, 2)} ohm.",
                            }
                        )
                details["impedance"] = {
                    "checked": True,
                    "stackup": {
                        "dielectricHeightMm": round2(height),
                        "traceThicknessMm": round2(thickness),
                        "dielectricConstant": round2(er),
                    },
                    "rules": results,
                }
                checks.append(
                    {
                        "code": "IMPEDANCE",
                        "passed": all(entry["passed"] for entry in results),
                        "detail": f"{len(results)} microstrip rules",
                    }
                )

    details["checks"] = checks
    details["warnings"] = warnings
    passed = not errors
    evidence = [
        {"kind": "board", "detail": f"{board_info.get('widthMm', 0)} x {board_info.get('heightMm', 0)} mm, closed={board_info['closed']}"},
    ]
    if details["panel"].get("checked"):
        evidence.append(
            {
                "kind": "panel",
                "detail": f"{details['panel']['columns']} x {details['panel']['rows']} = {details['panel']['count']}",
            }
        )
    if details["impedance"].get("checked"):
        evidence.append(
            {"kind": "impedance", "detail": f"{len(details['impedance']['rules'])} rules"}
        )
    emit(passed, evidence, errors, details)
    return 0


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        return fail("INVALID_INPUT", str(exc), {}, None, 2)
    if not isinstance(request, dict):
        return fail("INVALID_INPUT", "request must be a JSON object.", {}, None, 2)
    project_path = request.get("projectPath")
    if not isinstance(project_path, str) or not project_path.strip():
        return fail("INVALID_INPUT", "projectPath must be a non-empty string.", {}, None, 2)
    if not os.path.isfile(project_path):
        return fail("PCB_NOT_FOUND", f"PCB file not found: {project_path}", {})
    return check_board(project_path, request.get("panel"), request.get("impedance"))


if __name__ == "__main__":
    sys.exit(main())
