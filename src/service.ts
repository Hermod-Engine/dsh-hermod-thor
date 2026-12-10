/**
 * Structurally shared electrical-executor service.
 *
 * Tools and Heimdall both call this service, so every invocation (including
 * gate-driven evidence runs) publishes `hermod/executor-result` for Kvasir.
 */

import {
  parseThorResult,
  runnerFailureResult,
  type ThorResult,
} from './evidence.js'
import type { PythonRunner } from './python-runner.js'

/** Service key Heimdall resolves with `ctx.get('hermodElectrical')`. */
export const THOR_SERVICE = 'hermodElectrical'

export interface KicadCheckRequest {
  projectPath: string
  outputPath?: string
  kicadCliPath?: string
}

export interface BomRequest {
  components: unknown[]
}

export interface ExportBomRequest {
  projectPath: string
  outputPath?: string
  fields?: string
  labels?: string
  excludeDnp?: boolean
  kicadCliPath?: string
}

export interface ExportNetlistRequest {
  projectPath: string
  outputPath?: string
  format?: string
  kicadCliPath?: string
}

export interface ExportSchematicRequest {
  projectPath: string
  outputDir?: string
  kicadCliPath?: string
}

export interface GenerateSchematicRequest {
  /** Heimdall's design specification (`buildDesignSpec` output). */
  spec: Record<string, unknown>
  outputPath?: string
  outputDir?: string
  /** Run KiCad ERC immediately after writing; defaults to true. */
  validate?: boolean
  kicadCliPath?: string
}

export interface GenerateBoardRequest {
  /** Heimdall's design specification (`buildDesignSpec` output). */
  spec: Record<string, unknown>
  outputPath?: string
  outputDir?: string
  /** Run KiCad DRC immediately after writing; defaults to true. */
  validate?: boolean
  kicadCliPath?: string
}

export interface ExportPcbRequest {
  projectPath: string
  outputPath?: string
  layers?: string
  kicadCliPath?: string
}

export interface ExportManufacturingRequest {
  projectPath: string
  outputDir?: string
  layers?: string
  kicadCliPath?: string
}

export interface DfmPanelSpec {
  widthMm: number
  heightMm: number
  gapMm?: number
  edgeRailMm?: number
  minEdgeRailMm?: number
  minPanels?: number
}

export interface DfmImpedanceRule {
  name?: string
  net?: string
  traceWidthMm: number
  targetOhm: number
  toleranceOhm?: number
}

export interface DfmImpedanceSpec {
  stackup: {
    dielectricHeightMm: number
    traceThicknessMm: number
    dielectricConstant: number
  }
  rules: DfmImpedanceRule[]
}

export interface DfmRequest {
  projectPath: string
  panel?: DfmPanelSpec
  impedance?: DfmImpedanceSpec
}

export interface DcRailElement {
  id: string
  kind?: string
  resistanceOhm: number
}

export interface DcLoad {
  id: string
  cardId?: string
  currentA: number
  voltageMin?: number
  voltageMax?: number
}

export interface DcRail {
  id: string
  label?: string
  sourceVoltage: number
  maxCurrent?: number
  elements?: DcRailElement[]
  loads: DcLoad[]
}

export interface DcAnalysisRequest {
  rails: DcRail[]
}

export class ThorService {
  readonly #runner: PythonRunner
  readonly #onResult: ((result: ThorResult) => void) | undefined

  constructor(runner: PythonRunner, onResult?: (result: ThorResult) => void) {
    this.#runner = runner
    this.#onResult = onResult
  }

  async #run(
    tool: string,
    script: string,
    input: unknown,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    const result = await this.#runner.run(script, input, signal)
    if (!result.ok) {
      if (result.code === 'ABORTED') signal.throwIfAborted()
      const failure = runnerFailureResult(
        tool,
        result.code,
        result.message,
        result.stderr.length > 0 ? result.stderr : undefined,
      )
      this.#onResult?.(failure)
      return failure
    }
    const parsed = parseThorResult(result.value)
    this.#onResult?.(parsed)
    return parsed
  }

  async checkEnvironment(signal: AbortSignal): Promise<ThorResult> {
    return await this.#run('thor_check_environment', 'env_probe.py', {}, signal)
  }

  async lintBom(request: BomRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run(
      'thor_lint_bom',
      'bom_lint.py',
      { components: request.components },
      signal,
    )
  }

  async exportStep(request: KicadCheckRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run(
      'thor_export_step',
      'export_step.py',
      {
        projectPath: request.projectPath,
        ...(request.outputPath === undefined ? {} : { outputPath: request.outputPath }),
        ...(request.kicadCliPath === undefined
          ? {}
          : { kicadCliPath: request.kicadCliPath }),
      },
      signal,
    )
  }

  async runErc(request: KicadCheckRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run(
      'thor_run_erc',
      'kicad_check.py',
      { kind: 'erc', ...request },
      signal,
    )
  }

  async runDrc(request: KicadCheckRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run(
      'thor_run_drc',
      'kicad_check.py',
      { kind: 'drc', ...request },
      signal,
    )
  }

  async exportBom(request: ExportBomRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run('thor_export_bom', 'export_bom.py', request, signal)
  }

  async exportNetlist(
    request: ExportNetlistRequest,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    return await this.#run(
      'thor_export_netlist',
      'export_netlist.py',
      request,
      signal,
    )
  }

  async exportPcb(request: ExportPcbRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run(
      'thor_export_pcb',
      'export_pcb.py',
      {
        projectPath: request.projectPath,
        ...(request.outputPath === undefined ? {} : { outputPath: request.outputPath }),
        ...(request.layers === undefined ? {} : { layers: request.layers }),
        ...(request.kicadCliPath === undefined
          ? {}
          : { kicadCliPath: request.kicadCliPath }),
      },
      signal,
    )
  }

  async generateSchematic(
    request: GenerateSchematicRequest,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    return await this.#run(
      'thor_generate_schematic',
      'generate_schematic.py',
      request,
      signal,
    )
  }

  /** Materialize the design spec as a deterministic two-layer PCB and run DRC. */
  async generateBoard(
    request: GenerateBoardRequest,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    return await this.#run(
      'thor_generate_board',
      'generate_board.py',
      request,
      signal,
    )
  }

  async exportSchematic(
    request: ExportSchematicRequest,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    return await this.#run(
      'thor_export_schematic',
      'export_schematic.py',
      request,
      signal,
    )
  }

  async exportManufacturing(
    request: ExportManufacturingRequest,
    signal: AbortSignal,
  ): Promise<ThorResult> {
    return await this.#run(
      'thor_export_manufacturing',
      'export_manufacturing.py',
      {
        projectPath: request.projectPath,
        ...(request.outputDir === undefined ? {} : { outputDir: request.outputDir }),
        ...(request.layers === undefined ? {} : { layers: request.layers }),
        ...(request.kicadCliPath === undefined
          ? {}
          : { kicadCliPath: request.kicadCliPath }),
      },
      signal,
    )
  }

  async checkDfm(request: DfmRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run('thor_check_dfm', 'dfm_check.py', request, signal)
  }

  /** Closed-form lumped DC rail analysis; no SPICE dependency. */
  async dcAnalysis(request: DcAnalysisRequest, signal: AbortSignal): Promise<ThorResult> {
    return await this.#run('thor_dc_analysis', 'dc_analysis.py', request, signal)
  }
}

declare module '@deepseek-ai/cordis' {
  interface Context {
    /** Present when dsh-hermod-thor is mounted. */
    hermodElectrical: ThorService
  }
}
