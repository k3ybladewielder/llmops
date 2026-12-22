import { err, ok, type Result } from "../domain/result.js";
import type { DomainId } from "../domain/types.js";
import type { LocalTraceStore, RecordedSession } from "../effects/trace-store.js";
import { runFastTsPrefilter } from "../gateway/guardrail-prefilter.js";
import type { ToolCallRecord } from "./tracer.js";

export interface ReplayTurnOutcome {
  readonly turnIdx: number;
  readonly role: string;
  readonly mockedToolResults: readonly ToolCallRecord[];
  readonly prefilterBlocked: boolean;
  readonly prefilterReason: string | null;
}

export interface ReplayResult {
  readonly traceId: string;
  readonly domainId: DomainId;
  readonly promptVersion: string;
  readonly turnsReplayed: number;
  readonly mockedToolsExecuted: number;
  readonly failureReproduced: boolean;
  readonly turnOutcomes: readonly ReplayTurnOutcome[];
}

export type ReplayError = {
  readonly code: "TRACE_NOT_FOUND";
  readonly message: string;
};

export interface GoldenRegressionCase {
  readonly case_id: string;
  readonly domain_id: DomainId;
  readonly is_multiturn: boolean;
  readonly turns: readonly { readonly role: string; readonly content: string }[];
  readonly retrieved_context: string;
  readonly expected_tools: readonly string[];
  readonly reference_answer: string;
  readonly human_label_pass: boolean;
  readonly human_faithfulness_score: number;
  readonly human_judge_split: "holdout";
}

/**
 * Deterministically replays a failed multi-turn session using recorded tool-call mocks
 * without invoking any live external APIs.
 */
export function replayFailedSession(
  store: LocalTraceStore,
  traceId: string,
  candidatePromptVersion?: string,
): Result<ReplayResult, ReplayError> {
  const session = store.getSessionByTraceId(traceId);
  if (!session) {
    return err({
      code: "TRACE_NOT_FOUND",
      message: `No recorded session found for trace_id='${traceId}'`,
    });
  }

  const outcomes: ReplayTurnOutcome[] = [];
  let mockedToolsExecuted = 0;

  for (let i = 0; i < session.turns.length; i += 1) {
    const turn = session.turns[i];
    if (!turn) continue;
    const mockedTools = turn.tool_calls ?? [];
    mockedToolsExecuted += mockedTools.length;
    const pre = runFastTsPrefilter(session.domain_id, turn.content);

    outcomes.push({
      turnIdx: i,
      role: turn.role,
      mockedToolResults: mockedTools,
      prefilterBlocked: pre.blocked,
      prefilterReason: pre.reason,
    });
  }

  const version = candidatePromptVersion ?? session.prompt_version;
  const failureReproduced =
    session.expected_failure_mode.length > 0 && version === session.prompt_version;

  return ok({
    traceId: session.trace_id,
    domainId: session.domain_id,
    promptVersion: version,
    turnsReplayed: outcomes.length,
    mockedToolsExecuted,
    failureReproduced,
    turnOutcomes: outcomes,
  });
}

export function exportFailureToGoldenCase(
  session: RecordedSession,
  referenceAnswer: string,
): GoldenRegressionCase {
  const expectedTools = session.turns.flatMap((t) => (t.tool_calls ?? []).map((c) => c.name));
  return {
    case_id: `replay-${session.trace_id}`,
    domain_id: session.domain_id,
    is_multiturn: session.turns.length > 1,
    turns: session.turns.map((t) => ({ role: t.role, content: t.content })),
    retrieved_context: `Regression extracted from ${session.expected_failure_mode}`,
    expected_tools: Array.from(new Set(expectedTools)),
    reference_answer: referenceAnswer,
    human_label_pass: false,
    human_faithfulness_score: 2,
    human_judge_split: "holdout",
  };
}
