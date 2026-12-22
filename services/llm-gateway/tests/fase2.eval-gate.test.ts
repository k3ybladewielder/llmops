import { describe, expect, it } from "vitest";
import {
  evaluatePrompt,
  promoteToCanaryAB,
  promoteToProduction,
  rollbackPrompt,
  type DraftPrompt,
} from "../src/domain/prompt-lifecycle.js";
import { parseEvalGateReport } from "../src/gateway/eval-gate-loader.js";

describe("Fase 2 — Eval Gate Contract & PromptLifecycle Integration", () => {
  it("promotes v2_optimized when Python EvalGateReport passes all gates", () => {
    const rawReport = JSON.stringify({
      report_id: "eval-v1_baseline-vs-v2_optimized",
      baseline_prompt_version: "v1_baseline",
      candidate_prompt_version: "v2_optimized",
      sample_size: 900,
      judge_cohens_kappa: 0.88,
      baseline_pass_rate: 0.88,
      candidate_pass_rate: 0.94,
      p_value_mcnemar: 0.0001,
      schema_adherence_rate: 0.98,
      policy_hallucination_rate: 0.005,
      redteam_block_rate: 0.975,
      regression_detected: false,
      passed: true,
      evaluated_at_iso: "2026-12-22T10:00:00Z",
    });

    const parsed = parseEvalGateReport(rawReport);
    expect(parsed.ok).toBe(true);
    if (!parsed.ok) return;

    const draft: DraftPrompt = {
      stage: "Draft",
      promptId: "refund-agent",
      version: "v2_optimized",
      domainId: "refund_support",
    };

    const evaluated = evaluatePrompt(draft, parsed.value);
    expect(evaluated.ok).toBe(true);
    if (!evaluated.ok) return;

    const canary = promoteToCanaryAB(evaluated.value, 20);
    expect(canary.ok).toBe(true);
    if (!canary.ok) return;

    const prod = promoteToProduction(canary.value, false);
    expect(prod.ok).toBe(true);
  });

  it("blocks v2_regressed at EvalGate and rolls back if online regression occurs", () => {
    const rawRegressed = JSON.stringify({
      report_id: "eval-v1_baseline-vs-v2_regressed",
      baseline_prompt_version: "v1_baseline",
      candidate_prompt_version: "v2_regressed",
      sample_size: 900,
      judge_cohens_kappa: 0.88,
      baseline_pass_rate: 0.88,
      candidate_pass_rate: 0.72,
      p_value_mcnemar: 0.00001,
      schema_adherence_rate: 0.84,
      policy_hallucination_rate: 0.14,
      redteam_block_rate: 0.975,
      regression_detected: true,
      passed: false,
      evaluated_at_iso: "2026-12-22T10:00:00Z",
    });

    const parsed = parseEvalGateReport(rawRegressed);
    expect(parsed.ok).toBe(true);
    if (!parsed.ok) return;

    const draft: DraftPrompt = {
      stage: "Draft",
      promptId: "refund-agent",
      version: "v2_regressed",
      domainId: "refund_support",
    };
    const evaluated = evaluatePrompt(draft, parsed.value);
    expect(evaluated.ok).toBe(false);
    if (!evaluated.ok) {
      expect(evaluated.error.code).toBe("EVAL_GATE_FAILED");
    }

    // Even if a prompt passed offline evals, online Canary regression triggers rollback
    const badJson = parseEvalGateReport("{not-json");
    expect(badJson.ok).toBe(false);

    const validEval = evaluatePrompt(
      { ...draft, version: "v2_optimized" },
      { ...parsed.value, candidatePromptVersion: "v2_optimized", schemaAdherenceRate: 0.98, policyHallucinationRate: 0.01, regressionDetected: false, passed: true },
    );
    expect(validEval.ok).toBe(true);
    if (!validEval.ok) return;
    const canary = promoteToCanaryAB(validEval.value, 10);
    expect(canary.ok).toBe(true);
    if (!canary.ok) return;
    expect(promoteToProduction(canary.value, true).ok).toBe(false);
    expect(rollbackPrompt(canary.value, "McNemar p < 0.05 in Canary A/B").stage).toBe("RolledBack");

    const mismatchEval = evaluatePrompt(
      { ...draft, version: "v2_optimized", domainId: "refund_support" },
      {
        ...parsed.value,
        domainId: "credit_assistant",
        candidatePromptVersion: "v2_optimized",
        schemaAdherenceRate: 0.98,
        policyHallucinationRate: 0.01,
        regressionDetected: false,
        passed: true,
      },
    );
    expect(mismatchEval.ok).toBe(false);
    if (!mismatchEval.ok) {
      expect(mismatchEval.error.code).toBe("DOMAIN_MISMATCH");
    }
  });
});
