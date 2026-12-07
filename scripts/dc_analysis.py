#!/usr/bin/env python3
"""Deterministic lumped DC analysis for supply rails.

Each rail is modelled as an ideal source behind series resistive elements
(load switch RdsOn, connector contact resistance, cable, ferrite DCR) feeding
parallel loads. Closed-form arithmetic only: no SPICE, no network access.

Input (stdin JSON), all voltages in volts, currents in amperes:
{
  "rails": [
    {
      "id": "5v",
      "label": "5V rail",
      "sourceVoltage": 5.0,
      "maxCurrent": 2.0,
      "elements": [{"id": "load-switch", "kind": "switch", "resistanceOhm": 0.05}],
      "loads": [
        {"id": "mcu", "cardId": "dc_mcu", "voltageMin": 3.0, "voltageMax": 3.6, "currentA": 0.3}
      ]
    }
  ]
}
"""

import json
import math
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_dc_analysis"
LIBRARY_VERSION = "hermod-thor-dc@0.1.0"
EPSILON = 1e-9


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


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def normalize_elements(raw):
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return None, "elements must be an array"
    elements = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            return None, f"elements[{index}] must be an object"
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            return None, f"elements[{index}].id must be a non-empty string"
        resistance = number(entry.get("resistanceOhm"))
        if resistance is None or resistance < 0:
            return None, f"elements[{index}].resistanceOhm must be a non-negative number"
        elements.append(
            {
                "id": identifier,
                "kind": entry.get("kind") if isinstance(entry.get("kind"), str) else "series",
                "resistanceOhm": resistance,
            }
        )
    return elements, None


def normalize_loads(raw, rail_id):
    if not isinstance(raw, list) or not raw:
        return None, f"rail {rail_id}: loads must be a non-empty array"
    loads = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            return None, f"rail {rail_id}: loads[{index}] must be an object"
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            return None, f"rail {rail_id}: loads[{index}].id must be a non-empty string"
        current = number(entry.get("currentA"))
        if current is None or current < 0:
            return None, f"rail {rail_id}: loads[{index}].currentA must be a non-negative number"
        minimum = None if entry.get("voltageMin") is None else number(entry.get("voltageMin"))
        maximum = None if entry.get("voltageMax") is None else number(entry.get("voltageMax"))
        if entry.get("voltageMin") is not None and minimum is None:
            return None, f"rail {rail_id}: loads[{index}].voltageMin must be a finite number"
        if entry.get("voltageMax") is not None and maximum is None:
            return None, f"rail {rail_id}: loads[{index}].voltageMax must be a finite number"
        if minimum is not None and maximum is not None and minimum > maximum:
            return None, f"rail {rail_id}: loads[{index}].voltageMin must not exceed voltageMax"
        loads.append(
            {
                "id": identifier,
                "cardId": entry.get("cardId") if isinstance(entry.get("cardId"), str) else None,
                "currentA": current,
                "voltageMin": minimum,
                "voltageMax": maximum,
            }
        )
    return loads, None


def normalize_rails(raw):
    if not isinstance(raw, list) or not raw:
        return None, "rails must be a non-empty array"
    rails = []
    seen = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            return None, f"rails[{index}] must be an object"
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            return None, f"rails[{index}].id must be a non-empty string"
        if identifier in seen:
            return None, f"rails[{index}].id {identifier} is duplicated"
        seen.add(identifier)
        source = number(entry.get("sourceVoltage"))
        if source is None or source <= 0:
            return None, f"rail {identifier}: sourceVoltage must be a positive number"
        maximum = None if entry.get("maxCurrent") is None else number(entry.get("maxCurrent"))
        if entry.get("maxCurrent") is not None and (maximum is None or maximum < 0):
            return None, f"rail {identifier}: maxCurrent must be a non-negative number"
        elements, error = normalize_elements(entry.get("elements"))
        if error is not None:
            return None, f"rail {identifier}: {error}"
        loads, error = normalize_loads(entry.get("loads"), identifier)
        if error is not None:
            return None, error
        rails.append(
            {
                "id": identifier,
                "label": entry.get("label") if isinstance(entry.get("label"), str) else identifier,
                "sourceVoltage": source,
                "maxCurrent": maximum,
                "elements": elements,
                "loads": loads,
            }
        )
    return rails, None


