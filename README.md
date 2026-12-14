<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> Pre-release: Hermod 0.1.0 is published on npm (`dsh-hermod@0.1.0` plus seven plugin packages); the beta can still install from local tarballs.

Hermod electrical executor. Node.js is only responsible for the DSH plugin lifecycle, parameter validation and child process I/O; all electrical computation is performed in `scripts/*.py`, receiving JSON via stdin and returning a single JSON evidence object via stdout.

## Architecture

[![Thor electrical evidence pipeline](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.en.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.en.svg)

*Every KiCad export and check contributes structured evidence to one JSON envelope; missing KiCad is a structured error.*

## Current status (Milestone 25-E: envelope-aware PCB synthesis)

| Tool | Purpose | Dependencies |
|---|---|---|
| `thor_check_environment` | Detect Python / `kicad-cli` / `pcbnew`, return toolchain capabilities and versions | None |
| `thor_lint_bom` | Validate BOM: missing/duplicate reference designators, missing MPN, invalid quantity; return normalized BOM | Python standard library only |
| `thor_export_step` | Invoke `kicad-cli pcb export step` to export STEP; returns structured `KICAD_MISSING` when KiCad is absent, and reports an absolute `resolvedOutputPath` plus `bytes` | KiCad (optional) |
| `thor_run_erc` | Run `kicad-cli sch erc --format json`, return error/warning counts and per-violation evidence | KiCad (optional) |
| `thor_run_drc` | Run `kicad-cli pcb drc --format json`, including unconnected items and schematic parity | KiCad (optional) |
| `thor_export_bom` | Invoke `kicad-cli sch export bom` to export CSV and parse it into a row-by-row BOM | KiCad (optional) |
| `thor_export_netlist` | Invoke `kicad-cli sch export netlist` to export a netlist (8 formats such as sexpr/xml/spice) | KiCad (optional) |
| `thor_export_schematic` | Invoke `kicad-cli sch export svg` to export the schematic, and parse the kicadsexpr netlist into component/net data | KiCad (optional) |
| `thor_generate_schematic` | Compile a Heimdall design specification into a deterministic embedded-symbol KiCad schematic and validate it with real ERC | KiCad (for validation) |
| `thor_generate_board` | Compile the same specification into a deterministic two-layer KiCad PCB with connectivity-aware placement, decoupling proximity and length-ordered bus lanes, validated by real DRC | KiCad (for validation) |
| `thor_export_pcb` | Invoke `kicad-cli pcb export svg --mode-single` to export PCB layer drawings; defaults to `F.Cu,B.Cu,F.Silkscreen,Edge.Cuts` | KiCad (optional) |
| `thor_export_manufacturing` | Invoke `kicad-cli pcb export gerbers/drill/pos` to export Gerber, Excellon drill and CSV pick-and-place coordinates, returning the file list and sizes | KiCad (optional) |
| `thor_dc_analysis` | Lumped DC analysis of power rails: series-resistance voltage drop, load voltage windows and current budget | Python standard library only |
| `thor_check_dfm` | Local DFM pre-check: Edge.Cuts closure and dimensions, panel layout/edge rails, microstrip impedance rules | Python standard library only |

KiCad 10.0.8 is installed on this machine (`/Applications/KiCad/KiCad.app`); `thor_check_environment` reports the real version, and `thor_export_step` has exported STEP from a minimal `.kicad_pcb` on real hardware (board body 612 mm³). When KiCad is absent it still returns a structured `KICAD_MISSING` instead of crashing.

`kicad-cli` resolution order: `kicadCliPath` parameter → `KICAD_CLI_PATH` environment variable → `PATH` → macOS App bundle (`/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`). Installing via the Homebrew cask requires sudo to create `/Library/Application Support/kicad`; without sudo you can mount the official DMG directly and copy the `KiCad` directory to `/Applications`.

## ERC / DRC checks

Both tools use KiCad's JSON report (`--format json --severity-all`):

```json
{
  "passed": false,
  "tool": "thor_run_drc",
  "library_version": "hermod-thor-kicad-check@0.1.0",
  "errors": [{ "code": "DRC_ERROR", "message": "shorting_items: ..." }],
  "details": {
    "counts": { "error": 2, "warning": 2, "exclusion": 0, "unknown": 0 },
    "unconnectedItems": 0,
    "schematicParity": 0,
    "violations": [{ "severity": "error", "type": "shorting_items", "description": "..." }],
    "kicadVersion": "10.0.8",
    "reportPath": "/tmp/board.drc.json"
  }
}
```

Pass rules: the presence of any `error`-level violation, unconnected item (`DRC_UNCONNECTED`) or schematic parity issue (`DRC_SCHEMATIC_PARITY`) fails the check; `warning` / `exclusion` are returned only as evidence. The ERC report is aggregated from all `sheets[].violations` (DRC uses top-level `violations`); each violation normalizes `refs` / `nets` (extracted from the item description, such as `J1`, `[GND]`; ERC pin-type parentheses are not misidentified as nets), and error entries carry the first `refDes`. DRC also parses the footprints/pads (including `uuid`) of the `.kicad_pcb` and maps each item to `ref` / `pin` / `net`: pad UUID exact match takes precedence; when the file has no UUID it falls back to 0.05 mm position + net; `details.pcbMapping` returns `pads` / `padsWithUuid` / `footprintsWithUuid`. ERC item UUIDs match `.kicad_sch` pin UUIDs, so the canvas can resolve to specific pins. The report path defaults to the project directory and can be set with `outputPath`.

## BOM / netlist export

`thor_export_bom` invokes `kicad-cli sch export bom`; default fields are `Reference,Value,Footprint,QUANTITY` (labels `Refs,Value,Footprint,Qty`), `excludeDnp` is supported, and the CSV is parsed into `rows` with `csv.DictReader`:

```json
{
  "passed": true,
  "tool": "thor_export_bom",
  "library_version": "hermod-thor-export-bom@0.1.0",
  "evidence": [{ "kind": "bom", "detail": "/tmp/bom.csv (81 bytes)" }],
  "errors": [],
  "details": {
    "rowCount": 1,
    "rows": [{ "Refs": "R1", "Value": "10k", "Footprint": "Resistor_SMD:R_0603_1608Metric", "Qty": "1" }],
    "columns": ["Refs", "Value", "Footprint", "Qty"],
    "resolvedOutputPath": "/tmp/bom.csv"
  }
}
```

`thor_export_netlist` supports `kicadsexpr` / `kicadxml` / `cadstar` / `orcadpcb2` / `spice` / `spicemodel` / `pads` / `allegro`, and returns `format`, `lineCount` and `bytes`. Both tools return structured `KICAD_MISSING` when KiCad is absent, `INPUT_NOT_FOUND` for missing input, and `BOM_EXPORT_FAILED` / `NETLIST_EXPORT_FAILED` on export failure, without crashing. The exported BOM can be passed directly to `thor_lint_bom` for reference designator/MPN/quantity validation.

`thor_export_schematic` first invokes `kicad-cli sch export svg --exclude-drawing-sheet --no-background-color` (the output is a directory, with file name `<stem>.svg`), then exports and parses the netlist with `kicad-cli sch export netlist --format kicadsexpr`, returning `svgPath` / `svgBytes` / `pages`, `components`, `nets` (`code` / `name` / `class` / `nodes[{ref,pin,pintype}]`) and `componentCount` / `netCount` / `truncated`. It outputs by default to a deterministic temporary directory `<tmp>/hermod-schematic/<stem>-<pathHash>`.

It also parses the geometric connectivity of the source `.kicad_sch`: it reads `lib_symbols` pin offsets, symbol instance `at`/`mirror`, wires, junctions and labels, groups segments/pins/labels by coordinate connectivity (union-find), then matches them against the netlist node sets, returning `wires[{code,name,x1,y1,x2,y2}]`, `pins[{ref,pin,x,y,netCode,netName}]`, `wireCount` and `geometryTruncated` (wires/pins are each truncated at 2000 entries). Coordinates match KiCad SVG wire paths (mm), so the canvas can extend net highlighting to wires; KiCad SVG itself does not carry net ids, so `<desc>` reference designator matching remains component-level highlighting. Root-sheet local label prefixes (`/GND` → `GND`) are normalized in reported net and pin names so schematic nets match labels and firmware pin contracts. Error codes: `KICAD_MISSING`, `INPUT_NOT_FOUND`, `INVALID_INPUT`, `SCHEMATIC_EXPORT_FAILED`, `NETLIST_EXPORT_FAILED`, `NETLIST_PARSE_FAILED`, `SCHEMATIC_PARSE_FAILED`.

## Schematic synthesis (M25-B)

`thor_generate_schematic` takes Heimdall's design specification and writes a complete `.kicad_sch` without an external template. It maps the supported beta vocabulary — power input, optional 3.3 V LDO, one MCU, I2C sensors/display, two pull-ups, decoupling capacitors and a ground power flag — into embedded symbols, wires and named net labels. UUIDs derive from a fixed namespace and the requirement name, so the same specification produces byte-identical output.

The generated file embeds its symbols and opens without a project library. With the default `validate:true`, Thor immediately runs `kicad-cli sch erc --format json --severity-all`; any error-level violation returns `passed:false` with `ERC_ERROR` entries, while warnings remain evidence. `KICAD_MISSING` is returned when validation is requested without KiCad. `details` contains `schematicPath`, `bytes`, `components`, `connections`, `erc{passed,errors,warnings,reportPath}` and `notes`. This is a deterministic scaffold, not a datasheet-accurate circuit: concrete MPNs, pin maps and PCB layout still come from component selection and later artifacts. Installed-state verification: the DSH profile generated a 20,490 B schematic for an environmental requirement; real `kicad-cli sch erc` returned 0 errors / 8 library warnings, and `kicad-cli sch export netlist` + `canvas.schematic` exposed 7 components / 5 nets / 23 wires.

## PCB synthesis (M25-C)

`thor_generate_board` compiles the same specification into a deterministic two-layer `.kicad_pcb`. Components are placed in one row; every pin is a through-hole pad with a short F.Cu riser to a per-net B.Cu bus, vias join each riser to its bus, and an Edge.Cuts rectangle encloses the board. UUIDs derive from the same fixed namespace, so identical specifications produce byte-identical boards. With `validate:true`, Thor runs `kicad-cli pcb drc --format json --severity-all`; error-level violations or unconnected items fail with `DRC_ERROR` / `DRC_UNCONNECTED`, warnings remain evidence, and missing KiCad returns `KICAD_MISSING`. `details` contains `boardPath`, `bytes`, `widthMm` / `heightMm`, `componentCount`, `netCount`, `trackCount`, `viaCount`, `components`, `nets` and `drc{passed,errors,warnings,unconnected,reportPath}`. The placement and routing are a deterministic scaffold, not a production layout: area, impedance and thermal optimization remain later work. Installed-state verification: 7 components / 5 nets / 27 tracks / 22 vias on a 230.54 × 72.16 mm board; real `kicad-cli pcb drc` returned 0 errors / 0 unconnected / 7 footprint-library warnings. The generated board also passed the existing downstream tools: `thor_export_step` produced a 42,672 B STEP and `thor_export_pcb` produced a 73,067 B PCB SVG.

## Envelope-aware layout (M25-E)

`thor_generate_board` now reads `spec.mechanical.envelope`. Without an envelope it keeps the single-row layout. With an envelope it places components in a deterministic grid, chooses the fitting column count with the smallest board area, keeps a 4 mm clearance to the enclosure and an 8 mm board margin, centers the finished board on the origin, and routes every net on its own B.Cu bus. `details` adds `placement` (`row` / `grid`), `columns`, `rows`, `fitsEnvelope` and the parsed `envelope`; when no grid fits, it returns `BOARD_ENVELOPE_TOO_SMALL` with `requiredWidthMm` / `requiredDepthMm` and writes no board. Installed-state verification: a 120 × 80 × 30 mm envelope produced a 4 × 2 grid on a 70.32 × 58.16 mm board, real DRC reported 0 errors / 0 unconnected, the STEP bounding box was 70.32 × 58.16 × 1.52 mm, and Magni containment passed against the requirement envelope. The board metadata also reports connector placement: `details.connectors` lists each scaffold connector (`id`, `reference`, `kind`, `edge`, `positionMm`, `widthMm`, `depthMm`, `heightMm`, `centerMm`), `details.bounds` gives the final outline in board/STEP coordinates, and a `connectors` evidence line names the edge; Magni enclosure generation consumes these descriptors for side-wall openings.

## Connectivity-aware placement and routing (M32)

The circuit model now includes decoupling capacitors: `C1` (100 nF on the logic rail) and, when a regulator is present, `C2` (1 uF on the input rail), both with an embedded `hermod:C` symbol and a connection to `GND`. Envelope grid placement is no longer index order: `place_parts` builds pairwise connection weights from the netlist with high-fanout nets down-weighted (`1 / (fanout - 1)`), anchors the connector in the first cell, and greedily assigns each next part to the free cell minimizing weighted Manhattan distance; `C1` is pinned next to the MCU and `C2` next to the regulator/input. Bus lanes are ordered by descending pad count (ties keep net-list order) so high-fanout nets get shorter F.Cu risers. `details` adds `partPlacements`, `laneOrder` and `routingMetrics{hpwlMm,riserLengthMm,busLengthMm,totalTrackLengthMm}` plus a `layout` evidence line. Installed-state verification: a 120 × 80 × 30 mm requirement generated a 4 × 2 grid on a 67.84 × 58.16 mm board with 8 components / 5 nets / 27 tracks / 22 vias, `J1` on the front edge at -24.65, `C1` adjacent to `U2` and `C2` adjacent to `U1`, HPWL 220.16 mm and 597.06 mm total routed track length (the single-row layout reports 1333.28 mm), real DRC 0 errors / 0 unconnected / 8 footprint warnings; STEP (42,367 B), the 60,755 B enclosure with the J1 opening and the mechanical gate (`Proposed`, revision 8) all still pass.

## PCB layer drawings

`thor_export_pcb` uses the verified `kicad-cli pcb export svg --mode-single --layers <layers> --output <out.svg> <board.kicad_pcb>` to generate a single-page PCB drawing; `layers` can override the default four layers. It returns `details.svgPath` / `bytes` / `layers` / `layerCount` / `resolvedOutputPath`; error codes `KICAD_MISSING`, `PCB_NOT_FOUND`, `PCB_EXPORT_FAILED`, `INVALID_INPUT`, with an SVG limit of 16 MB.

## Manufacturing package (M19-C)

`thor_export_manufacturing` runs `kicad-cli pcb export gerbers` (default `F.Cu,B.Cu,F.Silkscreen,F.Mask,Edge.Cuts`), `pcb export drill` (Excellon) and `pcb export pos --format csv --units mm` in sequence, writing to the default output directory `<board>-manufacturing/{gerber,drill}` and `position.csv`. It returns:

```json
{
  "passed": true,
  "tool": "thor_export_manufacturing",
  "library_version": "hermod-thor-export-manufacturing@0.1.0",
  "details": {
    "gerber": { "directory": "…/gerber", "files": [{ "name": "…", "path": "…", "bytes": 582 }], "fileCount": 4, "bytes": 2991, "edgeCuts": true },
    "drill": { "directory": "…/drill", "files": [{ "name": "board.drl", "path": "…", "bytes": 262 }], "fileCount": 1, "bytes": 262 },
    "position": { "path": "…/position.csv", "bytes": 100, "rowCount": 1, "sideCounts": { "top": 1, "bottom": 0 } },
    "totalBytes": 3353
  }
}
```

Error codes `KICAD_MISSING`, `PCB_NOT_FOUND`, `GERBER_EXPORT_FAILED`, `DRILL_EXPORT_FAILED`, `POSITION_EXPORT_FAILED`, `INVALID_INPUT`; when Edge.Cuts is missing, there is no drill file, there are no coordinate rows, or the package exceeds 64 MB, it returns `MANUFACTURING_EMPTY`. All paths come from real child process output; no files are fabricated; the script only reads/writes the specified output directory and performs no board-house upload.

## DFM pre-check (M19-D)

`thor_check_dfm` parses the Edge.Cuts of the `.kicad_pcb` (`gr_line`/`gr_arc`/`gr_rect`/`gr_circle`/`gr_poly`), merges endpoints with a 0.02 mm tolerance to determine closure, and computes the bounding-box dimensions. Optional inputs:

- `panel{widthMm,heightMm,gapMm,edgeRailMm,minEdgeRailMm,minPanels}`: computes columns/rows/pieces and utilization from the process rails and spacing; an edge rail below the minimum reports `EDGE_RAIL_TOO_SMALL`, a panel that does not fit reports `PANEL_FIT_FAILED`, too few pieces reports `PANEL_TOO_FEW`, and utilization below 50% is only a warning.
- `impedance{stackup{dielectricHeightMm,traceThicknessMm,dielectricConstant},rules[{name?,net?,traceWidthMm,targetOhm,toleranceOhm?}]}`: computes with the IPC-2141 microstrip formula `87/√(εr+1.41)·ln(5.98h/(0.8w+t))`; a missing stackup reports `STACKUP_MISSING`, and out-of-tolerance reports `IMPEDANCE_OUT_OF_TOLERANCE`.

All checks only read local files and compute deterministically; they do not access the network or upload to a board house. When panel/impedance specifications are not provided, the corresponding check is marked `checked:false` rather than guessed.

## Power DC analysis (M21-D)

`thor_dc_analysis` performs a lumped DC analysis for each power rail: the source voltage, after dropping across series elements (load switch RdsOn, connector contact resistance, harness/ferrite DCR), supplies the parallel loads.

- Input `rails[{id,label?,sourceVoltage,maxCurrent?,elements[{id,kind?,resistanceOhm}],loads[{id,cardId?,currentA,voltageMin?,voltageMax?}]}]`, with units V/A/Ω.
- Computes total current, series resistance, voltage drop and load voltage; checks `voltageMin`/`voltageMax` per load and reports the margin.
- Error codes: `RAIL_OVERCURRENT`, `LOAD_UNDERVOLTAGE`, `LOAD_OVERVOLTAGE`, `RAIL_COLLAPSE`, `INVALID_POWER_DC`.
- Confidence `high` (static resistive budget); it does not cover load transients, AC loops or SPICE-level simulation, and the output explicitly states these boundaries.
- Heimdall calls it during the `cross_domain` stage according to the contract's `powerDc`; when that field is provided, failure blocks the stage and generates a `Critical` hotspot, while absence skips the check.

## Service contract

The plugin exposes executor capabilities via `ctx.provide('hermodElectrical', new ThorService(runner, onResult))` for Heimdall's `stageEvidence` to call:

```ts
interface ThorService {
  checkEnvironment(signal): Promise<ThorResult>
  lintBom({ components }, signal): Promise<ThorResult>
  exportStep({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runErc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runDrc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  exportBom({ projectPath, outputPath?, fields?, labels?, excludeDnp?, kicadCliPath? }, signal): Promise<ThorResult>
  exportNetlist({ projectPath, outputPath?, format?, kicadCliPath? }, signal): Promise<ThorResult>
  exportSchematic({ projectPath, outputDir?, kicadCliPath? }, signal): Promise<ThorResult>
  exportPcb({ projectPath, outputPath?, layers?, kicadCliPath? }, signal): Promise<ThorResult>
}
```

Model tools and the service share the same implementation, so gate-triggered checks likewise publish `hermod/executor-result`, and Kvasir traces are never missing.

## Unified evidence contract

Each script must output one JSON object:

```json
{
  "schema_version": "thor.evidence.v1",
  "passed": false,
  "tool": "thor_lint_bom",
  "library_version": "hermod-thor-bom-lint@0.1.0",
  "evidence": [{ "kind": "ruleset", "detail": "..." }],
  "errors": [{ "code": "MISSING_MPN", "message": "R1 is missing mpn.", "refDes": "R1" }],
  "details": { "normalized": [], "total_quantity": 0 }
}
```

On the Node side, `parseThorResult` validates the types of `passed` / `tool` / `library_version` / `evidence` / `errors` / `details`; when a script's output violates the contract the tool fails directly and never hands dirty data to Heimdall.

## Event reflux

After every tool execution it publishes `hermod/executor-result`:

```ts
{
  at, executor: 'thor', tool, passed,
  library_version, errors, evidence, details
}
```

Kvasir listens for this event and compresses failures into tier-B "symptom → root cause → countermeasure" traces.

## Child process management

Hard constraints of `PythonRunner`:

- **Lifecycle**: `ctx.effect(() => () => runner.dispose())` in `apply`; when the plugin is unloaded, all surviving child processes are killed.
- **Cancellation**: listens on `exec.signal`; on cancellation it sends `SIGKILL` to the child process, and the tool ends with `AbortError`.
- **Timeout**: `timeoutMs` triggers a forced kill and returns structured `TIMEOUT` evidence.
- **Output limit**: `maxOutputBytes` prevents a script from exhausting memory; exceeding it returns `OUTPUT_TOO_LARGE`.
- **Isolation**: starts with `python` (Windows) or `python3` (macOS/Linux) plus `-I`, ignoring user site and environment paths; the script name allowlist is `^[a-z0-9_]+\.py$`, and the resolved path is verified not to escape `scriptsDir`.
- **I/O**: input goes through stdin, stdout allows only one JSON object; diagnostics go to stderr.

Transport-layer failures (spawn failure, timeout, non-JSON, empty output) are also converted into unified evidence (`library_version: "unknown"`, with `errors[0].code` being `SPAWN_ERROR` / `TIMEOUT` / `NON_JSON_OUTPUT` etc.); bare exceptions are never thrown to the LLM.

## Configuration

| Field | Default | Description |
|---|---|---|
| `pythonPath` | Windows `python`; macOS/Linux `python3` | Python interpreter; `HERMOD_PYTHON` can override the default |
| `scriptsDir` | Package `scripts/` | Python script directory |
| `timeoutMs` | `30000` | Hard timeout per script |
| `maxOutputBytes` | `1048576` | stdout capture limit |

## Cross-platform toolchain

The lookup order for `kicad-cli` is fixed as: explicit parameter → `KICAD_CLI_PATH` → `PATH` → platform installation directory. Platform directories are maintained centrally by `scripts/toolchain.py` (shared by all scripts, no longer hard-coded in each):

- **macOS**: `/Applications/KiCad/KiCad.app/Contents/{MacOS,Helpers}/kicad-cli`, `/opt/homebrew/bin`, `/usr/local/bin`.
- **Linux**: `/usr/bin`, `/usr/local/bin`, `/snap/bin`, `/opt/homebrew/bin`.
- **Windows**: `%ProgramFiles%\KiCad\{10.0,9.0,8.0,7.0}\bin\kicad-cli.exe`, `%ProgramFiles%\KiCad\bin`, equivalent paths under `%ProgramFiles(x86)%` and `%LOCALAPPDATA%\Programs`.

Scripts are still started with `-I`, so `toolchain.py` is imported explicitly via `sys.path.insert(0, <scripts dir>)`; when KiCad is missing it returns structured `KICAD_MISSING` without guessing commands.

## Development

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

Tests actually start Python child processes, covering: normal JSON round-trip, missing script, path escape, missing interpreter, non-JSON output, timeout, cancellation, BOM success/failure, missing STEP toolchain, and the `hermod/executor-result` event; when Python is available, `toolchain.spec.ts` also asserts the platform candidate list (including deduplication). When `kicad-cli` is detected, fixtures additionally run real STEP export, ERC (0 violations), DRC (0 errors / warning evidence), a DRC error fixture (short circuit → `DRC_ERROR`, positional fallback mapping `ref`/`pin`/`net`), a DRC fixture with pad UUIDs (UUID mapping, `padsWithUuid=2`), plus BOM (1 row, `R1`/`Qty=1`), `kicadsexpr` netlist, manufacturing package (4 Gerbers / 1 drill / 1 coordinate row) export and DFM pre-check (20×20 mm closed board outline, 4×4=16 panel pieces, 53.52 Ω microstrip rule); it skips automatically when KiCad is absent. DC analysis (`thor_dc_analysis`) covers pass, overcurrent and invalid input, and does not need KiCad. Generated-schematic tests cover deterministic output, the no-I2C variant, invalid specifications and a real KiCad ERC run with zero errors. Generated-board tests cover byte-identical output, component/net/track/via counts, envelope grid placement, too-small envelope rejection and real KiCad DRC runs with zero errors and zero unconnected items. Linux (Ubuntu 24.04 + KiCad 10.0.8) has fully regressed 42/42.

## Local mounting into DSH

```yaml
- insert:
    - id: hermod-thor
      name: '/absolute/path/to/dsh-hermod-thor/lib/index.js'
      config:
        pythonPath: python3
```

```sh
npx @deepseek-ai/dsh@0.2.2-rc.5 --patch /tmp/hermod.cordis.yml --profile web --no-open
```

## Next steps

- Add 3D model directory probing to STEP export, covering full-board assemblies with component models;
- Add real DSH end-to-end regression for BOM and netlist export (currently manually verified once in real DSH);
- STEP can already be handed to Magni's `magni_geometry_check` for BRep geometry/interference checks.
