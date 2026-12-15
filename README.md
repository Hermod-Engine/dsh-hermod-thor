<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor — Hermod electrical executor

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Pre-release: `dsh-hermod@0.1.0` is published on npm as part of the Hermod bundle.

Thor turns your product specification into real electrical design files and checks them with KiCad. Every result is structured evidence with a tool version, file paths, warnings and error codes — nothing is reported as passed unless KiCad actually agreed.

## What it does for you

- **Generates a schematic from a design specification.** Builds a KiCad schematic with power input (or a USB Type-C connector when a USB data interface is requested, including D-/D+ routed to the MCU), optional 3.3 V regulator and decoupling capacitors, MCU, I²C sensors/display, pull-ups and ground, then runs real ERC before reporting success.
- **Generates an envelope-aware PCB.** Places parts on a deterministic grid that fits your enclosure envelope (connector anchored, decoupling capacitors beside their targets, high-fanout nets down-weighted), routes a two-layer board with vias, and runs real DRC. The result includes placement, bus-lane order and routing metrics (HPWL, riser, bus and total track length).
- **Exports everything downstream needs**: schematic SVG with wire/pin geometry for live highlighting, PCB top-view SVG, BOM CSV, netlist in eight formats, STEP for mechanical checks, and manufacturing packages (Gerbers, Excellon drill, pick-and-place position CSV).
- **Checks what matters**: real ERC and DRC with normalized violation references/nets; BOM lint (missing MPN, duplicates, lifecycle); DC power analysis (rail voltage drop, load windows, current budget); DFM pre-checks (board-outline closure, panelization utilization, edge-rail rules, IPC-2141 microstrip impedance); environment diagnostics.
- **Never pretends**: if KiCad is missing or a file/export fails, it returns a structured code such as `KICAD_MISSING`, `ERC_ERROR`, `DRC_ERROR`, `BOARD_ENVELOPE_TOO_SMALL` or `IMPEDANCE_OUT_OF_TOLERANCE`.

## Architecture at a glance

[![Thor electrical pipeline](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.en.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.en.svg)

*From design specification to schematic, board, STEP and manufacturing evidence through Python scripts and `kicad-cli`.*

## Use it from the canvas

You do not need to call tools manually. In the Hermod canvas:

- The product design tab uses Thor to generate the schematic and PCB and shows component/net counts, warnings, layout metrics and connector placement.
- The electrical checkpoint runs ERC and DRC and links violations to schematic pins and PCB pads.
- The manufacturing tab uses Thor to generate Gerber/drill/position files and DFM results.

## Tools

| Tool | What it returns |
| --- | --- |
| `thor_check_environment` | KiCad availability and version, Python environment |
| `thor_generate_schematic` | Generated `.kicad_sch`, component/net counts, real ERC result |
| `thor_generate_board` | Generated `.kicad_pcb`, placement, routing metrics, connectors, real DRC result |
| `thor_export_schematic` | Inline-ready SVG plus parsed components, nets, pins, wires |
| `thor_export_pcb` | PCB SVG drawing for preview |
| `thor_run_erc` / `thor_run_drc` | Normalized violations with references and nets |
| `thor_export_bom` | BOM rows parsed from KiCad CSV export |
| `thor_export_netlist` | Netlist in eight formats with line count and byte size |
| `thor_export_step` | Board STEP model with absolute output path and size |
| `thor_export_manufacturing` | Gerber, drill and position files with per-file sizes |
| `thor_check_dfm` | Board-outline closure, panel fit/utilization, impedance check |
| `thor_dc_analysis` | Rail voltage drop, load voltage windows, current budget |
| `thor_lint_bom` | Missing MPN, duplicates, lifecycle and constraint rules |

## Configuration

| Field | Default | Description |
| --- | --- | --- |
| `pythonPath` | Windows `python`; macOS/Linux `python3` | Python interpreter; `HERMOD_PYTHON` overrides the default |
| `scriptsDir` | Package `scripts/` | Python script directory |
| `timeoutMs` | `30000` | Hard timeout per script |
| `maxOutputBytes` | `1048576` | stdout capture limit |

KiCad lookup order: explicit tool parameter → `KICAD_CLI_PATH` → `PATH` → platform install directories (macOS app bundle, Linux `/usr/bin` / `/snap/bin`, Windows `Program Files\KiCad\<version>\bin`).

## Limits

- The starter generator covers a focused vocabulary (power input or USB Type-C, optional 3.3 V regulator, one MCU, I²C sensor/display, decoupling, pull-ups, ground). Unsupported requests are reported as gaps before generation.
- Layout is a deterministic grid scaffold with two-layer routing, not a full autorouter or high-speed layout engine.
- Connector bodies use nominal scaffold envelopes for enclosure opening calculations.
- DC analysis covers steady-state series drop and current budgets; it does not replace transient, AC or SPICE simulation.

## Development

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

See [Status and limits](https://github.com/Hermod-Engine/.github/blob/main/docs/status.md) and the [documentation portal](https://hermod-engine.github.io/.github/).
