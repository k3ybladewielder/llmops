import { TraceSpanSchema, type TraceSpan } from "../domain/contracts.js";
import { err, ok, type Result } from "../domain/result.js";
import type { DomainId, ModelTier } from "../domain/types.js";

export interface ToolCallRecord {
  readonly name: string;
  readonly args_json: string;
  readonly status: "ok" | "timeout" | "invalid_args" | "skipped";
  readonly result_json: string;
}

export interface SpanInput {
  readonly traceId: string;
  readonly spanId: string;
  readonly parentSpanId: string | null;
  readonly sessionId: string;
  readonly turnIdx: number;
  readonly timestampEpochMs: number;
  readonly domainId: DomainId;
  readonly promptVersion: string;
  readonly modelTier: ModelTier;
  readonly providerId: string;
  readonly cacheHit: boolean;
  readonly tokensIn: number;
  readonly tokensOut: number;
  readonly costUsd: number;
  readonly ttftMs: number;
  readonly tpotMs: number;
  readonly totalLatencyMs: number;
  readonly guardrailLatencyMs: number;
  readonly httpStatus: number;
  readonly fallbackTriggered: boolean;
  readonly circuitState: "closed" | "open" | "half_open";
  readonly guardrailBlocked: boolean;
  readonly piiRedacted: boolean;
  readonly jsonSchemaValid: boolean;
  readonly toolCalls?: readonly ToolCallRecord[];
}

export type TraceValidationError = {
  readonly code: "INVALID_TRACE_SPAN";
  readonly message: string;
};

/**
 * Builds and strictly validates an OTel/Langfuse-compatible TraceSpan against the shared Zod contract.
 */
export function buildValidatedSpan(input: SpanInput): Result<TraceSpan, TraceValidationError> {
  const candidate: Record<string, unknown> = {
    trace_id: input.traceId,
    span_id: input.spanId,
    parent_span_id: input.parentSpanId,
    session_id: input.sessionId,
    turn_idx: input.turnIdx,
    timestamp_epoch_ms: input.timestampEpochMs,
    domain_id: input.domainId,
    prompt_version: input.promptVersion,
    model_tier: input.modelTier,
    provider_id: input.providerId,
    cache_hit: input.cacheHit,
    tokens_in: input.tokensIn,
    tokens_out: input.tokensOut,
    cost_usd: input.costUsd,
    ttft_ms: input.ttftMs,
    tpot_ms: input.tpotMs,
    total_latency_ms: input.totalLatencyMs,
    guardrail_latency_ms: input.guardrailLatencyMs,
    http_status: input.httpStatus,
    fallback_triggered: input.fallbackTriggered,
    circuit_state: input.circuitState,
    guardrail_blocked: input.guardrailBlocked,
    pii_redacted: input.piiRedacted,
    json_schema_valid: input.jsonSchemaValid,
  };
  if (input.toolCalls !== undefined) {
    candidate.tool_calls = input.toolCalls.map((t) => ({
      name: t.name,
      args_json: t.args_json,
      status: t.status,
      result_json: t.result_json,
    }));
  }

  const parsed = TraceSpanSchema.safeParse(candidate);
  if (!parsed.success) {
    return err({
      code: "INVALID_TRACE_SPAN",
      message: parsed.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; "),
    });
  }
  return ok(parsed.data);
}
