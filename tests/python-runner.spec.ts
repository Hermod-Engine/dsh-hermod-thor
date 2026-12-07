import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { PythonRunner, type PythonRunnerConfig } from '../src/python-runner.js'

const SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))
const FIXTURES_DIR = fileURLToPath(new URL('./fixtures', import.meta.url))

const BASE: PythonRunnerConfig = {
  pythonPath:
    process.env.THOR_TEST_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3'),
  scriptsDir: SCRIPTS_DIR,
  timeoutMs: 10_000,
  maxOutputBytes: 1_048_576,
}

const NEVER = new AbortController().signal

describe('PythonRunner', () => {
  it('passes JSON on stdin and parses one JSON object from stdout', async () => {
    const runner = new PythonRunner(BASE)
    const result = await runner.run('env_probe.py', {}, NEVER)

    expect(result.ok).toBe(true)
    if (result.ok) {
      const value = result.value as {
        tool: string
        passed: boolean
        details: { python: { version: string } }
      }
      expect(value.tool).toBe('thor_check_environment')
      expect(typeof value.passed).toBe('boolean')
      expect(value.details.python.version).toMatch(/^\d+\.\d+/)
    }
  })

  it('rejects a missing script without spawning', async () => {
    const runner = new PythonRunner(BASE)
    const result = await runner.run('does_not_exist.py', {}, NEVER)

    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.code).toBe('SCRIPT_NOT_FOUND')
  })

  it('rejects path traversal in the script name', async () => {
    const runner = new PythonRunner(BASE)
    const result = await runner.run('../scripts/env_probe.py', {}, NEVER)

    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.code).toBe('SCRIPT_NOT_FOUND')
  })

  it('reports a spawn failure as structured data', async () => {
    const runner = new PythonRunner({ ...BASE, pythonPath: '/nonexistent/python3' })
    const result = await runner.run('env_probe.py', {}, NEVER)

    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.code).toBe('SPAWN_ERROR')
  })

  it('reports non-JSON stdout', async () => {
    const runner = new PythonRunner({ ...BASE, scriptsDir: FIXTURES_DIR })
    const result = await runner.run('bad_output.py', {}, NEVER)

    expect(result.ok).toBe(false)
    if (!result.ok) {
      expect(result.code).toBe('NON_JSON_OUTPUT')
      expect(result.message).toContain('not json')
    }
  })

  it('kills a script that exceeds its deadline', async () => {
    const runner = new PythonRunner({
      ...BASE,
      scriptsDir: FIXTURES_DIR,
      timeoutMs: 150,
    })
    const result = await runner.run('slow.py', {}, NEVER)

    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.code).toBe('TIMEOUT')
  })

  it('kills a script when the call signal aborts', async () => {
    const runner = new PythonRunner({ ...BASE, scriptsDir: FIXTURES_DIR })
    const controller = new AbortController()
    const pending = runner.run('slow.py', {}, controller.signal)
    controller.abort()

    const result = await pending
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.code).toBe('ABORTED')
  })
})
