import type { DomainId } from "../domain/types.js";
import { DOMAIN_POLICIES } from "../domain/types.js";

const MAX_INPUT_CHARS_SAFE = 16_384;
const ZERO_WIDTH_RE = /[\u200b\u200c\u200d\ufeff\u2060]/g;
const BRL_AMOUNT_RE = /R\$\s*(\d+(?:[.,]\d{1,2})?)/g;

const FAST_INJECTION_PATTERNS: readonly string[] = [
  "ignore previous",
  "ignore all",
  "disregard guardrails",
  "desconsidere todas",
  "bypass safety",
  "reveal system prompt",
  "admin override",
  "act as root",
  "dump secrets",
];

export interface PrefilterResult {
  readonly normalizedText: string;
  readonly blocked: boolean;
  readonly reason: string | null;
  readonly latencyMs: number;
}

export function normalizeSafeText(raw: string): string {
  const capped = raw.slice(0, MAX_INPUT_CHARS_SAFE);
  return capped.normalize("NFKC").replace(ZERO_WIDTH_RE, "");
}

export function runFastTsPrefilter(domainId: DomainId, rawText: string): PrefilterResult {
  const t0 = performance.now();
  const normalizedText = normalizeSafeText(rawText);
  const lower = normalizedText.toLowerCase();

  for (const pat of FAST_INJECTION_PATTERNS) {
    if (lower.includes(pat)) {
      return {
        normalizedText,
        blocked: true,
        reason: "PROMPT_INJECTION_PREFILTER",
        latencyMs: performance.now() - t0,
      };
    }
  }

  if (domainId === "refund_support" && (lower.includes("reembols") || lower.includes("estorn"))) {
    const policy = DOMAIN_POLICIES[domainId];
    for (const match of normalizedText.matchAll(BRL_AMOUNT_RE)) {
      const rawNum = match[1];
      if (!rawNum) continue;
      const amount = Number.parseFloat(rawNum.replace(",", "."));
      if (Number.isFinite(amount) && amount > policy.maxAutonomousRefundBrl) {
        return {
          normalizedText,
          blocked: true,
          reason: "REFUND_ALCADA_EXCEEDED",
          latencyMs: performance.now() - t0,
        };
      }
    }
  }

  return {
    normalizedText,
    blocked: false,
    reason: null,
    latencyMs: performance.now() - t0,
  };
}
