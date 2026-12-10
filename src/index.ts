/**
 * Hermod Thor: the electrical executor.
 *
 * Node owns plugin lifecycle, argument validation, subprocess I/O, and the
 * evidence envelope. Every electrical computation lives in `scripts/*.py` and
 * runs as an isolated child process.
 */

import type { Context } from '@deepseek-ai/cordis'
import './events.js'
import { Config } from './config.js'
import { PythonRunner } from './python-runner.js'
import { THOR_SERVICE, ThorService } from './service.js'
import {
  createCheckDfmTool,
  createCheckEnvironmentTool,
  createDcAnalysisTool,
  createExportBomTool,
  createExportManufacturingTool,
  createExportNetlistTool,
  createExportPcbTool,
  createExportSchematicTool,
  createExportStepTool,
  createGenerateBoardTool,
  createGenerateSchematicTool,
  createLintBomTool,
  createRunDrcTool,
  createRunErcTool,
} from './tools.js'
import type { ThorResult } from './evidence.js'

export const name = 'hermod-thor'
export const inject = ['tools']

export { Config }

export { PythonRunner } from './python-runner.js'
export { THOR_SERVICE, ThorService } from './service.js'
export type {
  BomRequest,
  DfmImpedanceRule,
  DfmImpedanceSpec,
  DcAnalysisRequest,
  DcLoad,
  DcRail,
  DcRailElement,
  DfmPanelSpec,
  DfmRequest,
  ExportBomRequest,
  ExportNetlistRequest,
  ExportManufacturingRequest,
  ExportPcbRequest,
  ExportSchematicRequest,
  GenerateBoardRequest,
  GenerateSchematicRequest,
  KicadCheckRequest,
} from './service.js'
export type {
  PythonRunnerConfig,
  RunnerFailure,
  RunnerFailureCode,
  RunnerResult,
  RunnerSuccess,
} from './python-runner.js'

export {
  ThorContractError,
  isJsonValue,
  parseThorResult,
  runnerFailureResult,
} from './evidence.js'
export type {
  JsonValue,
  ThorError,
  ThorEvidenceItem,
  ThorResult,
} from './evidence.js'

export {
  createCheckDfmTool,
  createCheckEnvironmentTool,
  createDcAnalysisTool,
  createExportBomTool,
  createExportManufacturingTool,
  createExportNetlistTool,
  createExportPcbTool,
  createExportSchematicTool,
  createExportStepTool,
  createGenerateBoardTool,
  createGenerateSchematicTool,
  createLintBomTool,
  createRunDrcTool,
  createRunErcTool,
} from './tools.js'
export type { ThorToolDeps } from './tools.js'

export type { ExecutorResultEvent } from './events.js'

export function apply(ctx: Context, config: Config): void {
  const runner = new PythonRunner(config)
  // Every child spawned by this plugin is killed when the plugin unloads.
  ctx.effect(() => () => runner.dispose())

  const onResult = (result: ThorResult): void => {
    ctx.emit('hermod/executor-result', {
      at: new Date().toISOString(),
      executor: 'thor',
      tool: result.tool,
      passed: result.passed,
      library_version: result.library_version,
      errors: result.errors,
      evidence: result.evidence,
      details: result.details,
    })
  }

  const service = new ThorService(runner, onResult)
  ctx.provide(THOR_SERVICE, service)
  const deps = { service }
  ctx.tools.register(createCheckEnvironmentTool(deps))
  ctx.tools.register(createExportStepTool(deps))
  ctx.tools.register(createLintBomTool(deps))
  ctx.tools.register(createRunErcTool(deps))
  ctx.tools.register(createRunDrcTool(deps))
  ctx.tools.register(createExportBomTool(deps))
  ctx.tools.register(createExportNetlistTool(deps))
  ctx.tools.register(createExportPcbTool(deps))
  ctx.tools.register(createExportSchematicTool(deps))
  ctx.tools.register(createGenerateSchematicTool(deps))
  ctx.tools.register(createGenerateBoardTool(deps))
  ctx.tools.register(createExportManufacturingTool(deps))
  ctx.tools.register(createCheckDfmTool(deps))
  ctx.tools.register(createDcAnalysisTool(deps))

  ctx.logger(name).info(
    'registered 13 Thor tools (python=%s, scripts=%s)',
    config.pythonPath,
    config.scriptsDir,
  )
}
