import {
  defineTool,
  type ToolDefinition,
  type ValueSchemaSpec,
} from '@deepseek-ai/dsh-tools'
import type { ThorResult } from './evidence.js'
import type { DfmImpedanceSpec, DfmPanelSpec, ThorService } from './service.js'

export interface ThorToolDeps {
  service: ThorService
}

const THOR_RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    passed: { type: 'boolean', required: true },
    tool: { type: 'string', required: true },
    library_version: { type: 'string', required: true },
    evidence: {
      type: 'array',
      required: true,
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          kind: { type: 'string', required: true },
          detail: { type: 'string', required: true },
        },
      },
    },
    errors: {
      type: 'array',
      required: true,
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          code: { type: 'string', required: true },
          message: { type: 'string', required: true },
          refDes: { type: 'string' },
        },
      },
    },
    details: { type: 'object', required: true, additionalProperties: true },
  },
} as const satisfies ValueSchemaSpec

function renderThorResult(_args: unknown, value: ThorResult): { type: 'text'; text: string }[] {
  const codes = value.errors.map((error) => error.code).join(', ')
  if (value.passed) {
    return [
      {
        type: 'text',
        text: `PASS ${value.tool}: ${value.evidence.length} evidence item(s); library_version=${value.library_version}.`,
      },
    ]
  }
  return [
    {
      type: 'text',
      text: `FAIL ${value.tool}: ${value.errors.length} error(s)${codes ? ` [${codes}]` : ''}; library_version=${value.library_version}.`,
    },
  ]
}

export function createCheckEnvironmentTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_check_environment',
    description:
      'Probe the local electrical toolchain (Python, kicad-cli, pcbnew) and return structured evidence. Missing KiCad is reported as a structured KICAD_MISSING error, never a crash.',
    parameters: {},
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(_args, exec) {
      return await deps.service.checkEnvironment(exec.signal)
    },
  })
}

