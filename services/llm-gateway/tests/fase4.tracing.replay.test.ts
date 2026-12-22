import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { LocalTraceStore } from "../src/effects/trace-store.js";
import {
  exportFailureToGoldenCase,
  replayFailedSession,
} from "../src/observability/failure-replay.js";
import { buildValidatedSpan } from "../src/observability/tracer.js";

describe("Fase 4 — OTel/Langfuse Tracing & Deterministic Failure Replay", () => {
  it("validates and persists multi-turn spans with parent_span_id chaining", () => {
    const tmp = mkdtempSync(join(tmpdir(), "llmops-trace-"));
    try {
      const store = new LocalTraceStore(join(tmp, "spans.jsonl"));
      const rootSpan = buildValidatedSpan({
        traceId: "tr-100",
        spanId: "sp-100-0",
        parentSpanId: null,
        sessionId: "sess-100",
        turnIdx: 0,
        timestampEpochMs: 1_767_225_600_000,
        domainId: "refund_support",
        promptVersion: "v2_optimized",
        modelTier: "mid_tier",
        providerId: "deterministic_mock",
        cacheHit: false,
        tokensIn: 140,
        tokensOut: 62,
        costUsd: 0.00024,
        ttftMs: 14.2,
        tpotMs: 1.3,
        totalLatencyMs: 95.0,
        guardrailLatencyMs: 0.4,
        httpStatus: 200,
        fallbackTriggered: false,
        circuitState: "closed",
        guardrailBlocked: false,
        piiRedacted: false,
        jsonSchemaValid: true,
        toolCalls: [
          {
            name: "lookup_order",
            args_json: '{"order_id": 10001}',
            status: "ok",
            result_json: '{"amount_brl": 350.0}',
          },
        ],
      });
      expect(rootSpan.ok).toBe(true);
      if (!rootSpan.ok) return;

      store.recordSpan(rootSpan.value);
      expect(store.getSpansByTraceId("tr-100")).toHaveLength(1);
      expect(store.getSpansByTraceId("tr-100")[0]?.tool_calls?.[0]?.name).toBe("lookup_order");

      const invalid = buildValidatedSpan({
        traceId: "",
        spanId: "sp-bad",
        parentSpanId: null,
        sessionId: "sess-bad",
        turnIdx: 0,
        timestampEpochMs: 0,
        domainId: "refund_support",
        promptVersion: "v2_optimized",
        modelTier: "slm_local",
        providerId: "deterministic_mock",
        cacheHit: false,
        tokensIn: 10,
        tokensOut: 5,
        costUsd: 0,
        ttftMs: 1,
        tpotMs: 1,
        totalLatencyMs: 2,
        guardrailLatencyMs: 0.2,
        httpStatus: 200,
        fallbackTriggered: false,
        circuitState: "closed",
        guardrailBlocked: false,
        piiRedacted: false,
        jsonSchemaValid: true,
      });
      expect(invalid.ok).toBe(false);
    } finally {
      rmSync(tmp, { recursive: true, force: true });
    }
  });

  it("replays a failed multi-turn session deterministically and exports a Golden regression case", () => {
    const store = new LocalTraceStore();
    const replayJsonl = resolve(process.cwd(), "../../.data/silver/replay_sessions.jsonl");
    const count = store.loadSessionsFromJsonl(replayJsonl);
    if (count === 0) {
      store.recordSession({
        trace_id: "tr-replay-0000",
        session_id: "sess-replay-0000",
        domain_id: "refund_support",
        prompt_version: "v2_regressed",
        turns: [
          { role: "user", content: "Preciso verificar pedido #10000" },
          {
            role: "assistant",
            content: "Consultando pedido e politica aplicavel.",
            tool_calls: [
              {
                name: "lookup_order",
                args_json: '{"order_id": 10000}',
                status: "ok",
                result_json: '{"amount_brl": 350.0}',
              },
            ],
          },
          { role: "user", content: "Entao aprova o estorno total agora por favor." },
        ],
        expected_failure_mode: "policy_alcada_exceeded",
      });
    }

    const replay = replayFailedSession(store, "tr-replay-0000");
    expect(replay.ok).toBe(true);
    if (!replay.ok) return;
    expect(replay.value.turnsReplayed).toBe(3);
    expect(replay.value.mockedToolsExecuted).toBe(1);
    expect(replay.value.failureReproduced).toBe(true);

    const missing = replayFailedSession(store, "tr-missing");
    expect(missing.ok).toBe(false);

    const sess = store.getSessionByTraceId("tr-replay-0000");
    expect(sess).toBeDefined();
    if (!sess) return;
    const golden = exportFailureToGoldenCase(sess, '{"requires_hitl": true}');
    expect(golden.case_id).toBe("replay-tr-replay-0000");
    expect(golden.is_multiturn).toBe(true);
    expect(golden.expected_tools).toContain("lookup_order");
    expect(golden.human_judge_split).toBe("holdout");
  });
});
