import type { GatewayRequest } from "../domain/contracts.js";
import {
  createBudgetState,
  reserveTokens,
  settleTokens,
  type AuthorizedBudgetLease,
  type BudgetError,
  type TokenBudgetState,
} from "../domain/finops-budget.js";
import { err, ok, type Result } from "../domain/result.js";
import { DOMAIN_POLICIES, type DomainId, type ModelTier } from "../domain/types.js";

export interface TierCostProfile {
  readonly costPer1kUsd: number;
  readonly baseTtftMs: number;
  readonly tpotMs: number;
}

export const TIER_PROFILES: Readonly<Record<ModelTier, TierCostProfile>> = {
  slm_local: { costPer1kUsd: 0.00015, baseTtftMs: 18.0, tpotMs: 0.9 },
  mid_tier: { costPer1kUsd: 0.0012, baseTtftMs: 55.0, tpotMs: 1.6 },
  frontier: { costPer1kUsd: 0.0085, baseTtftMs: 160.0, tpotMs: 2.8 },
};

export function selectModelTier(req: GatewayRequest, allowTierOverride = false): ModelTier {
  if (allowTierOverride && req.requested_tier && req.requested_tier !== "auto") {
    return req.requested_tier;
  }
  const policy = DOMAIN_POLICIES[req.domain_id];
  const lastMsg = req.messages[req.messages.length - 1]?.content ?? "";
  const isSimpleSingleTurn =
    req.turn_idx === 0 &&
    lastMsg.length < 120 &&
    (req.tools_declared === undefined || req.tools_declared.length === 0);

  if (isSimpleSingleTurn && (req.domain_id === "merchant_ops" || req.domain_id === "refund_support")) {
    return "slm_local";
  }
  return policy.defaultTier;
}

export function estimateTokensIn(req: GatewayRequest): number {
  const totalChars = req.messages.reduce((acc, m) => acc + m.content.length, 0);
  return Math.max(16, Math.ceil(totalChars / 4));
}

export function computeCostUsd(tier: ModelTier, tokensIn: number, tokensOut: number): number {
  const rate = TIER_PROFILES[tier].costPer1kUsd;
  return Number((((tokensIn + tokensOut) / 1000) * rate).toFixed(6));
}

export class FinOpsBudgetManager {
  private readonly budgets = new Map<DomainId, TokenBudgetState>();
  private readonly settledLeases = new Set<string>();

  constructor(customLimits?: Partial<Record<DomainId, number>>) {
    for (const domainId of Object.keys(DOMAIN_POLICIES) as DomainId[]) {
      const limit = customLimits?.[domainId] ?? DOMAIN_POLICIES[domainId].dailyTokenBudget;
      this.budgets.set(domainId, createBudgetState(domainId, limit));
    }
  }

  getRemaining(domainId: DomainId): number {
    return this.budgets.get(domainId)?.remainingTokens ?? 0;
  }

  reserve(
    domainId: DomainId,
    estimatedTokens: number,
    leaseId: string,
  ): Result<AuthorizedBudgetLease, BudgetError> {
    const current = this.budgets.get(domainId);
    if (!current) {
      return err({ code: "INVALID_RESERVATION", message: `Unknown domain ${domainId}` });
    }
    const res = reserveTokens(current, estimatedTokens, leaseId);
    if (!res.ok) return res;
    this.budgets.set(domainId, res.value.nextState);
    return ok(res.value.lease);
  }

  settle(lease: AuthorizedBudgetLease, actualTokensUsed: number): void {
    if (this.settledLeases.has(lease.leaseId)) return;
    const current = this.budgets.get(lease.domainId);
    if (!current) return;
    this.settledLeases.add(lease.leaseId);
    this.budgets.set(lease.domainId, settleTokens(current, lease, actualTokensUsed));
  }
}