export function createExportStepTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_step',
    description:
      'Export a KiCad PCB to STEP through kicad-cli. When KiCad is missing, returns structured KICAD_MISSING evidence instead of guessing; input and export failures are structured errors too.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_pcb project.',
      },
      outputPath: {
        type: 'string',
        description: 'Optional STEP output path; defaults beside the project.',
      },
      kicadCliPath: {
        type: 'string',
        description:
          'Optional explicit kicad-cli path. Without it the script checks PATH, KICAD_CLI_PATH, and the macOS KiCad app bundle.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportStep(
        {
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportBomTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_bom',
    description:
      'Export a KiCad schematic BOM to CSV through kicad-cli and return the parsed rows. Use thor_lint_bom afterwards to validate refs, MPN, and quantities.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_sch schematic.',
      },
      outputPath: {
        type: 'string',
        description: 'Optional CSV output path; defaults beside the schematic.',
      },
      fields: {
        type: 'string',
        description: 'KiCad field list; defaults to Reference,Value,Footprint,QUANTITY.',
      },
      labels: {
        type: 'string',
        description: 'CSV labels; defaults to Refs,Value,Footprint,Qty.',
      },
      excludeDnp: {
        type: 'boolean',
        description: 'Exclude Do-Not-Populate symbols.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportBom(
        {
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.fields === undefined ? {} : { fields: args.fields }),
          ...(args.labels === undefined ? {} : { labels: args.labels }),
          ...(args.excludeDnp === undefined ? {} : { excludeDnp: args.excludeDnp }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportNetlistTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_netlist',
    description:
      'Export a KiCad schematic netlist through kicad-cli. Supports kicadsexpr, kicadxml, cadstar, orcadpcb2, spice, spicemodel, pads, and allegro.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_sch schematic.',
      },
      outputPath: {
        type: 'string',
        description: 'Optional netlist output path; defaults beside the schematic.',
      },
      format: {
        type: 'string',
        enum: [
          'kicadsexpr',
          'kicadxml',
          'cadstar',
          'orcadpcb2',
          'spice',
          'spicemodel',
          'pads',
          'allegro',
        ],
        description: 'Netlist format; defaults to kicadsexpr.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportNetlist(
        {
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.format === undefined ? {} : { format: args.format }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportPcbTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_pcb',
    description:
      'Export a KiCad PCB layer drawing to SVG through kicad-cli in single-file mode. Returns the SVG path, byte size, layer list and structured KICAD_MISSING/PCB_NOT_FOUND/PCB_EXPORT_FAILED errors.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_pcb board.',
      },
      outputPath: {
        type: 'string',
        description: 'Optional SVG output path; defaults beside the board as <board>-pcb.svg.',
      },
      layers: {
        type: 'string',
        description:
          'Optional comma-separated KiCad layers; defaults to F.Cu,B.Cu,F.Silkscreen,Edge.Cuts.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportPcb(
        {
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.layers === undefined ? {} : { layers: args.layers }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createGenerateSchematicTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_generate_schematic',
    description:
      'Generate a deterministic KiCad schematic from a Hermod design specification and validate it with real kicad-cli ERC. Supports the beta circuit vocabulary (power input, 3.3 V regulation, one MCU, I2C sensors/display, pull-ups, decoupling capacitors, ground flag); missing KiCad returns KICAD_MISSING instead of claiming a validated schematic.',
    parameters: {
      spec: {
        type: 'object',
        required: true,
        additionalProperties: true,
        description:
          'Design specification from Heimdall buildDesignSpec: requirement, blocks, power.rails, interfaces, firmware, artifacts and gaps.',
      },
      outputPath: {
        type: 'string',
        description:
          'Optional .kicad_sch output path; defaults to <outputDir>/schematic.kicad_sch or a temp directory.',
      },
      outputDir: {
        type: 'string',
        description: 'Optional output directory when outputPath is omitted.',
      },
      validate: {
        type: 'boolean',
        description: 'Run kicad-cli ERC after writing; defaults to true.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.generateSchematic(
        {
          spec: args.spec as Record<string, unknown>,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.outputDir === undefined ? {} : { outputDir: args.outputDir }),
          ...(args.validate === undefined ? {} : { validate: args.validate }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createGenerateBoardTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_generate_board',
    description:
      'Generate a deterministic two-layer KiCad PCB from a Hermod design specification with connectivity-aware functional placement, decoupling proximity and length-ordered bus lanes, then validate it with real kicad-cli DRC. The board is electrically connected but not a production layout; error-level DRC violations or unconnected items fail the result, warnings remain evidence, and missing KiCad returns KICAD_MISSING.',
    parameters: {
      spec: {
        type: 'object',
        required: true,
        additionalProperties: true,
        description:
          'Design specification from Heimdall buildDesignSpec: requirement, blocks, power.rails, interfaces, firmware, artifacts and gaps.',
      },
      outputPath: {
        type: 'string',
        description:
          'Optional .kicad_pcb output path; defaults to <outputDir>/board.kicad_pcb or a temp directory.',
      },
      outputDir: {
        type: 'string',
        description: 'Optional output directory when outputPath is omitted.',
      },
      validate: {
        type: 'boolean',
        description: 'Run kicad-cli DRC after writing; defaults to true.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.generateBoard(
        {
          spec: args.spec as Record<string, unknown>,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.outputDir === undefined ? {} : { outputDir: args.outputDir }),
          ...(args.validate === undefined ? {} : { validate: args.validate }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportSchematicTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_schematic',
    description:
      'Export a KiCad schematic to SVG and parse its kicadsexpr netlist into components and nets for schematic views and net highlighting. Returns the SVG path and parsed net/component data; KiCad SVG output has no net ids, so highlighting keys off reference designators.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_sch schematic.',
      },
      outputDir: {
        type: 'string',
        description:
          'Optional output directory for the SVG and netlist; defaults to a deterministic temp directory.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportSchematic(
        {
          projectPath: args.projectPath,
          ...(args.outputDir === undefined ? {} : { outputDir: args.outputDir }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createExportManufacturingTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_export_manufacturing',
    description:
      'Export a KiCad manufacturing package (Gerber layers, Excellon drill, and CSV position file) through kicad-cli. Returns per-group file lists, byte sizes, Edge.Cuts presence, and position row/side counts; structured KICAD_MISSING/PCB_NOT_FOUND/GERBER_EXPORT_FAILED/DRILL_EXPORT_FAILED/POSITION_EXPORT_FAILED errors.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_pcb board.',
      },
      outputDir: {
        type: 'string',
        description:
          'Optional package directory; defaults beside the board as <board>-manufacturing with gerber/ and drill/ subdirectories.',
      },
      layers: {
        type: 'string',
        description:
          'Optional comma-separated Gerber layers; defaults to F.Cu,B.Cu,F.Silkscreen,F.Mask,Edge.Cuts.',
      },
      kicadCliPath: {
        type: 'string',
        description: 'Optional explicit kicad-cli path.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.exportManufacturing(
        {
          projectPath: args.projectPath,
          ...(args.outputDir === undefined ? {} : { outputDir: args.outputDir }),
          ...(args.layers === undefined ? {} : { layers: args.layers }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec.signal,
      )
    },
  })
}

export function createCheckDfmTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_check_dfm',
    description:
      'Run a deterministic manufacturing DFM preflight on a KiCad PCB: Edge.Cuts presence/closure, board size, panelization fit (edge rail, columns/rows/utilization), and microstrip impedance against a declared stackup. Local-only; no board-house upload.',
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description: 'Absolute path to the .kicad_pcb board.',
      },
      panel: {
        type: 'object',
        additionalProperties: false,
        description:
          'Optional panel spec: widthMm/heightMm, gapMm, edgeRailMm, minEdgeRailMm, minPanels.',
        properties: {
          widthMm: { type: 'number', required: true },
          heightMm: { type: 'number', required: true },
          gapMm: { type: 'number' },
          edgeRailMm: { type: 'number' },
          minEdgeRailMm: { type: 'number' },
          minPanels: { type: 'integer' },
        },
      },
      impedance: {
        type: 'object',
        additionalProperties: false,
        description:
          'Optional impedance spec: a microstrip stackup plus rules with traceWidthMm/targetOhm/toleranceOhm.',
        properties: {
          stackup: {
            type: 'object',
            additionalProperties: false,
            required: true,
            properties: {
              dielectricHeightMm: { type: 'number', required: true },
              traceThicknessMm: { type: 'number', required: true },
              dielectricConstant: { type: 'number', required: true },
            },
          },
          rules: {
            type: 'array',
            required: true,
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                name: { type: 'string' },
                net: { type: 'string' },
                traceWidthMm: { type: 'number', required: true },
                targetOhm: { type: 'number', required: true },
                toleranceOhm: { type: 'number' },
              },
            },
          },
        },
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.checkDfm(
        {
          projectPath: args.projectPath,
          ...(args.panel === undefined
            ? {}
            : { panel: args.panel as DfmPanelSpec }),
          ...(args.impedance === undefined
            ? {}
            : { impedance: args.impedance as DfmImpedanceSpec }),
        },
        exec.signal,
      )
    },
  })
}

function kicadCheckTool(
  deps: ThorToolDeps,
  kind: 'erc' | 'drc',
): ToolDefinition {
  const tool = `thor_run_${kind}`
  const label = kind.toUpperCase()
  return defineTool({
    name: tool,
    description: `Run KiCad ${label} through kicad-cli with JSON output. Error-level violations and unconnected items fail the result; warnings and exclusions are evidence. Returns KICAD_MISSING when KiCad is unavailable.`,
    parameters: {
      projectPath: {
        type: 'string',
        required: true,
        description:
          kind === 'erc'
            ? 'Absolute path to the .kicad_sch schematic.'
            : 'Absolute path to the .kicad_pcb board.',
      },
      outputPath: {
        type: 'string',
        description: `Optional ${label} JSON report path; defaults beside the project.`,
      },
      kicadCliPath: {
        type: 'string',
        description:
          'Optional explicit kicad-cli path. Without it the script checks PATH, KICAD_CLI_PATH, and the macOS KiCad app bundle.',
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      const request = {
        projectPath: args.projectPath,
        ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
        ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
      }
      return kind === 'erc'
        ? await deps.service.runErc(request, exec.signal)
        : await deps.service.runDrc(request, exec.signal)
    },
  })
}

export function createRunErcTool(deps: ThorToolDeps): ToolDefinition {
  return kicadCheckTool(deps, 'erc')
}

export function createRunDrcTool(deps: ThorToolDeps): ToolDefinition {
  return kicadCheckTool(deps, 'drc')
}

export function createLintBomTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_lint_bom',
    description:
      'Lint a JSON BOM for missing or duplicate reference designators, missing MPN, and invalid quantity. Returns normalized rows and structured errors; runs as a Python subprocess.',
    parameters: {
      components: {
        type: 'array',
        required: true,
        description:
          'BOM rows. Each row accepts {refDes?, mpn?, quantity?, category?}; the Python lint owns presence and value checks.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            refDes: { type: 'string' },
            mpn: { type: 'string' },
            quantity: { type: 'integer' },
            category: { type: 'string' },
          },
        },
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.lintBom({ components: args.components }, exec.signal)
    },
  })
}

export function createDcAnalysisTool(deps: ThorToolDeps): ToolDefinition {
  return defineTool({
    name: 'thor_dc_analysis',
    description:
      'Run a deterministic lumped DC analysis over supply rails: series resistive drop, per-load voltage window, and current budget. Closed-form arithmetic with high confidence for static budgets; not a substitute for SPICE transient or AC analysis.',
    parameters: {
      rails: {
        type: 'array',
        required: true,
        description:
          'Supply rails: {id, label?, sourceVoltage, maxCurrent?, elements?, loads}. Voltages in V, resistances in ohm, currents in A.',
        items: {
          type: 'object',
          additionalProperties: false,
          properties: {
            id: { type: 'string', required: true },
            label: { type: 'string' },
            sourceVoltage: { type: 'number', required: true },
            maxCurrent: { type: 'number' },
            elements: {
              type: 'array',
              items: {
                type: 'object',
                additionalProperties: false,
                properties: {
                  id: { type: 'string', required: true },
                  kind: { type: 'string' },
                  resistanceOhm: { type: 'number', required: true },
                },
              },
            },
            loads: {
              type: 'array',
              required: true,
              items: {
                type: 'object',
                additionalProperties: false,
                properties: {
                  id: { type: 'string', required: true },
                  cardId: { type: 'string' },
                  currentA: { type: 'number', required: true },
                  voltageMin: { type: 'number' },
                  voltageMax: { type: 'number' },
                },
              },
            },
          },
        },
      },
    },
    output: {
      schema: THOR_RESULT_SCHEMA,
      render: renderThorResult,
    },
    async execute(args, exec) {
      return await deps.service.dcAnalysis({ rails: args.rails }, exec.signal)
    },
  })
}
