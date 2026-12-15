#!/usr/bin/env python3
"""Generate a deterministic, ERC-checked KiCad schematic from a design spec.

The input is the JSON design specification produced by Heimdall's
``buildDesignSpec``. This script intentionally supports a small, explainable
circuit vocabulary for the beta: a power input, an optional 3.3 V regulator,
one MCU, I2C sensors/display, two pull-ups, and a ground power flag. Unknown
blocks are ignored; the design spec's gaps are where unsupported requests are
surfaced.

The generated file embeds its own symbols (no external symbol library is
required to open it) and uses a deterministic UUID namespace. When KiCad is
available the file is immediately validated with ``kicad-cli sch erc``;
error-level violations fail the result instead of claiming a usable schematic.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from toolchain import locate_kicad_cli  # noqa: E402

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_generate_schematic"
LIBRARY_VERSION = "hermod-thor-generate-schematic@0.1.0"
UUID_NAMESPACE = uuid.UUID("8f8f4f1e-6f9f-5b4f-9b6e-2e4d8f0c1a77")
MAX_SCHEMATIC_BYTES = 4 * 1024 * 1024
GRID = 2.54
PIN_LENGTH = 7.62
STUB = 2.54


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


def esc(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def uid(name):
    return str(uuid.uuid5(UUID_NAMESPACE, name))


def is_object(value):
    return isinstance(value, dict)


def object_list(value):
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def text(value, default=""):
    return value.strip() if isinstance(value, str) else default


def symbol_def(lib_id, ref_prefix, pin_specs, width=10.16, height=10.16):
    """Render one embedded symbol definition.

    ``pin_specs`` is a list of (number, name, type, x, y, angle). Pin y
    coordinates are in symbol space; instance placement flips y, which the
    generated connections account for.
    """
    symbol_name = lib_id.split(":", 1)[1]
    rows = []
    rows.append(f'    (symbol "{esc(lib_id)}"')
    rows.append("      (pin_names (offset 1.016))")
    rows.append("      (exclude_from_sim no)")
    rows.append("      (in_bom yes)")
    rows.append("      (on_board yes)")
    rows.append(
        f'      (property "Reference" "{ref_prefix}" (at 0 {height / 2 + 3:.2f} 0) '
        "(effects (font (size 1.27 1.27))))"
    )
    rows.append(
        f'      (property "Value" "{symbol_name}" (at 0 {-height / 2 - 3:.2f} 0) '
        "(effects (font (size 1.27 1.27))))"
    )
    rows.append(
        '      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))'
    )
    rows.append(
        '      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))'
    )
    rows.append(f'      (symbol "{symbol_name}_0_1"')
    rows.append(
        f"        (rectangle (start {-width / 2:.2f} {-height / 2:.2f}) "
        f"(end {width / 2:.2f} {height / 2:.2f}) "
        "(stroke (width 0.254) (type default)) (fill (type background)))"
    )
    rows.append("      )")
    rows.append(f'      (symbol "{symbol_name}_1_1"')
    for pin_number, pin_name, pin_type, x, y, angle in pin_specs:
        rows.append(
            f"        (pin {pin_type} line (at {x:.2f} {y:.2f} {angle}) "
            f"(length {STUB:.2f})"
        )
        rows.append(
            f'          (name "{esc(pin_name)}" (effects (font (size 1.0 1.0))))'
        )
        rows.append(
            f'          (number "{esc(pin_number)}" (effects (font (size 1.0 1.0)))))'
        )
    rows.append("      )")
    rows.append("    )")
    return "\n".join(rows)


def side_pins(prefix, entries, side):
    """Convert (number, name, type) tuples into symbol pin specs.

    All generated pins sit on a 1.27 mm grid. The symbol y axis is inverted by
    the schematic instance transform, so the connection code subtracts y.
    """
    total = len(entries)
    result = []
    for index, (number, name, pin_type) in enumerate(entries):
        y = (total // 2) * GRID - index * GRID
        x = -PIN_LENGTH if side == "left" else PIN_LENGTH
        angle = 0 if side == "left" else 180
        result.append((number, name, pin_type, x, y, angle))
    return result


class Part:
    def __init__(self, lib_id, reference, value, x, y, left, right, uuid_name):
        self.lib_id = lib_id
        self.reference = reference
        self.value = value
        self.x = x
        self.y = y
        self.left = left
        self.right = right
        self.uuid_name = uuid_name

    def pin_endpoint(self, side, index):
        entries = self.left if side == "left" else self.right
        total = len(entries)
        y_local = (total // 2) * GRID - index * GRID
        x = self.x - PIN_LENGTH if side == "left" else self.x + PIN_LENGTH
        return x, self.y - y_local

    def render(self, project_root):
        rows = []
        rows.append("  (symbol")
        rows.append(f'    (lib_id "{esc(self.lib_id)}")')
        rows.append(f"    (at {self.x:.2f} {self.y:.2f} 0)")
        rows.append("    (unit 1)")
        rows.append("    (exclude_from_sim no)")
        rows.append("    (in_bom yes)")
        rows.append("    (on_board yes)")
        rows.append("    (dnp no)")
        rows.append(f'    (uuid "{uid(self.uuid_name)}")')
        rows.append(
            f'    (property "Reference" "{esc(self.reference)}" '
            f'(at {self.x + 2:.2f} {self.y - 2:.2f} 0) '
            "(effects (font (size 1.27 1.27)) (justify left)))"
        )
        rows.append(
            f'    (property "Value" "{esc(self.value)}" '
            f'(at {self.x + 2:.2f} {self.y + 2:.2f} 0) '
            "(effects (font (size 1.27 1.27)) (justify left)))"
        )
        rows.append(
            f'    (property "Footprint" "" (at {self.x:.2f} {self.y:.2f} 0) '
            "(effects (font (size 1.27 1.27)) hide))"
        )
        rows.append(
            f'    (property "Datasheet" "~" (at {self.x:.2f} {self.y:.2f} 0) '
            "(effects (font (size 1.27 1.27)) hide))"
        )
        for pin_number, _, _ in self.left + self.right:
            rows.append(
                f'    (pin "{esc(pin_number)}" '
                f'(uuid "{uid(self.uuid_name + "-pin-" + pin_number)}"))'
            )
        rows.append("    (instances")
        rows.append('      (project "hermod-design"')
        rows.append(f'        (path "/{project_root}"')
        rows.append(
            f'          (reference "{esc(self.reference)}") (unit 1))))'
        )
        rows.append("  )")
        return "\n".join(rows)


def build_circuit(spec):
    """Map the design spec's blocks to a small deterministic circuit.

    Returns (parts, connections, notes). ``connections`` entries are
    (part, side, pin_index, net_name).
    """
    blocks = object_list(spec.get("blocks"))
    block_ids = {text(block.get("id")) for block in blocks}
    block_types = {text(block.get("selectionType")) for block in blocks}
    power = spec.get("power") if is_object(spec.get("power")) else {}
    interfaces = object_list(spec.get("interfaces"))
    interface_kinds = {text(interface.get("kind")) for interface in interfaces}
    rails = object_list(power.get("rails"))
    rail_by_id = {text(rail.get("id")): rail for rail in rails}

    has_power_input = "power-input" in block_ids or "power.input" in block_types
    has_regulation = "power-regulation" in block_ids or "power.regulation" in block_types
    has_mcu = "mcu" in block_ids or "compute.mcu" in block_types
    sensors = [
        block
        for block in blocks
        if text(block.get("id")) in ("sensor-temperature", "sensor-humidity", "display")
        or text(block.get("selectionType")).startswith(
            ("sense.", "interface.display")
        )
    ]

    has_i2c = "i2c" in interface_kinds or bool(sensors)
    has_usb = (
        "usb" in block_ids
        or "interface.usb" in block_types
        or "usb" in interface_kinds
    )

    if not has_power_input:
        raise ValueError("design spec has no power-input block")
    if not has_mcu:
        raise ValueError("design spec has no mcu block")

    parts = []
    connections = []
    notes = []

    input_rail = rail_by_id.get("vin") or rail_by_id.get("vbat")
    input_net = "VIN"
    regulated_net = "+3V3"
    sensor_net = regulated_net if has_regulation else input_net

    if has_usb:
        j1 = Part(
            "hermod:USBConnector",
            "J1",
            "USB",
            50.8,
            50.8,
            [
                ("1", "VBUS", "power_out"),
                ("2", "GND", "power_in"),
                ("3", "D-", "bidirectional"),
                ("4", "D+", "bidirectional"),
            ],
            [],
            "J1",
        )
        parts.append(j1)
        connections.extend(
            [
                (j1, "left", 0, input_net),
                (j1, "left", 1, "GND"),
                (j1, "left", 2, "USB_DM"),
                (j1, "left", 3, "USB_DP"),
            ]
        )
        notes.append("USB connector J1 carries VBUS/GND and routes D-/D+ to the MCU.")
    else:
        j1 = Part(
            "hermod:PowerInput",
            "J1",
            text(input_rail.get("label"), "Power input") if input_rail else "Power input",
            50.8,
            50.8,
            [("1", "VBUS", "power_out"), ("2", "GND", "power_in")],
            [],
            "J1",
        )
        parts.append(j1)
        connections.extend(
            [
                (j1, "left", 0, input_net),
                (j1, "left", 1, "GND"),
            ]
        )

    regulator = None
    if has_regulation:
        regulator = Part(
            "hermod:LDO3V3",
            "U1",
            "3.3 V LDO",
            101.6,
            50.8,
            [("1", "VIN", "power_in"), ("2", "GND", "power_in"), ("3", "EN", "input")],
            [("4", "VOUT", "power_out")],
            "U1",
        )
        parts.append(regulator)
        connections.extend(
            [
                (regulator, "left", 0, input_net),
                (regulator, "left", 1, "GND"),
                (regulator, "left", 2, input_net),
                (regulator, "right", 0, regulated_net),
            ]
        )

    mcu_left = [("1", "VDD", "power_in"), ("2", "GND", "power_in")]
    mcu_right = []
    mcu_right_nets = []
    pin_number = 3
    if has_i2c:
        mcu_right.extend(
            [
                (str(pin_number), "SDA", "bidirectional"),
                (str(pin_number + 1), "SCL", "bidirectional"),
            ]
        )
        mcu_right_nets.extend(["SDA", "SCL"])
        pin_number += 2
    if has_usb:
        mcu_right.extend(
            [
                (str(pin_number), "USB_DM", "bidirectional"),
                (str(pin_number + 1), "USB_DP", "bidirectional"),
            ]
        )
        mcu_right_nets.extend(["USB_DM", "USB_DP"])
        pin_number += 2
    mcu = Part("hermod:MCU", "U2", "MCU", 177.8, 50.8, mcu_left, mcu_right, "U2")
    parts.append(mcu)
    connections.extend([(mcu, "left", 0, sensor_net), (mcu, "left", 1, "GND")])
    for index, net in enumerate(mcu_right_nets):
        connections.append((mcu, "right", index, net))

    for index, block in enumerate(sensors):
        ref = f"U{index + 3}"
        part = Part(
            "hermod:SensorI2C",
            ref,
            text(block.get("title"), "I2C device"),
            177.8 + 50.8 * index,
            101.6,
            [("1", "VDD", "power_in"), ("2", "GND", "power_in")],
            [("3", "SDA", "bidirectional"), ("4", "SCL", "bidirectional")],
            ref,
        )
        parts.append(part)
        connections.extend(
            [
                (part, "left", 0, sensor_net),
                (part, "left", 1, "GND"),
                (part, "right", 0, "SDA"),
                (part, "right", 1, "SCL"),
            ]
        )

    if has_i2c:
        for index, (ref, net) in enumerate((("R1", "SDA"), ("R2", "SCL"))):
            part = Part(
                "hermod:R",
                ref,
                "4.7k",
                101.6,
                101.6 + 25.4 * index,
                [("1", "~", "passive")],
                [("2", "~", "passive")],
                ref,
            )
            parts.append(part)
            connections.extend(
                [
                    (part, "left", 0, regulated_net if has_regulation else input_net),
                    (part, "right", 0, net),
                ]
            )
        notes.append("I2C pull-ups R1/R2 connect to the logic rail.")

    if not has_regulation:
        notes.append("No regulator block; the MCU and sensors use the input rail directly.")

    logic_net = sensor_net
    c1 = Part(
        "hermod:C",
        "C1",
        "100nF",
        50.8,
        152.4,
        [("1", "~", "passive")],
        [("2", "~", "passive")],
        "C1",
    )
    parts.append(c1)
    connections.extend([(c1, "left", 0, logic_net), (c1, "right", 0, "GND")])
    notes.append(f"Decoupling capacitor C1 (100 nF) sits on the {logic_net} logic rail.")

    if has_regulation:
        c2 = Part(
            "hermod:C",
            "C2",
            "1uF",
            101.6,
            152.4,
            [("1", "~", "passive")],
            [("2", "~", "passive")],
            "C2",
        )
        parts.append(c2)
        connections.extend([(c2, "left", 0, input_net), (c2, "right", 0, "GND")])
        notes.append(f"Decoupling capacitor C2 (1 uF) sits on the {input_net} input rail.")

    return parts, connections, notes, input_net, regulated_net, sensor_net


def symbol_pin_specs(part):
    return side_pins(part.reference, part.left, "left") + side_pins(
        part.reference, part.right, "right"
    )


def render_schematic(spec, parts, connections):
    name = "Untitled design"
    requirement = spec.get("requirement")
    if is_object(requirement):
        name = text(requirement.get("name"), name)
    project_root = uid("project:" + name)

    flag = Part(
        "hermod:PWR_FLAG",
        "#FLG01",
        "PWR_FLAG",
        50.8,
        101.6,
        [("1", "pwr", "power_out")],
        [],
        "FLG1",
    )
    parts.append(flag)

    libs = []
    seen = set()
    for part in parts:
        if part.lib_id in seen:
            continue
        seen.add(part.lib_id)
        libs.append(
            symbol_def(
                part.lib_id,
                part.reference.rstrip("0123456789") or "X",
                symbol_pin_specs(part),
                width=10.16 if part.lib_id not in ("hermod:R", "hermod:C") else 5.08,
                height=10.16 if part.lib_id not in ("hermod:R", "hermod:C") else 5.08,
            )
        )

    wires = []
    labels = []

    def add_connection(part, side, index, net):
        x, y = part.pin_endpoint(side, index)
        if side == "left":
            end_x = x - STUB
            label_x = end_x
            justify = "right"
        else:
            end_x = x + STUB
            label_x = end_x
            justify = "left"
        wire_uuid = uid(f"wire:{part.uuid_name}:{side}:{index}:{net}")
        label_uuid = uid(f"label:{part.uuid_name}:{side}:{index}:{net}")
        wires.append(
            f'  (wire (pts (xy {x:.2f} {y:.2f}) (xy {end_x:.2f} {y:.2f})) '
            f'(stroke (width 0) (type default)) (uuid "{wire_uuid}"))'
        )
        labels.append(
            f'  (label "{esc(net)}" (at {label_x:.2f} {y:.2f} 0) '
            f'(effects (font (size 1.27 1.27)) (justify {justify} bottom)) '
            f'(uuid "{label_uuid}"))'
        )

    for part, side, index, net in connections:
        add_connection(part, side, index, net)

    # The ground power flag drives the GND net; it is the only power source on
    # that net. The input connector and regulator each drive their own net.
    add_connection(flag, "left", 0, "GND")

    body = "\n".join(
        [
            "(kicad_sch",
            "  (version 20231120)",
            '  (generator "hermod-synth")',
            '  (generator_version "0.1.0")',
            f'  (uuid "{project_root}")',
            '  (paper "A4")',
            "  (lib_symbols",
            "\n".join(libs),
            "  )",
            "\n".join(part.render(project_root) for part in parts),
            "\n".join(wires),
            "\n".join(labels),
            '  (sheet_instances (path "/" (page "1")))',
            ")",
            "",
        ]
    )
    return body, project_root


def validate_with_kicad(path, kicad_cli, output_dir):
    report_path = os.path.join(output_dir, "schematic-erc.json")
    command = [
        kicad_cli,
        "sch",
        "erc",
        "--format",
        "json",
        "--severity-all",
        "--output",
        report_path,
        path,
    ]
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 - return structured evidence
        return {
            "passed": False,
            "errors": [{"code": "ERC_FAILED", "message": str(exc)}],
            "warnings": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    if not os.path.isfile(report_path):
        return {
            "passed": False,
            "errors": [
                {
                    "code": "ERC_FAILED",
                    "message": (proc.stderr or proc.stdout or "kicad-cli produced no ERC report.").strip(),
                }
            ],
            "warnings": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    try:
        with open(report_path, "r", encoding="utf-8") as handle:
            report = json.load(handle)
    except Exception as exc:  # noqa: BLE001
        return {
            "passed": False,
            "errors": [{"code": "ERC_FAILED", "message": f"ERC report is not JSON: {exc}"}],
            "warnings": [],
            "reportPath": report_path,
            "command": " ".join(command),
        }

    errors = []
    warnings = []
    sheets = report.get("sheets") if isinstance(report, dict) else None
    for sheet in object_list(sheets):
        for violation in object_list(sheet.get("violations")):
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
    return {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "reportPath": report_path,
        "command": " ".join(command),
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
            output_path = os.path.join(output_dir, "schematic.kicad_sch")
        else:
            output_path = os.path.join(tempfile.gettempdir(), "hermod-design", "schematic.kicad_sch")
    output_path = os.path.abspath(output_path)
    if not output_path.lower().endswith(".kicad_sch"):
        emit(
            False,
            [{"kind": "input", "detail": "outputPath must end with .kicad_sch."}],
            [{"code": "INVALID_INPUT", "message": "outputPath must end with .kicad_sch."}],
            {"outputPath": output_path},
        )
        return 2

    try:
        parts, connections, notes, input_net, regulated_net, sensor_net = build_circuit(spec)
        document, project_root = render_schematic(spec, parts, connections)
    except Exception as exc:  # noqa: BLE001 - report specification errors
        emit(
            False,
            [{"kind": "input", "detail": "design spec could not be mapped to a circuit."}],
            [{"code": "INVALID_DESIGN_SPEC", "message": str(exc)}],
            {"outputPath": output_path},
        )
        return 2

    encoded = document.encode("utf-8")
    if len(encoded) > MAX_SCHEMATIC_BYTES:
        emit(
            False,
            [{"kind": "schematic", "detail": f"generated schematic exceeds {MAX_SCHEMATIC_BYTES} bytes"}],
            [{"code": "SCHEMATIC_TOO_LARGE", "message": "generated schematic is too large."}],
            {"outputPath": output_path, "bytes": len(encoded)},
        )
        return 0

    directory = os.path.dirname(output_path)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".hermod-sch-", suffix=".kicad_sch", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(document)
        os.replace(temp_path, output_path)
    except Exception as exc:  # noqa: BLE001
        emit(
            False,
            [{"kind": "schematic", "detail": "schematic could not be written."}],
            [{"code": "SCHEMATIC_WRITE_FAILED", "message": str(exc)}],
            {"outputPath": output_path},
        )
        return 0

    details = {
        "schematicPath": output_path,
        "bytes": os.path.getsize(output_path),
        "projectRoot": project_root,
        "inputNet": input_net,
        "logicNet": sensor_net,
        "regulatedNet": regulated_net,
        "componentCount": len(parts),
        "components": [
            {"ref": part.reference, "value": part.value, "libId": part.lib_id}
            for part in parts
        ],
        "connections": [
            {
                "ref": part.reference,
                "side": side,
                "pin": (part.left if side == "left" else part.right)[index][0],
                "net": net,
            }
            for part, side, index, net in connections
        ],
        "notes": notes,
    }

    evidence = [
        {"kind": "schematic", "detail": f"{output_path} ({details['bytes']} bytes)"},
        {"kind": "components", "detail": f"{len(parts)} components"},
        {"kind": "generator", "detail": "deterministic embedded-symbol KiCad schematic"},
    ]

    validate = request.get("validate", True)
    if validate is not False:
        kicad_cli = locate_kicad_cli(request.get("kicadCliPath"))
        if not kicad_cli:
            details["erc"] = {"passed": False, "skipped": "KICAD_MISSING"}
            emit(
                False,
                evidence
                + [{"kind": "kicad_cli", "detail": "kicad-cli not found on PATH."}],
                [
                    {
                        "code": "KICAD_MISSING",
                        "message": "kicad-cli is required to validate the generated schematic; install KiCad and retry.",
                    }
                ],
                details,
            )
            return 0
        erc = validate_with_kicad(output_path, kicad_cli, directory)
        details["erc"] = erc
        evidence.append(
            {
                "kind": "erc",
                "detail": f"{len(erc['errors'])} error(s), {len(erc['warnings'])} warning(s)",
            }
        )
        if not erc["passed"]:
            errors = [
                {
                    "code": "ERC_ERROR",
                    "message": f"{entry['type']}: {entry['description']}",
                }
                for entry in erc["errors"]
            ]
            emit(False, evidence, errors, details)
            return 0

    emit(True, evidence, [], details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
