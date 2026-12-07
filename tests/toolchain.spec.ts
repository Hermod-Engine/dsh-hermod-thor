import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const SCRIPTS_DIR = fileURLToPath(new URL('../scripts', import.meta.url))
const PYTHON =
  process.env.HERMOD_TEST_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3')

function candidateList(): string[] | undefined {
  // `-I` mirrors the executor spawn flags; the module must still be importable
  // because scripts prepend their own directory to sys.path.
  const result = spawnSync(
    PYTHON,
    [
      '-I',
      '-c',
      `import sys; sys.path.insert(0, ${JSON.stringify(SCRIPTS_DIR)}); import toolchain; print("\\n".join(toolchain.kicad_cli_candidates()))`,
    ],
    { encoding: 'utf8' },
  )
  if (result.error !== undefined || result.status !== 0) return undefined
  return result.stdout.split(/\r?\n/).filter((line) => line.length > 0)
}

const candidates = candidateList()
const itPython = candidates === undefined ? it.skip : it

describe('toolchain discovery', () => {
  itPython('offers platform-specific KiCad candidates', () => {
    expect(candidates).toBeDefined()
    if (process.platform === 'darwin') {
      expect(candidates).toContain(
        '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli',
      )
    } else if (process.platform === 'win32') {
      expect(
        candidates?.some((path) => path.toLowerCase().endsWith('kicad-cli.exe')),
      ).toBe(true)
      expect(
        candidates?.some((path) => path.toLowerCase().includes('program files')),
      ).toBe(true)
    } else {
      expect(candidates).toContain('/usr/bin/kicad-cli')
    }
    expect(new Set(candidates).size).toBe(candidates?.length)
  })
})
