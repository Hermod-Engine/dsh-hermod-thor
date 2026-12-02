/**
 * Hermod Thor: the electrical executor.
 *
 * Node owns plugin lifecycle, argument validation, subprocess I/O, and the
 * evidence envelope. Every electrical computation lives in `scripts/*.py` and
 * runs as an isolated child process.
 */

import type { Context } from '@deepseek-ai/cordis'
import { Config } from './config.js'
import { PythonRunner } from './python-runner.js'
import { createCheckEnvironmentTool, createLintBomTool } from './tools.js'

export const name = 'hermod-thor'
export const inject = ['tools']

export { Config }

export { PythonRunner } from './python-runner.js'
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

export { createCheckEnvironmentTool, createLintBomTool } from './tools.js'
export type { ThorToolDeps } from './tools.js'

export function apply(ctx: Context, config: Config): void {
  const runner = new PythonRunner(config)
  // Every child spawned by this plugin is killed when the plugin unloads.
  ctx.effect(() => () => runner.dispose())
  ctx.tools.register(createCheckEnvironmentTool({ runner }))
  ctx.tools.register(createLintBomTool({ runner }))
  ctx.logger(name).info(
    'registered thor_check_environment and thor_lint_bom (python=%s, scripts=%s)',
    config.pythonPath,
    config.scriptsDir,
  )
}
