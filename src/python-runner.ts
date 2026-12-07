/**
 * Spawns one Python script per tool call, passes JSON on stdin, and parses one
 * JSON object from stdout.
 *
 * Every live child is tracked so the plugin fiber can kill it on unload. A
 * single call is additionally bounded by `exec.signal`, a timeout, and an
 * output byte cap; no script can outlive the plugin or flood memory.
 */

import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process'
import { existsSync } from 'node:fs'
import { isAbsolute, relative, resolve } from 'node:path'
import type { Config } from './config.js'

export type RunnerFailureCode =
  | 'ABORTED'
  | 'EMPTY_OUTPUT'
  | 'NON_JSON_OUTPUT'
  | 'OUTPUT_TOO_LARGE'
  | 'SCRIPT_NOT_FOUND'
  | 'SPAWN_ERROR'
  | 'TIMEOUT'

export interface RunnerSuccess {
  ok: true
  value: unknown
  exitCode: number | null
  stderr: string
  durationMs: number
}

export interface RunnerFailure {
  ok: false
  code: RunnerFailureCode
  message: string
  stderr: string
  exitCode: number | null
  durationMs: number
}

export type RunnerResult = RunnerSuccess | RunnerFailure

export type PythonRunnerConfig = Pick<
  Config,
  'pythonPath' | 'scriptsDir' | 'timeoutMs' | 'maxOutputBytes'
>

const SCRIPT_NAME = /^[a-z0-9_]+\.py$/i

export class PythonRunner {
  readonly #config: PythonRunnerConfig
  readonly #live = new Set<ChildProcessWithoutNullStreams>()

  constructor(config: PythonRunnerConfig) {
    this.#config = config
  }

  /** Kill every child that is still running. Called from the plugin effect. */
  dispose(): void {
    for (const child of this.#live) {
      if (child.exitCode === null) child.kill('SIGKILL')
    }
    this.#live.clear()
  }

  async run(scriptName: string, input: unknown, signal: AbortSignal): Promise<RunnerResult> {
    const startedAt = Date.now()
    const fail = (
      code: RunnerFailureCode,
      message: string,
      stderr = '',
      exitCode: number | null = null,
    ): RunnerFailure => ({
      ok: false,
      code,
      message,
      stderr,
      exitCode,
      durationMs: Date.now() - startedAt,
    })

    if (signal.aborted) {
      return fail('ABORTED', 'The tool call was cancelled before the script started.')
    }

    const scriptPath = this.#resolveScript(scriptName)
    if (scriptPath === undefined) {
      return fail('SCRIPT_NOT_FOUND', `Script ${scriptName} was not found in the configured scripts directory.`)
    }

    const { pythonPath, timeoutMs, maxOutputBytes } = this.#config

    return await new Promise<RunnerResult>((settle) => {
      let child: ChildProcessWithoutNullStreams
      try {
        child = spawn(pythonPath, ['-I', scriptPath], {
          stdio: ['pipe', 'pipe', 'pipe'],
          env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
          // Avoid a console window flash when DSH runs as a GUI app on Windows.
          windowsHide: true,
        })
      } catch (error) {
        settle(fail('SPAWN_ERROR', `Failed to spawn ${pythonPath}: ${describe(error)}`))
        return
      }

      this.#live.add(child)

      const stdout: Buffer[] = []
      const stderrChunks: Buffer[] = []
      let stdoutBytes = 0
      let stderrBytes = 0
      let settled = false
      let timedOut = false
      let aborted = false
      let overflow = false

      const kill = (): void => {
        if (child.exitCode === null) child.kill('SIGKILL')
      }

      const onAbort = (): void => {
        aborted = true
        kill()
      }
      signal.addEventListener('abort', onAbort, { once: true })

      const timer = setTimeout(() => {
        timedOut = true
        kill()
      }, Math.max(1, timeoutMs))

      const cleanup = (): void => {
        clearTimeout(timer)
        signal.removeEventListener('abort', onAbort)
        this.#live.delete(child)
      }

      const finish = (result: RunnerResult): void => {
        if (settled) return
        settled = true
        cleanup()
        settle(result)
      }

      child.on('error', (error) => {
        finish(fail('SPAWN_ERROR', `Failed to spawn ${pythonPath}: ${describe(error)}`))
      })

      child.stdout.on('data', (chunk: Buffer) => {
        stdoutBytes += chunk.length
        if (stdoutBytes > maxOutputBytes) {
          overflow = true
          kill()
          return
        }
        stdout.push(chunk)
      })

      child.stderr.on('data', (chunk: Buffer) => {
        stderrBytes += chunk.length
        if (stderrBytes > maxOutputBytes) return
        stderrChunks.push(chunk)
      })

      child.on('close', (exitCode) => {
        const stderr = Buffer.concat(stderrChunks).toString('utf8').trim()
        const durationMs = Date.now() - startedAt

        if (aborted) {
          finish(fail('ABORTED', 'The tool call was cancelled.', stderr, exitCode))
          return
        }
        if (timedOut) {
          finish(fail('TIMEOUT', `Script ${scriptName} exceeded ${timeoutMs} ms.`, stderr, exitCode))
          return
        }
        if (overflow) {
          finish(
            fail(
              'OUTPUT_TOO_LARGE',
              `Script ${scriptName} exceeded the ${maxOutputBytes}-byte stdout cap.`,
              stderr,
              exitCode,
            ),
          )
          return
        }

        const text = Buffer.concat(stdout).toString('utf8').trim()
        if (text.length === 0) {
          finish(fail('EMPTY_OUTPUT', `Script ${scriptName} produced no JSON on stdout.`, stderr, exitCode))
          return
        }

        let value: unknown
        try {
          value = JSON.parse(text)
        } catch (error) {
          finish(
            fail(
              'NON_JSON_OUTPUT',
              `Script ${scriptName} stdout was not JSON: ${describe(error)}. Preview: ${preview(text)}`,
              stderr,
              exitCode,
            ),
          )
          return
        }

        finish({ ok: true, value, exitCode, stderr, durationMs })
      })

      // A script may exit before consuming stdin; EPIPE is not a gate failure.
      child.stdin.on('error', () => {})
      child.stdin.end(JSON.stringify(input))
    })
  }

  #resolveScript(scriptName: string): string | undefined {
    if (!SCRIPT_NAME.test(scriptName)) return undefined
    const base = resolve(this.#config.scriptsDir)
    const candidate = resolve(base, scriptName)
    const rel = relative(base, candidate)
    if (rel.startsWith('..') || isAbsolute(rel)) return undefined
    return existsSync(candidate) ? candidate : undefined
  }
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function preview(text: string): string {
  return text.length > 300 ? `${text.slice(0, 300)}...` : text
}
