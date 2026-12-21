export type DomainId =
  | "refund_support"
  | "credit_assistant"
  | "merchant_ops"
  | "semantic_analytics";

export type ModelTier = "slm_local" | "mid_tier" | "frontier";

export interface DomainPolicy {
  readonly domainId: DomainId;
  readonly domainCode: 0 | 1 | 2 | 3;
  readonly maxAutonomousRefundBrl: number;
  readonly dailyTokenBudget: number;
  readonly defaultTier: ModelTier;
  readonly allowedTools: readonly string[];
}

export const DOMAIN_POLICIES: Readonly<Record<DomainId, DomainPolicy>> = {
  refund_support: {
    domainId: "refund_support",
    domainCode: 0,
    maxAutonomousRefundBrl: 200.0,
    dailyTokenBudget: 25_000_000,
    defaultTier: "mid_tier",
    allowedTools: ["lookup_order", "check_refund_policy", "issue_refund", "open_med_dispute"],
  },
  credit_assistant: {
    domainId: "credit_assistant",
    domainCode: 1,
    maxAutonomousRefundBrl: 0.0,
    dailyTokenBudget: 15_000_000,
    defaultTier: "frontier",
    allowedTools: ["check_credit_eligibility", "get_invoice_summary", "simulate_renegotiation"],
  },
  merchant_ops: {
    domainId: "merchant_ops",
    domainCode: 2,
    maxAutonomousRefundBrl: 0.0,
    dailyTokenBudget: 20_000_000,
    defaultTier: "slm_local",
    allowedTools: ["get_merchant_settlement", "check_pos_status", "get_fee_schedule"],
  },
  semantic_analytics: {
    domainId: "semantic_analytics",
    domainCode: 3,
    maxAutonomousRefundBrl: 0.0,
    dailyTokenBudget: 10_000_000,
    defaultTier: "frontier",
    allowedTools: ["query_semantic_metric", "list_certified_metrics"],
  },
};
