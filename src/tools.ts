import {
  defineTool,
  type ToolDefinition,
  type ToolRunContext,
  type ValueSchemaSpec,
} from '@deepseek-ai/dsh-tools'
import {
  parseThorResult,
  runnerFailureResult,
  type ThorResult,
} from './evidence.js'
import type { PythonRunner } from './python-runner.js'

export interface ThorToolDeps {
  runner: PythonRunner
  /** Kvasir consumes `hermod/executor-result`; absent in unit tests. */
  onResult?: (result: ThorResult) => void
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

async function runScript(
  deps: ThorToolDeps,
  tool: string,
  script: string,
  input: unknown,
  exec: ToolRunContext,
): Promise<ThorResult> {
  const result = await deps.runner.run(script, input, exec.signal)
  if (!result.ok) {
    // Cancellation belongs to the DSH pipeline, not to a domain result.
    if (result.code === 'ABORTED') exec.signal.throwIfAborted()
    const failure = runnerFailureResult(
      tool,
      result.code,
      result.message,
      result.stderr.length > 0 ? result.stderr : undefined,
    )
    deps.onResult?.(failure)
    return failure
  }
  const parsed = parseThorResult(result.value)
  deps.onResult?.(parsed)
  return parsed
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
      return runScript(deps, 'thor_check_environment', 'env_probe.py', {}, exec)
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
      return runScript(
        deps,
        'thor_export_step',
        'export_step.py',
        {
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec,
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
      return runScript(
        deps,
        tool,
        'kicad_check.py',
        {
          kind,
          projectPath: args.projectPath,
          ...(args.outputPath === undefined ? {} : { outputPath: args.outputPath }),
          ...(args.kicadCliPath === undefined ? {} : { kicadCliPath: args.kicadCliPath }),
        },
        exec,
      )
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
      return runScript(
        deps,
        'thor_lint_bom',
        'bom_lint.py',
        { components: args.components },
        exec,
      )
    },
  })
}
