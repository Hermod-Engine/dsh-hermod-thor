import type { JsonValue, ThorError, ThorEvidenceItem } from './evidence.js'

/**
 * Cross-plugin executor result. Kept as plain JSON so Kvasir (and later
 * Mimir) never import Thor internals across repositories.
 */
export interface ExecutorResultEvent {
  at: string
  executor: string
  tool: string
  passed: boolean
  library_version: string
  errors: ThorError[]
  evidence: ThorEvidenceItem[]
  details: Record<string, JsonValue>
}

declare module '@deepseek-ai/cordis' {
  interface Events {
    /** An executor finished a tool call, successfully or not. */
    'hermod/executor-result'(event: ExecutorResultEvent): void
  }
}
