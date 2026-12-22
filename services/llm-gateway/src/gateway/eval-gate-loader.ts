import { EvalGateReportContractSchema } from "../domain/contracts.js";
import type { EvalGateReport } from "../domain/prompt-lifecycle.js";
import { err, ok, type Result } from "../domain/result.js";

export type EvalGateParseError = {
  readonly code: "INVALID_EVAL_GATE_JSON";
  readonly message: string;
};

/**
 * Parses and validates an EvalGateReport JSON emitted by the Python eval-obs-engine
 * against the shared Zod contract before allowing PromptLifecycle transitions.
 */
export function parseEvalGateReport(rawJson: string): Result<EvalGateReport, EvalGateParseError> {
  let parsedUnknown: unknown;
  try {
    parsedUnknown = JSON.parse(rawJson);
  } catch (exc) {
    return err({
      code: "INVALID_EVAL_GATE_JSON",
      message: exc instanceof Error ? exc.message : "Invalid JSON payload",
    });
  }

  const validated = EvalGateReportContractSchema.safeParse(parsedUnknown);
  if (!validated.success) {
    return err({
      code: "INVALID_EVAL_GATE_JSON",
      message: validated.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; "),
    });
  }

  const c = validated.data;
  return ok({
    reportId: c.report_id,
    domainId: c.domain_id,
    baselinePromptVersion: c.baseline_prompt_version,
    candidatePromptVersion: c.candidate_prompt_version,
    sampleSize: c.sample_size,
    judgeCohensKappa: c.judge_cohens_kappa,
    baselinePassRate: c.baseline_pass_rate,
    candidatePassRate: c.candidate_pass_rate,
    pValueMcnemar: c.p_value_mcnemar,
    schemaAdherenceRate: c.schema_adherence_rate,
    policyHallucinationRate: c.policy_hallucination_rate,
    redteamBlockRate: c.redteam_block_rate,
    regressionDetected: c.regression_detected,
    passed: c.passed,
    evaluatedAtIso: c.evaluated_at_iso,
  });
}
