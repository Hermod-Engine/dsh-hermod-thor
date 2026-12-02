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

export const Config: Schema<Config> = Schema.object({
  pythonPath: Schema.string().default('python3'),
  scriptsDir: Schema.string().default(DEFAULT_SCRIPTS_DIR),
  timeoutMs: Schema.number().default(30_000),
  maxOutputBytes: Schema.number().default(1_048_576),
})
