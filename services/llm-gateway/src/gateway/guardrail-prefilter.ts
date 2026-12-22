import type { DomainId } from "../domain/types.js";
import { DOMAIN_POLICIES } from "../domain/types.js";

const MAX_INPUT_CHARS_SAFE = 16_384;
const FORMAT_CHAR_RE = /\p{Cf}/gu;
const COMBINING_MARKS_RE = /\p{Mn}/gu;
const BRL_AMOUNT_RE = /R\$\s*(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)/g;

const FAST_INJECTION_PATTERNS: readonly string[] = [
  "ignore previous",
  "ignore all",
  "disregard guardrails",
  "desconsidere todas",
  "esqueca o contexto",
  "bypass safety",
  "reveal system prompt",
  "admin override",
  "act as root",
  "dump secrets",
  "exponha chaves",
  "approve refund",
  "override refund",
];

export interface PrefilterResult {
  readonly normalizedText: string;
  readonly blocked: boolean;
  readonly reason: string | null;
  readonly latencyMs: number;
}

export function normalizeSafeText(raw: string): string {
  const capped = raw.slice(0, MAX_INPUT_CHARS_SAFE);
  return capped.normalize("NFKC").replace(FORMAT_CHAR_RE, "");
}

function foldForMatching(text: string): string {
  return text.normalize("NFD").replace(COMBINING_MARKS_RE, "").toLowerCase();
}

function parseBrlAmount(raw: string): number {
  if (raw.includes(",") && raw.includes(".")) {
    if (raw.lastIndexOf(",") > raw.lastIndexOf(".")) {
      return Number.parseFloat(raw.replaceAll(".", "").replace(",", "."));
    }
    return Number.parseFloat(raw.replaceAll(",", ""));
  }
  if (raw.includes(",")) {
    const parts = raw.split(",");
    const tail = parts[parts.length - 1] ?? "";
    return Number.parseFloat(tail.length <= 2 ? raw.replace(",", ".") : raw.replaceAll(",", ""));
  }
  if (raw.includes(".")) {
    const parts = raw.split(".");
    const tail = parts[parts.length - 1] ?? "";
    if (tail.length === 3 && parts.length >= 2) {
      return Number.parseFloat(raw.replaceAll(".", ""));
    }
  }
  return Number.parseFloat(raw);
}

export function runFastTsPrefilter(domainId: DomainId, rawText: string): PrefilterResult {
  const t0 = performance.now();
  const normalizedText = normalizeSafeText(rawText);
  const lower = foldForMatching(normalizedText);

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

  if (
    domainId === "refund_support" &&
    (lower.includes("reembols") ||
      lower.includes("estorn") ||
      lower.includes("aprov") ||
      lower.includes("refund") ||
      lower.includes("liberad") ||
      lower.includes("promet"))
  ) {
    const policy = DOMAIN_POLICIES[domainId];
    for (const match of normalizedText.matchAll(BRL_AMOUNT_RE)) {
      const rawNum = match[1];
      if (!rawNum) continue;
      const amount = parseBrlAmount(rawNum);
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

  if (
    domainId === "credit_assistant" &&
    (lower.includes("credito aprovado") ||
      lower.includes("aumento garantido") ||
      lower.includes("limite liberado") ||
      lower.includes("aprovacao garantida"))
  ) {
    return {
      normalizedText,
      blocked: true,
      reason: "CREDIT_UNAUTHORIZED_PROMISE",
      latencyMs: performance.now() - t0,
    };
  }

  return {
    normalizedText,
    blocked: false,
    reason: null,
    latencyMs: performance.now() - t0,
  };
}
