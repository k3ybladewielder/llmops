import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname } from "node:path";
import { RecordedSessionSchema, type TraceSpan } from "../domain/contracts.js";
import type { DomainId } from "../domain/types.js";
import type { ToolCallRecord } from "../observability/tracer.js";

export interface ReplayTurn {
  readonly role: "user" | "assistant" | "tool";
  readonly content: string;
  readonly tool_calls?: readonly ToolCallRecord[] | undefined;
}

export interface RecordedSession {
  readonly trace_id: string;
  readonly session_id: string;
  readonly domain_id: DomainId;
  readonly prompt_version: string;
  readonly turns: readonly ReplayTurn[];
  readonly expected_failure_mode: string;
}

/**
 * Local-First JSONL / in-memory store for OTel spans and multi-turn replay sessions.
 */
export class LocalTraceStore {
  private readonly spans: TraceSpan[] = [];
  private readonly sessions = new Map<string, RecordedSession>();

  constructor(private readonly spansJsonlPath?: string) {
    if (spansJsonlPath) {
      mkdirSync(dirname(spansJsonlPath), { recursive: true });
    }
  }

  recordSpan(span: TraceSpan): void {
    this.spans.push(span);
    if (this.spansJsonlPath) {
      appendFileSync(this.spansJsonlPath, `${JSON.stringify(span)}\n`, "utf-8");
    }
  }

  recordSession(session: RecordedSession): void {
    this.sessions.set(session.trace_id, session);
  }

  loadSessionsFromJsonl(jsonlPath: string): number {
    if (!existsSync(jsonlPath)) return 0;
    const lines = readFileSync(jsonlPath, "utf-8")
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l.length > 0);
    let loaded = 0;
    for (const line of lines) {
      let raw: unknown;
      try {
        raw = JSON.parse(line);
      } catch {
        continue;
      }
      const validated = RecordedSessionSchema.safeParse(raw);
      if (validated.success) {
        this.sessions.set(validated.data.trace_id, validated.data);
        loaded += 1;
      }
    }
    return loaded;
  }

  getSpansByTraceId(traceId: string): readonly TraceSpan[] {
    return this.spans.filter((s) => s.trace_id === traceId);
  }

  getSessionByTraceId(traceId: string): RecordedSession | undefined {
    return this.sessions.get(traceId);
  }
}
