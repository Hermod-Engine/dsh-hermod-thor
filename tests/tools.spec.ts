import { existsSync, mkdtempSync, readFileSync, statSync } from 'node:fs'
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
const SCHEMATIC_FIXTURE = fileURLToPath(
  new URL('./fixtures/hermod-schematic.kicad_sch', import.meta.url),
)
const DRC_ERROR_FIXTURE = fileURLToPath(
  new URL('./fixtures/hermod-board-drc-error.kicad_pcb', import.meta.url),
)
const DRC_UUID_FIXTURE = fileURLToPath(
  new URL('./fixtures/hermod-board-uuid.kicad_pcb', import.meta.url),
)
const BOM_FIXTURE = fileURLToPath(new URL('./fixtures/hermod-bom.kicad_sch', import.meta.url))
const CONNECTED_FIXTURE = fileURLToPath(
  new URL('./fixtures/hermod-connected.kicad_sch', import.meta.url),
)
const WINDOWS_KICAD = process.env.ProgramFiles
  ? join(process.env.ProgramFiles, 'KiCad', '10.0', 'bin', 'kicad-cli.exe')
  : undefined
const KICAD_CLI = [
  process.env.KICAD_CLI_PATH,
  WINDOWS_KICAD,
  '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli',
  '/opt/homebrew/bin/kicad-cli',
  '/usr/local/bin/kicad-cli',
  '/usr/bin/kicad-cli',
].find((path): path is string => typeof path === 'string' && existsSync(path))
const itKicad = KICAD_CLI === undefined ? it.skip : it

const DESIGN_SPEC = {
  requirement: { name: 'Environmental sensor' },
  blocks: [
    { id: 'power-input', title: 'Power input', selectionType: 'power.input' },
    { id: 'power-regulation', title: '3.3 V regulation', selectionType: 'power.regulation' },
    { id: 'mcu', title: 'Main controller', selectionType: 'compute.mcu' },
    {
      id: 'sensor-temperature',
      title: 'Temperature sensing',
      selectionType: 'sense.temperature.i2c',
    },
  ],
  power: {
    inputVoltageV: 5,
    source: 'usb',
    rails: [
      { id: 'vin', label: '5 V USB input', voltageV: 5 },
      { id: 'v3v3', label: '3.3 V regulated rail', voltageV: 3.3 },
    ],
  },
  interfaces: [{ id: 'i2c', kind: 'i2c' }],
}

const USB_SENSOR_SPEC = {
  ...DESIGN_SPEC,
  requirement: { name: 'USB temperature sensor' },
  blocks: [
    ...DESIGN_SPEC.blocks,
    { id: 'usb', title: 'USB interface', selectionType: 'interface.usb' },
  ],
  interfaces: [
    { id: 'usb', kind: 'usb' },
    { id: 'i2c', kind: 'i2c' },
  ],
}

const USB_ENVELOPE_SPEC = {
  ...USB_SENSOR_SPEC,
  mechanical: { envelope: { min: [-50, -40, -12.5], max: [50, 40, 12.5] } },
}

const ENVELOPE_SPEC = {
  ...DESIGN_SPEC,
  mechanical: {
    envelope: { min: [-60, -40, -15], max: [60, 40, 15] },
  },
}

const DEFAULT_PYTHON =
  process.env.THOR_TEST_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3')

