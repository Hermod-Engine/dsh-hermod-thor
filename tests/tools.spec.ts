import { existsSync, mkdtempSync, statSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import type { Context } from '@deepseek-ai/cordis'
import type { ToolDefinition, ToolRunContext } from '@deepseek-ai/dsh-tools'
import { apply } from '../src/index.js'
import type { Config } from '../src/config.js'
import type { ThorResult } from '../src/evidence.js'

const SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))
const BOARD_FIXTURE = fileURLToPath(new URL('./fixtures/hermod-board.kicad_pcb', import.meta.url))
const KICAD_CLI = [
  '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli',
  '/opt/homebrew/bin/kicad-cli',
  '/usr/local/bin/kicad-cli',
].find((path) => existsSync(path))
const itKicad = KICAD_CLI === undefined ? it.skip : it

function makeConfig(overrides: Partial<Config> = {}): Config {
  return {
    pythonPath: 'python3',
    scriptsDir: SCRIPTS_DIR,
    timeoutMs: 10_000,
    maxOutputBytes: 1_048_576,
    ...overrides,
  }
}

interface ExecutorEvent {
  executor: string
  tool: string
  passed: boolean
  errors: { code: string }[]
}

function setup(overrides: Partial<Config> = {}): {
  tools: ToolDefinition[]
  events: ExecutorEvent[]
} {
  const tools: ToolDefinition[] = []
  const events: ExecutorEvent[] = []
  const ctx = {
    tools: {
      register(definition: ToolDefinition) {
        tools.push(definition)
        return () => {
          tools.splice(tools.indexOf(definition), 1)
        }
      },
    },
    effect(setupEffect: () => () => void) {
      return setupEffect()
    },
    logger: () => ({
      error() {},
      warn() {},
      info() {},
      debug() {},
    }),
    emit(eventName: string, event: ExecutorEvent) {
      if (eventName === 'hermod/executor-result') events.push(event)
    },
  } as unknown as Context

  apply(ctx, makeConfig(overrides))
  return { tools, events }
}

function execWith(signal: AbortSignal = new AbortController().signal): ToolRunContext {
  return { signal } as unknown as ToolRunContext
}

async function execute(
  tool: ToolDefinition | undefined,
  args: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<ThorResult> {
  expect(tool).toBeDefined()
  return (await tool!.execute(args, execWith(signal))) as ThorResult
}

describe('thor tools', () => {
  it('registers all executor tools', () => {
    const { tools } = setup()
    expect(tools.map((tool) => tool.name).sort()).toEqual([
      'thor_check_environment',
      'thor_export_step',
      'thor_lint_bom',
    ])
  })

  it('reports the real toolchain without crashing', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_check_environment')
    const result = await execute(tool, {})

    expect(result.tool).toBe('thor_check_environment')
    expect(result.library_version).toContain('python=')
    const capabilities = result.details.capabilities as {
      kicad_cli: boolean
      pcbnew: boolean
    }
    expect(typeof capabilities.kicad_cli).toBe('boolean')
    expect(result.passed).toBe(capabilities.kicad_cli || capabilities.pcbnew)
  })

  it('lints and normalizes a valid BOM', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_lint_bom')
    const result = await execute(tool, {
      components: [
        { refDes: 'r2', mpn: 'RC0402', quantity: 2, category: 'resistor' },
        { refDes: 'R1', mpn: 'CC0402', quantity: 1, category: 'capacitor' },
      ],
    })

    expect(result.passed).toBe(true)
    expect(result.errors).toEqual([])
    const normalized = result.details.normalized as { refDes: string }[]
    expect(normalized.map((row) => row.refDes)).toEqual(['R1', 'R2'])
    expect(result.details.total_quantity).toBe(3)
  })

  it('returns structured errors for missing and duplicate fields', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_lint_bom')
    const result = await execute(tool, {
      components: [
        { refDes: 'R1', mpn: 'A', quantity: 1 },
        { refDes: 'R1', mpn: 'B', quantity: 1 },
        { refDes: '', mpn: '', quantity: 0 },
      ],
    })

    expect(result.passed).toBe(false)
    const codes = result.errors.map((error) => error.code)
    expect(codes).toContain('DUPLICATE_REF')
    expect(codes).toContain('MISSING_REF')
    expect(codes).toContain('MISSING_MPN')
    expect(codes).toContain('INVALID_QUANTITY')
  })

  it('turns a missing interpreter into a structured runner failure', async () => {
    const { tools } = setup({ pythonPath: '/nonexistent/python3' })
    const tool = tools.find((entry) => entry.name === 'thor_lint_bom')
    const result = await execute(tool, { components: [] })

    expect(result.passed).toBe(false)
    expect(result.errors[0]?.code).toBe('SPAWN_ERROR')
    expect(result.library_version).toBe('unknown')
  })

  it('reports STEP export as structured toolchain evidence', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_export_step')
    const result = await execute(tool, {
      projectPath: '/tmp/hermod-missing-board.kicad_pcb',
    })

    expect(result.passed).toBe(false)
    expect(['KICAD_MISSING', 'INPUT_NOT_FOUND']).toContain(result.errors[0]?.code)
    expect(result.details.projectPath).toBe('/tmp/hermod-missing-board.kicad_pcb')
  })

  itKicad('exports a real board to STEP when kicad-cli is installed', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_export_step')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-step-')), 'board.step')
    const result = await execute(tool, {
      projectPath: BOARD_FIXTURE,
      outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.evidence.some((item) => item.kind === 'step')).toBe(true)
    expect(existsSync(outputPath)).toBe(true)
    expect(statSync(outputPath).size).toBeGreaterThan(1000)
  })

  it('emits executor results for Kvasir', async () => {
    const { tools, events } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_lint_bom')
    await execute(tool, { components: [] })

    expect(events).toHaveLength(1)
    expect(events[0]?.executor).toBe('thor')
    expect(events[0]?.tool).toBe('thor_lint_bom')
    expect(events[0]?.passed).toBe(true)
  })

  it('propagates cancellation as an aborted call', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_lint_bom')
    const controller = new AbortController()
    controller.abort()

    await expect(
      tool!.execute({ components: [] }, execWith(controller.signal)),
    ).rejects.toThrow()
  })
})
