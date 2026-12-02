/**
 * The shared Thor evidence contract.
 *
 * Every executor script prints one JSON object with these fields. Heimdall
 * consumes the same shape from every executor, so the Node side validates the
 * contract instead of trusting prose or exit codes alone.
 */

export type JsonValue =
  | null
  | boolean
  | number
  | string
  | JsonValue[]
  | { [key: string]: JsonValue }

export interface ThorEvidenceItem {
  kind: string
  detail: string
}

export interface ThorError {
  code: string
  message: string
  refDes?: string
}

export interface ThorResult {
  passed: boolean
  tool: string
  library_version: string
  evidence: ThorEvidenceItem[]
  errors: ThorError[]
  details: Record<string, JsonValue>
}

export class ThorContractError extends Error {
  readonly code = 'THOR_INVALID_EVIDENCE'

  constructor(message: string) {
    super(message)
    this.name = 'ThorContractError'
  }
}

export function isJsonValue(value: unknown): value is JsonValue {
  if (value === null) return true
  switch (typeof value) {
    case 'string':
    case 'boolean':
      return true
    case 'number':
      return Number.isFinite(value)
    case 'object': {
      if (Array.isArray(value)) return value.every(isJsonValue)
      return Object.values(value as Record<string, unknown>).every(isJsonValue)
    }
    default:
      return false
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function parseEvidence(value: unknown): ThorEvidenceItem[] {
  if (!Array.isArray(value)) {
    throw new ThorContractError('evidence must be an array.')
  }
  return value.map((item, index) => {
    if (!isRecord(item) || !isNonEmptyString(item.kind) || typeof item.detail !== 'string') {
      throw new ThorContractError(`evidence[${index}] must be {kind, detail}.`)
    }
    return { kind: item.kind, detail: item.detail }
  })
}

function parseErrors(value: unknown): ThorError[] {
  if (!Array.isArray(value)) {
    throw new ThorContractError('errors must be an array.')
  }
  return value.map((item, index) => {
    if (!isRecord(item) || !isNonEmptyString(item.code) || typeof item.message !== 'string') {
      throw new ThorContractError(`errors[${index}] must be {code, message}.`)
    }
    const error: ThorError = { code: item.code, message: item.message }
    if (item.refDes !== undefined) {
      if (!isNonEmptyString(item.refDes)) {
        throw new ThorContractError(`errors[${index}].refDes must be a non-empty string.`)
      }
      error.refDes = item.refDes
    }
    return error
  })
}

function parseDetails(value: unknown): Record<string, JsonValue> {
  if (!isRecord(value)) {
    throw new ThorContractError('details must be an object.')
  }
  for (const [key, entry] of Object.entries(value)) {
    if (!isJsonValue(entry)) {
      throw new ThorContractError(`details.${key} is not lossless JSON.`)
    }
  }
  return value as Record<string, JsonValue>
}

/** Validate one script payload against the shared executor contract. */
export function parseThorResult(value: unknown): ThorResult {
  if (!isRecord(value)) {
    throw new ThorContractError('Script output must be a JSON object.')
  }
  if (typeof value.passed !== 'boolean') {
    throw new ThorContractError('passed must be a boolean.')
  }
  if (!isNonEmptyString(value.tool)) {
    throw new ThorContractError('tool must be a non-empty string.')
  }
  if (!isNonEmptyString(value.library_version)) {
    throw new ThorContractError('library_version must be a non-empty string.')
  }
  return {
    passed: value.passed,
    tool: value.tool,
    library_version: value.library_version,
    evidence: parseEvidence(value.evidence),
    errors: parseErrors(value.errors),
    details: parseDetails(value.details ?? {}),
  }
}

/** Build a structured result for transport-level failures (spawn, timeout, ...). */
export function runnerFailureResult(
  tool: string,
  code: string,
  message: string,
  detail?: string,
): ThorResult {
  return {
    passed: false,
    tool,
    library_version: 'unknown',
    evidence: [
      { kind: 'runner', detail: message },
      ...(detail === undefined ? [] : [{ kind: 'runner_stderr', detail }]),
    ],
    errors: [{ code, message }],
    details: {},
  }
}