function makeConfig(overrides: Partial<Config> = {}): Config {
  return {
    pythonPath: DEFAULT_PYTHON,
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
    provide() {
      return () => {}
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
      'thor_check_dfm',
      'thor_check_environment',
      'thor_dc_analysis',
      'thor_export_bom',
      'thor_export_manufacturing',
      'thor_export_netlist',
      'thor_export_pcb',
      'thor_export_schematic',
      'thor_export_step',
      'thor_generate_board',
      'thor_generate_schematic',
      'thor_lint_bom',
      'thor_run_drc',
      'thor_run_erc',
    ])
  })

  it('runs lumped DC analysis and reports load margins', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_dc_analysis')
    const pass = await execute(tool, {
      rails: [
        {
          id: '5v',
          sourceVoltage: 5.0,
          maxCurrent: 2.0,
          elements: [{ id: 'switch', resistanceOhm: 0.05 }],
          loads: [{ id: 'mcu', currentA: 0.3, voltageMin: 4.5, voltageMax: 5.5 }],
        },
      ],
    })
    expect(pass.passed).toBe(true)
    expect(pass.details.rails).toEqual([
      expect.objectContaining({
        id: '5v',
        loadVoltage: 4.985,
        voltageDrop: 0.015,
        totalCurrentA: 0.3,
        loads: [expect.objectContaining({ id: 'mcu', status: 'ok' })],
      }),
    ])

    const fail = await execute(tool, {
      rails: [
        {
          id: '5v',
          sourceVoltage: 5.0,
          maxCurrent: 0.2,
          elements: [{ id: 'switch', resistanceOhm: 0.05 }],
          loads: [{ id: 'mcu', currentA: 0.3, voltageMin: 4.5 }],
        },
      ],
    })
    expect(fail.passed).toBe(false)
    expect(fail.errors.map((error) => error.code)).toContain('RAIL_OVERCURRENT')

    const invalid = await execute(tool, { rails: [] })
    expect(invalid.passed).toBe(false)
    expect(invalid.errors.map((error) => error.code)).toEqual(['INVALID_POWER_DC'])
  })

  it('generates a deterministic schematic without requiring KiCad', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_schematic')
    const dir = mkdtempSync(join(tmpdir(), 'thor-generate-'))
    const first = join(dir, 'first.kicad_sch')
    const second = join(dir, 'second.kicad_sch')
    const result = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath: first,
      validate: false,
    })

    expect(result.passed).toBe(true)
    expect(result.details.schematicPath).toBe(first)
    expect(result.details.componentCount).toBe(9)
    expect(result.details.components).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ref: 'J1' }),
        expect.objectContaining({ ref: 'U1' }),
        expect.objectContaining({ ref: 'U2' }),
        expect.objectContaining({ ref: 'U3' }),
        expect.objectContaining({ ref: 'R1' }),
        expect.objectContaining({ ref: 'R2' }),
        expect.objectContaining({ ref: 'C1', value: '100nF', libId: 'hermod:C' }),
        expect.objectContaining({ ref: 'C2', value: '1uF', libId: 'hermod:C' }),
      ]),
    )
    expect(result.details.notes).toEqual(
      expect.arrayContaining([
        expect.stringContaining('Decoupling capacitor C1'),
        expect.stringContaining('Decoupling capacitor C2'),
      ]),
    )
    const text = readFileSync(first, 'utf8')
    expect(text).toContain('(kicad_sch')
    expect(text).toContain('hermod:MCU')
    expect(text).toContain('hermod:C')
    expect(text).toContain('"SDA"')

    const again = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath: second,
      validate: false,
    })
    expect(again.passed).toBe(true)
    expect(readFileSync(second, 'utf8')).toBe(text)
  })

  it('generates a USB sensor schematic with data pins and a USB connector', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_schematic')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-generate-usb-')), 'usb.kicad_sch')
    const result = await execute(tool, {
      spec: USB_SENSOR_SPEC,
      outputPath,
      validate: false,
    })
    expect(result.passed).toBe(true)
    expect(result.details.components).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ref: 'J1', libId: 'hermod:USBConnector', value: 'USB' }),
        expect.objectContaining({ ref: 'U2' }),
      ]),
    )
    expect(result.details.connections).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ref: 'J1', pin: '3', net: 'USB_DM' }),
        expect.objectContaining({ ref: 'J1', pin: '4', net: 'USB_DP' }),
        expect.objectContaining({ ref: 'U2', pin: '5', net: 'USB_DM' }),
        expect.objectContaining({ ref: 'U2', pin: '6', net: 'USB_DP' }),
      ]),
    )
    expect(result.details.notes).toEqual(
      expect.arrayContaining([expect.stringContaining('USB connector J1')]),
    )
    const text = readFileSync(outputPath, 'utf8')
    expect(text).toContain('hermod:USBConnector')
    expect(text).toContain('"USB_DM"')
    expect(text).toContain('"USB_DP"')
  })

  it('rejects a design spec without a power input', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_schematic')
    const result = await execute(tool, {
      spec: { requirement: { name: 'No power' }, blocks: [] },
      outputPath: join(mkdtempSync(join(tmpdir(), 'thor-generate-')), 'bad.kicad_sch'),
      validate: false,
    })
    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('INVALID_DESIGN_SPEC')
  })

  itKicad('validates a generated schematic with real KiCad ERC', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_schematic')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-generate-')), 'schematic.kicad_sch')
    const result = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.errors).toEqual([])
    expect(result.details.erc).toEqual(
      expect.objectContaining({ passed: true, errors: [] }),
    )
    expect(existsSync(outputPath)).toBe(true)

    const exportTool = tools.find((entry) => entry.name === 'thor_export_schematic')
    const exported = await execute(exportTool, {
      projectPath: outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(exported.passed).toBe(true)
    expect(exported.details.components).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ref: 'J1' }),
        expect.objectContaining({ ref: 'U2' }),
        expect.objectContaining({ ref: 'R1' }),
      ]),
    )
    const exportedDetails = exported.details as {
      nets: { name: string }[]
      pins: { ref: string; pin: string; netName: string }[]
    }
    expect(exportedDetails.nets.map((net) => net.name).sort()).toEqual([
      '+3V3',
      'GND',
      'SCL',
      'SDA',
      'VIN',
    ])
    expect(
      exportedDetails.pins.find((pin) => pin.ref === 'U2' && pin.pin === '3')?.netName,
    ).toBe('SDA')
  })

  itKicad('validates a USB sensor schematic and board with real KiCad', async () => {
    const { tools } = setup()
    const schTool = tools.find((entry) => entry.name === 'thor_generate_schematic')
    const dir = mkdtempSync(join(tmpdir(), 'thor-usb-kicad-'))
    const schPath = join(dir, 'usb.kicad_sch')
    const sch = await execute(schTool, {
      spec: USB_SENSOR_SPEC,
      outputPath: schPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(sch.passed).toBe(true)
    expect(sch.details.erc).toEqual(expect.objectContaining({ passed: true, errors: [] }))
    const exportTool = tools.find((entry) => entry.name === 'thor_export_schematic')
    const exported = await execute(exportTool, {
      projectPath: schPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(exported.passed).toBe(true)
    const exportedDetails = exported.details as {
      nets: { name: string }[]
      pins: { ref: string; pin: string; netName: string }[]
    }
    expect(exportedDetails.nets.map((net) => net.name).sort()).toEqual([
      '+3V3',
      'GND',
      'SCL',
      'SDA',
      'USB_DM',
      'USB_DP',
      'VIN',
    ])
    expect(
      exportedDetails.pins.find((pin) => pin.ref === 'U2' && pin.pin === '5')?.netName,
    ).toBe('USB_DM')

    const boardTool = tools.find((entry) => entry.name === 'thor_generate_board')
    const boardPath = join(dir, 'usb.kicad_pcb')
    const board = await execute(boardTool, {
      spec: USB_ENVELOPE_SPEC,
      outputPath: boardPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(board.passed).toBe(true)
    expect(board.details).toMatchObject({ placement: 'grid', fitsEnvelope: true })
    const drc = board.details.drc as {
      passed: boolean
      errors: unknown[]
      unconnected: unknown[]
    }
    expect(drc).toEqual(expect.objectContaining({ passed: true, errors: [], unconnected: [] }))
  })

  it('generates a deterministic connected board without requiring KiCad', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const dir = mkdtempSync(join(tmpdir(), 'thor-board-'))
    const first = join(dir, 'first.kicad_pcb')
    const second = join(dir, 'second.kicad_pcb')
    const result = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath: first,
      validate: false,
    })

    expect(result.passed).toBe(true)
    expect(result.details.boardPath).toBe(first)
    expect(result.details.componentCount).toBe(8)
    expect(result.details.netCount).toBe(5)
    expect(result.details.components).toEqual([
      'J1',
      'U1',
      'U2',
      'U3',
      'R1',
      'R2',
      'C1',
      'C2',
    ])
    expect(result.details.nets).toEqual(['+3V3', 'GND', 'SCL', 'SDA', 'VIN'])
    expect(result.details.trackCount).toBe(27)
    expect(result.details.viaCount).toBe(22)
    expect(result.details.layers).toEqual(['F.Cu', 'B.Cu'])
    expect(result.details).toMatchObject({
      placement: 'row',
      columns: 8,
      rows: 1,
      laneOrder: ['+3V3', 'GND', 'VIN', 'SCL', 'SDA'],
      routingMetrics: {
        hpwlMm: 760.38,
        riserLengthMm: 572.9,
        busLengthMm: 760.38,
        totalTrackLengthMm: 1333.28,
      },
    })
    expect(result.details.connectorCount).toBe(1)
    expect(result.details.connectors).toEqual([
      {
        id: 'J1',
        reference: 'J1',
        kind: 'power-input',
        edge: expect.stringMatching(/^(left|right|front|back)$/),
        positionMm: expect.any(Number),
        widthMm: 10,
        depthMm: 10,
        heightMm: 6,
        centerMm: [expect.any(Number), expect.any(Number)],
      },
    ])
    const text = readFileSync(first, 'utf8')
    expect(text).toContain('(kicad_pcb')
    expect(text).toContain('hermod:THT_U2')
    expect(text).toContain('"SDA"')
    expect(text).toContain('"Edge.Cuts"')

    const again = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath: second,
      validate: false,
    })
    expect(again.passed).toBe(true)
    expect(readFileSync(second, 'utf8')).toBe(text)
  })

  it('fits the board inside the mechanical envelope with a grid layout', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const dir = mkdtempSync(join(tmpdir(), 'thor-board-'))
    const first = join(dir, 'first.kicad_pcb')
    const second = join(dir, 'second.kicad_pcb')
    const result = await execute(tool, {
      spec: ENVELOPE_SPEC,
      outputPath: first,
      validate: false,
    })

    expect(result.passed).toBe(true)
    expect(result.details).toMatchObject({
      placement: 'grid',
      columns: 4,
      rows: 2,
      fitsEnvelope: true,
      envelope: { widthMm: 120, depthMm: 80, heightMm: 30 },
      componentCount: 8,
      netCount: 5,
      widthMm: 67.84,
      heightMm: 58.16,
      laneOrder: ['+3V3', 'GND', 'VIN', 'SCL', 'SDA'],
      routingMetrics: {
        hpwlMm: 220.16,
        riserLengthMm: 424.9,
        busLengthMm: 172.16,
        totalTrackLengthMm: 597.06,
      },
    })
    expect(result.details.widthMm as number).toBeLessThanOrEqual(120 - 8)
    expect(result.details.heightMm as number).toBeLessThanOrEqual(80 - 8)
    expect(result.details.bounds).toEqual({
      min: [-33.92, -29.08],
      max: [33.92, 29.08],
    })
    expect(result.details.connectorCount).toBe(1)
    expect(result.details.connectors).toEqual([
      {
        id: 'J1',
        reference: 'J1',
        kind: 'power-input',
        edge: 'front',
        positionMm: -24.65,
        widthMm: 10,
        depthMm: 10,
        heightMm: 6,
        centerMm: [-24.65, -21.08],
      },
    ])
    const placements = result.details.partPlacements as {
      reference: string
      xMm: number
      yMm: number
    }[]
    const at = (reference: string) =>
      placements.find((entry) => entry.reference === reference)
    expect(placements.map((entry) => entry.reference)).toEqual([
      'J1',
      'U1',
      'U2',
      'U3',
      'R1',
      'R2',
      'C1',
      'C2',
    ])
    // Connector anchors the front-left cell; regulator and input capacitor sit
    // beside it; the logic capacitor sits in the cell next to the MCU.
    expect(at('J1')).toEqual({ reference: 'J1', xMm: -24.65, yMm: -21.08 })
    expect(at('U1')).toEqual({ reference: 'U1', xMm: -8.65, yMm: -21.08 })
    expect(at('U2')).toEqual({ reference: 'U2', xMm: -7.35, yMm: -5.08 })
    expect(at('C1')).toEqual({ reference: 'C1', xMm: -23.35, yMm: -5.08 })
    expect(at('C2')).toEqual({ reference: 'C2', xMm: 7.35, yMm: -21.08 })
    expect(Math.abs(at('C1')!.xMm - at('U2')!.xMm)).toBe(16)
    expect(Math.abs(at('C2')!.xMm - at('U1')!.xMm)).toBe(16)
    expect(result.evidence).toEqual(
      expect.arrayContaining([
        { kind: 'connectors', detail: 'J1 (power-input, front)' },
      ]),
    )
    const text = readFileSync(first, 'utf8')
    expect(text).toContain('(kicad_pcb')

    const again = await execute(tool, {
      spec: ENVELOPE_SPEC,
      outputPath: second,
      validate: false,
    })
    expect(again.passed).toBe(true)
    expect(readFileSync(second, 'utf8')).toBe(text)
  })

  it('generates a USB sensor board with a USB connector descriptor', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-board-usb-')), 'usb.kicad_pcb')
    const result = await execute(tool, {
      spec: USB_SENSOR_SPEC,
      outputPath,
      validate: false,
    })
    expect(result.passed).toBe(true)
    expect(result.details.componentCount).toBe(8)
    expect(result.details.nets).toEqual([
      '+3V3',
      'GND',
      'SCL',
      'SDA',
      'USB_DM',
      'USB_DP',
      'VIN',
    ])
    expect(result.details.connectors).toEqual([
      expect.objectContaining({
        id: 'J1',
        kind: 'usb',
        widthMm: 9,
        depthMm: 7.5,
        heightMm: 3.4,
      }),
    ])
    const text = readFileSync(outputPath, 'utf8')
    expect(text).toContain('"USB_DM"')
    expect(text).toContain('"USB_DP"')
  })

  it('rejects a board that cannot fit the mechanical envelope', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-board-')), 'small.kicad_pcb')
    const result = await execute(tool, {
      spec: {
        ...DESIGN_SPEC,
        mechanical: { envelope: { min: [-15, -10, -5], max: [15, 10, 5] } },
      },
      outputPath,
      validate: false,
    })

    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('BOARD_ENVELOPE_TOO_SMALL')
    expect(result.details.requiredWidthMm).toEqual(expect.any(Number))
    expect(result.details.requiredDepthMm).toEqual(expect.any(Number))
    expect(existsSync(outputPath)).toBe(false)
  })

  it('rejects a board design spec without a power input', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const result = await execute(tool, {
      spec: { requirement: { name: 'No power' }, blocks: [] },
      outputPath: join(mkdtempSync(join(tmpdir(), 'thor-board-')), 'bad.kicad_pcb'),
      validate: false,
    })
    expect(result.passed).toBe(false)
    expect(result.errors.map((error) => error.code)).toContain('INVALID_DESIGN_SPEC')
  })

  itKicad('validates a generated board with real KiCad DRC', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-board-')), 'board.kicad_pcb')
    const result = await execute(tool, {
      spec: DESIGN_SPEC,
      outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.errors).toEqual([])
    const drc = result.details.drc as {
      passed: boolean
      errors: unknown[]
      unconnected: unknown[]
      warnings: { severity: string }[]
    }
    expect(drc).toEqual(
      expect.objectContaining({ passed: true, errors: [], unconnected: [] }),
    )
    expect(drc.warnings.every((entry) => entry.severity === 'warning')).toBe(true)
    expect(existsSync(outputPath)).toBe(true)

    const pcbTool = tools.find((entry) => entry.name === 'thor_export_pcb')
    const pcb = await execute(pcbTool, {
      projectPath: outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(pcb.passed).toBe(true)
    expect(pcb.details.bytes).toBeGreaterThan(0)

    const stepTool = tools.find((entry) => entry.name === 'thor_export_step')
    const step = await execute(stepTool, {
      projectPath: outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(step.passed).toBe(true)
    expect(existsSync(step.details.resolvedOutputPath as string)).toBe(true)
    expect(step.details.bytes).toBeGreaterThan(1000)
  })

  itKicad('validates an envelope-aware board with real KiCad DRC', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_generate_board')
    const outputPath = join(mkdtempSync(join(tmpdir(), 'thor-board-')), 'board.kicad_pcb')
    const result = await execute(tool, {
      spec: ENVELOPE_SPEC,
      outputPath,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.details).toMatchObject({
      placement: 'grid',
      fitsEnvelope: true,
    })
    const drc = result.details.drc as {
      passed: boolean
      errors: unknown[]
      unconnected: unknown[]
    }
    expect(drc).toEqual(
      expect.objectContaining({ passed: true, errors: [], unconnected: [] }),
    )
    expect(existsSync(outputPath)).toBe(true)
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
    expect(result.details.bytes).toBe(statSync(outputPath).size)
  })

  itKicad('runs real ERC and DRC JSON reports when kicad-cli is installed', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-check-'))
    const ercTool = tools.find((entry) => entry.name === 'thor_run_erc')
    const erc = await execute(ercTool, {
      projectPath: SCHEMATIC_FIXTURE,
      outputPath: join(outDir, 'erc.json'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(erc.passed).toBe(true)
    expect(erc.tool).toBe('thor_run_erc')
    const ercDetails = erc.details as {
      counts: { error: number }
      kicadVersion: string
      violations: unknown[]
    }
    expect(ercDetails.counts.error).toBe(0)
    expect(ercDetails.kicadVersion).toMatch(/^\d+\./)

    const drcTool = tools.find((entry) => entry.name === 'thor_run_drc')
    const drc = await execute(drcTool, {
      projectPath: BOARD_FIXTURE,
      outputPath: join(outDir, 'drc.json'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(drc.passed).toBe(true)
    expect(drc.tool).toBe('thor_run_drc')
    const drcDetails = drc.details as {
      counts: { error: number; warning: number }
      unconnectedItems: number
    }
    expect(drcDetails.counts.error).toBe(0)
    expect(drcDetails.counts.warning).toBeGreaterThanOrEqual(1)
    expect(drcDetails.unconnectedItems).toBe(0)
  })

  itKicad('reports DRC error-level violations as structured failures', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_run_drc')
    const result = await execute(tool, {
      projectPath: DRC_ERROR_FIXTURE,
      outputPath: join(mkdtempSync(join(tmpdir(), 'thor-check-')), 'drc.json'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(false)
    const errorCodes = result.errors.map((error) => error.code)
    expect(errorCodes).toContain('DRC_ERROR')
    const details = result.details as {
      counts: { error: number }
      pcbMapping: { pads: number; padsWithUuid: number }
      violations: {
        refs: string[]
        nets: string[]
        items: { ref?: string; pin?: string; net?: string }[]
      }[]
    }
    expect(details.counts.error).toBeGreaterThanOrEqual(2)
    expect(details.violations.some((violation) => violation.refs.includes('J1'))).toBe(true)
    expect(details.violations.flatMap((violation) => violation.nets)).toEqual(
      expect.arrayContaining(['GND', 'VCC']),
    )
    expect(result.errors.some((error) => error.refDes !== undefined)).toBe(true)
    expect(details.pcbMapping).toMatchObject({ pads: 2, padsWithUuid: 0 })
    const mappedItems = details.violations.flatMap((violation) => violation.items)
    expect(mappedItems).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ref: 'J1', pin: '1', net: 'GND' }),
        expect.objectContaining({ ref: 'J2', pin: '1', net: 'VCC' }),
      ]),
    )
  })

  itKicad('maps DRC pad UUIDs back to schematic refs and pins', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_run_drc')
    const result = await execute(tool, {
      projectPath: DRC_UUID_FIXTURE,
      outputPath: join(mkdtempSync(join(tmpdir(), 'thor-check-')), 'drc.json'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(false)
    const details = result.details as {
      pcbMapping: { pads: number; padsWithUuid: number; footprintsWithUuid: number }
      violations: {
        items: { uuid?: string; ref?: string; pin?: string; net?: string }[]
      }[]
    }
    expect(details.pcbMapping).toMatchObject({
      pads: 2,
      padsWithUuid: 2,
      footprintsWithUuid: 2,
    })
    const items = details.violations.flatMap((violation) => violation.items)
    expect(items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          uuid: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
          refs: ['J1'],
          nets: ['GND'],
          ref: 'J1',
          pin: '1',
          net: 'GND',
        }),
        expect.objectContaining({
          uuid: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
          refs: ['J2'],
          nets: ['VCC'],
          ref: 'J2',
          pin: '1',
          net: 'VCC',
        }),
      ]),
    )
  })

  itKicad('exports a parsed BOM and a schematic netlist', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-export-'))

    const bomTool = tools.find((entry) => entry.name === 'thor_export_bom')
    const bom = await execute(bomTool, {
      projectPath: BOM_FIXTURE,
      outputPath: join(outDir, 'bom.csv'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(bom.passed).toBe(true)
    const bomDetails = bom.details as {
      rowCount: number
      rows: Record<string, string>[]
      resolvedOutputPath: string
    }
    expect(bomDetails.rowCount).toBe(1)
    expect(bomDetails.rows[0]?.Refs).toBe('R1')
    expect(bomDetails.rows[0]?.Qty).toBe('1')
    expect(existsSync(bomDetails.resolvedOutputPath)).toBe(true)

    const netlistTool = tools.find((entry) => entry.name === 'thor_export_netlist')
    const netlist = await execute(netlistTool, {
      projectPath: BOM_FIXTURE,
      outputPath: join(outDir, 'board.net'),
      format: 'kicadsexpr',
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(netlist.passed).toBe(true)
    const netlistDetails = netlist.details as {
      lineCount: number
      format: string
      resolvedOutputPath: string
    }
    expect(netlistDetails.format).toBe('kicadsexpr')
    expect(netlistDetails.lineCount).toBeGreaterThan(10)
    expect(existsSync(netlistDetails.resolvedOutputPath)).toBe(true)
  })

  itKicad('exports a schematic SVG with parsed components and nets', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-schematic-'))
    const tool = tools.find((entry) => entry.name === 'thor_export_schematic')

    const result = await execute(tool, {
      projectPath: BOM_FIXTURE,
      outputDir: outDir,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    const details = result.details as {
      svgPath: string
      netlistPath: string
      componentCount: number
      netCount: number
      components: { ref: string; value: string; footprint: string }[]
      nets: { code: string; name: string; nodes: { ref: string; pin: string }[] }[]
    }
    expect(existsSync(details.svgPath)).toBe(true)
    expect(existsSync(details.netlistPath)).toBe(true)
    expect(details.componentCount).toBe(1)
    expect(details.components[0]?.ref).toBe('R1')
    expect(details.nets).toHaveLength(2)
    expect(details.nets[0]?.nodes[0]?.ref).toBe('R1')
    expect(readFileSync(details.svgPath, 'utf8')).toContain('<desc>R1</desc>')
  })

  itKicad('maps schematic wires and pins to nets and extracts ERC refs', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-connected-'))

    const exportTool = tools.find((entry) => entry.name === 'thor_export_schematic')
    const schematic = await execute(exportTool, {
      projectPath: CONNECTED_FIXTURE,
      outputDir: join(outDir, 'schematic'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(schematic.passed).toBe(true)
    const details = schematic.details as {
      wireCount: number
      wires: { code: string; name: string; x1: number; y1: number; x2: number; y2: number }[]
      pins: { ref: string; pin: string; netName: string }[]
    }
    expect(details.wireCount).toBe(1)
    expect(details.wires[0]).toMatchObject({
      code: '1',
      name: 'Net-(R1-Pad1)',
      x1: 100,
      y1: 96.19,
      x2: 110,
      y2: 96.19,
    })
    expect(
      details.pins.find((pin) => pin.ref === 'R1' && pin.pin === '1')?.netName,
    ).toBe('Net-(R1-Pad1)')

    const ercTool = tools.find((entry) => entry.name === 'thor_run_erc')
    const erc = await execute(ercTool, {
      projectPath: CONNECTED_FIXTURE,
      outputPath: join(outDir, 'erc.json'),
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })
    expect(erc.passed).toBe(false)
    const ercDetails = erc.details as { violations: { refs: string[] }[] }
    const refs = ercDetails.violations.flatMap((violation) => violation.refs)
    expect(refs).toEqual(expect.arrayContaining(['R1', 'R2']))
    expect(erc.errors.some((error) => error.refDes !== undefined)).toBe(true)
  })

  itKicad('exports a PCB layer SVG when kicad-cli is installed', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-pcb-'))
    const outputPath = join(outDir, 'board-pcb.svg')
    const tool = tools.find((entry) => entry.name === 'thor_export_pcb')

    const result = await execute(tool, {
      projectPath: BOARD_FIXTURE,
      outputPath,
      layers: 'F.Cu,Edge.Cuts',
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.tool).toBe('thor_export_pcb')
    const details = result.details as {
      svgPath: string
      bytes: number
      layers: string[]
      layerCount: number
    }
    expect(details.svgPath).toBe(outputPath)
    expect(details.bytes).toBeGreaterThan(0)
    expect(details.layers).toEqual(['F.Cu', 'Edge.Cuts'])
    expect(details.layerCount).toBe(2)
    expect(existsSync(outputPath)).toBe(true)
    expect(readFileSync(outputPath, 'utf8')).toContain('<svg')
  })

  it('returns PCB_NOT_FOUND for a missing board without invoking kicad-cli', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_export_pcb')
    const result = await execute(tool, { projectPath: '/tmp/hermod-missing.kicad_pcb' })

    expect(result.passed).toBe(false)
    expect(result.errors[0]?.code).toBe('PCB_NOT_FOUND')
  })

  itKicad('exports a manufacturing package when kicad-cli is installed', async () => {
    const { tools } = setup()
    const outDir = mkdtempSync(join(tmpdir(), 'thor-mfg-'))
    const tool = tools.find((entry) => entry.name === 'thor_export_manufacturing')

    const result = await execute(tool, {
      projectPath: BOARD_FIXTURE,
      outputDir: outDir,
      ...(KICAD_CLI === undefined ? {} : { kicadCliPath: KICAD_CLI }),
    })

    expect(result.passed).toBe(true)
    expect(result.tool).toBe('thor_export_manufacturing')
    const details = result.details as {
      resolvedOutputDir: string
      gerber: { files: { path: string }[]; fileCount: number; edgeCuts: boolean }
      drill: { files: { path: string }[]; fileCount: number }
      position: { path: string; rowCount: number; sideCounts: { top: number; bottom: number } }
      totalBytes: number
    }
    expect(details.resolvedOutputDir).toBe(outDir)
    expect(details.gerber.fileCount).toBeGreaterThan(0)
    expect(details.gerber.edgeCuts).toBe(true)
    expect(details.drill.fileCount).toBeGreaterThan(0)
    expect(details.position.rowCount).toBeGreaterThan(0)
    expect(details.position.sideCounts.top + details.position.sideCounts.bottom).toBe(
      details.position.rowCount,
    )
    expect(details.totalBytes).toBeGreaterThan(0)
    expect(existsSync(details.position.path)).toBe(true)
    expect(existsSync(details.gerber.files[0]!.path)).toBe(true)
    expect(existsSync(details.drill.files[0]!.path)).toBe(true)
  })

  it('checks DFM panelization and impedance on a board', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_check_dfm')
    const result = await execute(tool, {
      projectPath: BOARD_FIXTURE,
      panel: { widthMm: 100, heightMm: 100, gapMm: 2, edgeRailMm: 5 },
      impedance: {
        stackup: {
          dielectricHeightMm: 0.2,
          traceThicknessMm: 0.035,
          dielectricConstant: 4.3,
        },
        rules: [{ name: 'USB', traceWidthMm: 0.3, targetOhm: 50 }],
      },
    })
    expect(result.passed).toBe(true)
    expect(result.tool).toBe('thor_check_dfm')
    const details = result.details as {
      board: { widthMm: number; heightMm: number; closed: boolean; segments: number }
      panel: { checked: boolean; columns: number; rows: number; count: number; utilization: number }
      impedance: { checked: boolean; rules: { computedOhm: number; passed: boolean }[] }
    }
    expect(details.board).toMatchObject({ widthMm: 20, heightMm: 20, closed: true, segments: 4 })
    expect(details.panel).toMatchObject({ checked: true, columns: 4, rows: 4, count: 16 })
    expect(details.panel.utilization).toBeCloseTo(0.64, 4)
    expect(details.impedance.checked).toBe(true)
    expect(details.impedance.rules[0]?.computedOhm).toBeCloseTo(53.5191, 3)
  })

  it('fails DFM when a panel cannot fit or impedance misses tolerance', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_check_dfm')
    const result = await execute(tool, {
      projectPath: BOARD_FIXTURE,
      panel: { widthMm: 25, heightMm: 25, edgeRailMm: 5 },
      impedance: {
        stackup: {
          dielectricHeightMm: 0.2,
          traceThicknessMm: 0.035,
          dielectricConstant: 4.3,
        },
        rules: [{ name: 'X', traceWidthMm: 0.3, targetOhm: 75 }],
      },
    })
    expect(result.passed).toBe(false)
    const codes = result.errors.map((entry) => entry.code)
    expect(codes).toContain('IMPEDANCE_OUT_OF_TOLERANCE')
    expect(codes).toContain('PANEL_FIT_FAILED')
  })

  it('returns PCB_NOT_FOUND for a missing DFM board', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_check_dfm')
    const result = await execute(tool, { projectPath: '/tmp/hermod-missing.kicad_pcb' })
    expect(result.passed).toBe(false)
    expect(result.errors[0]?.code).toBe('PCB_NOT_FOUND')
  })

  it('returns PCB_NOT_FOUND for a missing manufacturing board', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_export_manufacturing')
    const result = await execute(tool, { projectPath: '/tmp/hermod-missing.kicad_pcb' })

    expect(result.passed).toBe(false)
    expect(result.errors[0]?.code).toBe('PCB_NOT_FOUND')
  })

  it('returns INVALID_INPUT when layers resolve to nothing', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_export_pcb')
    const result = await execute(tool, { projectPath: BOARD_FIXTURE, layers: ' , ' })

    expect(result.passed).toBe(false)
    expect(result.errors[0]?.code).toBe('INVALID_INPUT')
  })

  it('returns INPUT_NOT_FOUND for a missing ERC schematic', async () => {
    const { tools } = setup()
    const tool = tools.find((entry) => entry.name === 'thor_run_erc')
    const result = await execute(tool, { projectPath: '/tmp/hermod-missing.kicad_sch' })

    expect(result.passed).toBe(false)
    expect(['KICAD_MISSING', 'INPUT_NOT_FOUND']).toContain(result.errors[0]?.code)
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
