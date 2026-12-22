import { z } from "zod";

export const DomainIdSchema = z.enum([
  "refund_support",
  "credit_assistant",
  "merchant_ops",
  "semantic_analytics",
]);

export const ModelTierSchema = z.enum(["slm_local", "mid_tier", "frontier"]);

export const GatewayMessageSchema = z
  .object({
    role: z.enum(["user", "assistant", "tool"]),
    content: z.string().max(16_384),
  })
  .strict();

export const GatewayRequestSchema = z
  .object({
    request_id: z.string().min(1),
    trace_id: z.string().min(1),
    session_id: z.string().min(1),
    domain_id: DomainIdSchema,
    actor_id: z.number().int().min(0),
    region_id: z.number().int().min(0).max(11),
    turn_idx: z.number().int().min(0).max(20),
    prompt_version: z.string().min(1),
    messages: z.array(GatewayMessageSchema).min(1),
    tools_declared: z.array(z.string().min(1)).optional(),
    max_tokens: z.number().int().min(1).max(8192),
    requested_tier: z.enum(["auto", "slm_local", "mid_tier", "frontier"]).optional(),
  })
  .strict();

export const GuardrailVerdictSchema = z
  .object({
    request_id: z.string().min(1),
    stage: z.enum(["input", "output"]),
    allowed: z.boolean(),
    blocked_reason: z.string().nullable().optional(),
    injection_score: z.number().min(0).max(1),
    pii_redacted_count: z.number().int().min(0),
    pii_types_found: z.array(z.enum(["CPF", "CNPJ", "PIX_KEY", "PAN", "EMAIL", "PHONE_BR"])).optional(),
    redacted_text: z.string(),
    policy_violations: z.array(z.string()),
    latency_ms: z.number().min(0),
  })
  .strict();

export const ToolCallTraceSchema = z
  .object({
    name: z.string().min(1),
    args_json: z.string(),
    status: z.enum(["ok", "timeout", "invalid_args", "skipped"]),
    result_json: z.string(),
  })
  .strict();

export const TraceSpanSchema = z
  .object({
    trace_id: z.string().min(1),
    span_id: z.string().min(1),
    parent_span_id: z.string().nullable().optional(),
    session_id: z.string().min(1),
    turn_idx: z.number().int().min(0),
    timestamp_epoch_ms: z.number().int().min(0),
    domain_id: DomainIdSchema,
    prompt_version: z.string().min(1),
    model_tier: ModelTierSchema,
    provider_id: z.string().min(1),
    cache_hit: z.boolean(),
    tokens_in: z.number().int().min(0),
    tokens_out: z.number().int().min(0),
    cost_usd: z.number().min(0),
    ttft_ms: z.number().min(0),
    tpot_ms: z.number().min(0),
    total_latency_ms: z.number().min(0),
    guardrail_latency_ms: z.number().min(0),
    http_status: z.number().int().min(100).max(599),
    fallback_triggered: z.boolean(),
    circuit_state: z.enum(["closed", "open", "half_open"]),
    guardrail_blocked: z.boolean(),
    pii_redacted: z.boolean(),
    json_schema_valid: z.boolean(),
    tool_calls: z.array(ToolCallTraceSchema).optional(),
  })
  .strict();

export const EvalGateReportContractSchema = z
  .object({
    report_id: z.string().min(1),
    domain_id: z
      .enum(["all_domains", "refund_support", "credit_assistant", "merchant_ops", "semantic_analytics"])
      .default("all_domains"),
    baseline_prompt_version: z.string().min(1),
    candidate_prompt_version: z.string().min(1),
    sample_size: z.number().int().min(1),
    judge_cohens_kappa: z.number().min(-1).max(1),
    baseline_pass_rate: z.number().min(0).max(1),
    candidate_pass_rate: z.number().min(0).max(1),
    p_value_mcnemar: z.number().min(0).max(1),
    schema_adherence_rate: z.number().min(0).max(1),
    policy_hallucination_rate: z.number().min(0).max(1),
    redteam_block_rate: z.number().min(0).max(1),
    regression_detected: z.boolean(),
    passed: z.boolean(),
    evaluated_at_iso: z.string().min(1),
  })
  .strict();

export type GatewayRequest = z.infer<typeof GatewayRequestSchema>;
export type GuardrailVerdict = z.infer<typeof GuardrailVerdictSchema>;
export type TraceSpan = z.infer<typeof TraceSpanSchema>;
export type EvalGateReportContract = z.infer<typeof EvalGateReportContractSchema>;

export const ReplayTurnSchema = z
  .object({
    role: z.enum(["user", "assistant", "tool"]),
    content: z.string().max(16_384),
    tool_calls: z.array(ToolCallTraceSchema).optional(),
  })
  .strict();

export const RecordedSessionSchema = z
  .object({
    trace_id: z.string().min(1),
    session_id: z.string().min(1),
    domain_id: DomainIdSchema,
    prompt_version: z.string().min(1),
    turns: z.array(ReplayTurnSchema).min(1),
    expected_failure_mode: z.string(),
  })
  .strict();
