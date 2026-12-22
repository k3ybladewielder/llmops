import { err, ok, type Result } from "./result.js";
import type { DomainId } from "./types.js";

const BUDGET_LEASE_BRAND: unique symbol = Symbol("BUDGET_LEASE_BRAND");

export interface TokenBudgetState {
  readonly domainId: DomainId;
  readonly dailyLimitTokens: number;
  readonly remainingTokens: number;
  readonly reservedTokens: number;
}

export interface AuthorizedBudgetLease {
  readonly [BUDGET_LEASE_BRAND]: "AuthorizedBudgetLease";
  readonly leaseId: string;
  readonly domainId: DomainId;
  readonly reservedTokens: number;
}

export type BudgetError = {
  readonly code: "INVALID_RESERVATION" | "BUDGET_EXHAUSTED";
  readonly message: string;
};

export function createBudgetState(domainId: DomainId, dailyLimitTokens: number): TokenBudgetState {
  const safeLimit = Math.max(0, Math.floor(dailyLimitTokens));
  return {
    domainId,
    dailyLimitTokens: safeLimit,
    remainingTokens: safeLimit,
    reservedTokens: 0,
  };
}

/**
 * Pure atomic reservation: prevents remainingTokens from ever becoming negative.
 */
export function reserveTokens(
  state: TokenBudgetState,
  requestedTokens: number,
  leaseId: string,
): Result<{ readonly nextState: TokenBudgetState; readonly lease: AuthorizedBudgetLease }, BudgetError> {
  if (!Number.isInteger(requestedTokens) || requestedTokens <= 0) {
    return err({
      code: "INVALID_RESERVATION",
      message: "requestedTokens must be a positive integer",
    });
  }
  if (state.remainingTokens < requestedTokens) {
    return err({
      code: "BUDGET_EXHAUSTED",
      message: `Insufficient FinOps budget for domain '${state.domainId}': remaining=${state.remainingTokens}, requested=${requestedTokens}`,
    });
  }
  const nextState: TokenBudgetState = {
    domainId: state.domainId,
    dailyLimitTokens: state.dailyLimitTokens,
    remainingTokens: state.remainingTokens - requestedTokens,
    reservedTokens: state.reservedTokens + requestedTokens,
  };
  const lease: AuthorizedBudgetLease = {
    [BUDGET_LEASE_BRAND]: "AuthorizedBudgetLease",
    leaseId,
    domainId: state.domainId,
    reservedTokens: requestedTokens,
  };
  return ok({ nextState, lease });
}

/**
 * Reconciles actual token usage against a lease, refunding unused tokens or clamping extra usage safely.
 */
export function settleTokens(
  state: TokenBudgetState,
  lease: AuthorizedBudgetLease,
  actualTokensUsed: number,
): TokenBudgetState {
  const safeActual = Number.isFinite(actualTokensUsed)
    ? Math.max(0, Math.floor(actualTokensUsed))
    : lease.reservedTokens;
  const releasedReserved = Math.max(0, state.reservedTokens - lease.reservedTokens);
  const delta = lease.reservedTokens - safeActual;
  const rawRemaining = state.remainingTokens + delta;
  const clampedRemaining = Math.min(state.dailyLimitTokens, Math.max(0, rawRemaining));

  return {
    domainId: state.domainId,
    dailyLimitTokens: state.dailyLimitTokens,
    remainingTokens: clampedRemaining,
    reservedTokens: releasedReserved,
  };
}
