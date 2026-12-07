import { fileURLToPath } from 'node:url'
import Schema from '@deepseek-ai/schemastery'

export interface Config {
  /** Python interpreter used for every executor script. */
  pythonPath: string
  /** Directory containing the Python scripts. Defaults to this package's `scripts/`. */
  scriptsDir: string
  /** Hard deadline for one script invocation. */
  timeoutMs: number
  /** Maximum captured stdout bytes before the child is killed. */
  maxOutputBytes: number
}

const DEFAULT_SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))

/**
 * Windows installs expose `python` (or the launcher), while macOS/Linux
 * convention is `python3`. `HERMOD_PYTHON` always wins so a venv can be
 * pinned without editing plugin config.
 */
export const defaultPythonPath = (): string =>
  process.env.HERMOD_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3')

export const Config: Schema<Config> = Schema.object({
  pythonPath: Schema.string().default(defaultPythonPath()),
  scriptsDir: Schema.string().default(DEFAULT_SCRIPTS_DIR),
  timeoutMs: Schema.number().default(30_000),
  maxOutputBytes: Schema.number().default(1_048_576),
})