def analyze_rail(rail):
    errors = []
    total_current = sum(load["currentA"] for load in rail["loads"])
    series_resistance = sum(element["resistanceOhm"] for element in rail["elements"])
    voltage_drop = total_current * series_resistance
    load_voltage = rail["sourceVoltage"] - voltage_drop

    if rail["maxCurrent"] is not None and total_current > rail["maxCurrent"] + EPSILON:
        errors.append(
            {
                "code": "RAIL_OVERCURRENT",
                "message": (
                    f"Rail {rail['id']} draws {total_current:.6g} A, above maxCurrent "
                    f"{rail['maxCurrent']:.6g} A."
                ),
                "refDes": rail["id"],
            }
        )

    if load_voltage <= 0:
        errors.append(
            {
                "code": "RAIL_COLLAPSE",
                "message": (
                    f"Rail {rail['id']} collapses to {load_voltage:.6g} V after a "
                    f"{voltage_drop:.6g} V drop."
                ),
                "refDes": rail["id"],
            }
        )

    load_results = []
    for load in rail["loads"]:
        status = "ok"
        margin_min = None
        margin_max = None
        if load["voltageMin"] is not None:
            margin_min = round(load_voltage - load["voltageMin"], 6)
            if load_voltage < load["voltageMin"] - EPSILON:
                status = "undervoltage"
                errors.append(
                    {
                        "code": "LOAD_UNDERVOLTAGE",
                        "message": (
                            f"Load {load['id']} sees {load_voltage:.6g} V, below voltageMin "
                            f"{load['voltageMin']:.6g} V."
                        ),
                        "refDes": load["id"],
                    }
                )
        if load["voltageMax"] is not None:
            margin_max = round(load["voltageMax"] - load_voltage, 6)
            if load_voltage > load["voltageMax"] + EPSILON:
                status = "overvoltage"
                errors.append(
                    {
                        "code": "LOAD_OVERVOLTAGE",
                        "message": (
                            f"Load {load['id']} sees {load_voltage:.6g} V, above voltageMax "
                            f"{load['voltageMax']:.6g} V."
                        ),
                        "refDes": load["id"],
                    }
                )
        load_results.append(
            {
                "id": load["id"],
                "cardId": load["cardId"],
                "voltage": round(load_voltage, 6),
                "currentA": load["currentA"],
                "status": status,
                "margin": {"min": margin_min, "max": margin_max},
            }
        )

    elements = [
        {
            "id": element["id"],
            "kind": element["kind"],
            "resistanceOhm": element["resistanceOhm"],
            "dropV": round(total_current * element["resistanceOhm"], 6),
        }
        for element in rail["elements"]
    ]

    return (
        {
            "id": rail["id"],
            "label": rail["label"],
            "sourceVoltage": rail["sourceVoltage"],
            "seriesResistance": round(series_resistance, 6),
            "totalCurrentA": round(total_current, 6),
            "voltageDrop": round(voltage_drop, 6),
            "loadVoltage": round(load_voltage, 6),
            "maxCurrent": rail["maxCurrent"],
            "utilization": round(total_current / rail["maxCurrent"], 6)
            if rail["maxCurrent"] not in (None, 0)
            else None,
            "elements": elements,
            "loads": load_results,
        },
        errors,
    )


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        emit(
            False,
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            [{"code": "INVALID_POWER_DC", "message": str(exc)}],
            {},
        )
        return 2

    if not isinstance(request, dict):
        emit(
            False,
            [{"kind": "input", "detail": "request must be a JSON object."}],
            [{"code": "INVALID_POWER_DC", "message": "request must be a JSON object."}],
            {},
        )
        return 2

    rails, error = normalize_rails(request.get("rails"))
    if error is not None:
        emit(
            False,
            [{"kind": "input", "detail": error}],
            [{"code": "INVALID_POWER_DC", "message": error}],
            {},
        )
        return 0

    details = {"method": "lumped-series-dc", "confidence": "high", "rails": []}
    errors = []
    for rail in rails:
        result, rail_errors = analyze_rail(rail)
        details["rails"].append(result)
        errors.extend(rail_errors)

    passed = not errors
    evidence = [
        {
            "kind": "ruleset",
            "detail": (
                "Lumped-series DC rail analysis: resistive drop, per-load voltage window, "
                "and current budget. No SPICE transients or AC effects."
            ),
        },
        {
            "kind": "count",
            "detail": (
                f"Analyzed {len(rails)} rail(s) and "
                f"{sum(len(rail['loads']) for rail in rails)} load(s); {len(errors)} violation(s)."
            ),
        },
        {
            "kind": "confidence",
            "detail": "high for static resistive budgets; not a substitute for load-transient or AC analysis.",
        },
    ]
    emit(passed, evidence, errors, details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
