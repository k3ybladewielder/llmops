import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  hasValidationErrors,
  transpileToTla,
  validateExecutionTrace,
  validateSpec,
  verifySpec,
  type State,
  type VisualSpecIR,
} from "@ts-model-checker/core";
import { describe, expect, it } from "vitest";
import {
  circuitBreakerFallbackSpec,
  finopsBudgetCacheSpec,
  promptLifecycleEvalGateSpec,
} from "../src/formal/models.js";
import {
  computeCostUsd,
  estimateTokensIn,
  FinOpsBudgetManager,
  selectModelTier,
} from "../src/gateway/model-router.js";
import { ResilienceOrchestrator } from "../src/gateway/resilience.js";

function verifyAndExportModel(spec: VisualSpecIR, modelsDir: string): { status: string; states: number } {
  const issues = validateSpec(spec);
  expect(hasValidationErrors(issues)).toBe(false);

  const result = verifySpec(spec, { maxStates: 50_000, checkDeadlocks: true, checkLiveness: true });
  expect(result.status).toBe("PASSED");
  if (result.status !== "PASSED") {
    throw new Error(`Verification failed for ${spec.moduleName}: ${result.status}`);
  }

  const { tlaFileContent, cfgFileContent } = transpileToTla(spec);
  writeFileSync(resolve(modelsDir, `${spec.moduleName}.formal.json`), JSON.stringify(spec, null, 2));
  writeFileSync(resolve(modelsDir, `${spec.moduleName}.tla`), tlaFileContent);
  writeFileSync(resolve(modelsDir, `${spec.moduleName}.cfg`), cfgFileContent);
  writeFileSync(resolve(modelsDir, `${spec.moduleName}.report.json`), JSON.stringify(result, null, 2));

  return { status: result.status, states: result.statesExplored };
}

describe("Fase 5 — FinOps Router, Resilience & Formal Model Checking", () => {
  it("verifies all 3 formal models with @ts-model-checker/core and generates models/REPORT.md", () => {
    const modelsDir = resolve(process.cwd(), "models");
    mkdirSync(modelsDir, { recursive: true });

    const r1 = verifyAndExportModel(circuitBreakerFallbackSpec, modelsDir);
    const r2 = verifyAndExportModel(finopsBudgetCacheSpec, modelsDir);
    const r3 = verifyAndExportModel(promptLifecycleEvalGateSpec, modelsDir);

    const reportMd = [
      "# Formal Verification Report (`@ts-model-checker/core`)",
      "",
      "| Module | Model | Result | States Explored | Key Invariant / Liveness |",
      "| :--- | :--- | :--- | ---: | :--- |",
      `| \`resilience.ts\` | \`CircuitBreakerFallback\` | **${r1.status}** | ${r1.states} | Zero direct dispatch in OPEN before cooldown; guaranteed termination |`,
      `| \`finops-budget.ts\` | \`FinOpsBudgetCache\` | **${r2.status}** | ${r2.states} | \`budgetRemaining >= 0\`; strict domain isolation |`,
      `| \`prompt-lifecycle.ts\` | \`PromptLifecycleEvalGate\` | **${r3.status}** | ${r3.states} | Production requires EvalGatePassed; Canary regression -> RolledBack |`,
      "",
    ].join("\n");
    writeFileSync(resolve(modelsDir, "REPORT.md"), reportMd, "utf-8");
  });

  it("executes ModelRouter tiering, FinOps budgets, Resilience fallback, and validateExecutionTrace", async () => {
    const simpleTier = selectModelTier({
      request_id: "req-1",
      trace_id: "tr-1",
      session_id: "sess-1",
      domain_id: "merchant_ops",
      actor_id: 1,
      region_id: 0,
      turn_idx: 0,
      prompt_version: "v2_optimized",
      messages: [{ role: "user", content: "Qual o prazo de repasse D+1?" }],
      max_tokens: 256,
    });
    expect(simpleTier).toBe("slm_local");
    expect(computeCostUsd("slm_local", 100, 50)).toBeLessThan(computeCostUsd("frontier", 100, 50));

    const mgr = new FinOpsBudgetManager({ merchant_ops: 100 });
    const leaseRes = mgr.reserve("merchant_ops", 40, "lease-1");
    expect(leaseRes.ok).toBe(true);
    if (!leaseRes.ok) return;
    expect(mgr.getRemaining("merchant_ops")).toBe(60);
    mgr.settle(leaseRes.value, 30);
    expect(mgr.getRemaining("merchant_ops")).toBe(70);
    expect(mgr.reserve("merchant_ops", 80, "lease-too-big").ok).toBe(false);

    // Validate real FinOps trace against formal specification
    const traceStates: State[] = [
      { budgetRemaining: 100, reserved: 0, cacheDomain: 0, requestDomain: 0, crossDomainHit: false },
      { budgetRemaining: 60, reserved: 40, cacheDomain: 0, requestDomain: 0, crossDomainHit: false },
      { budgetRemaining: 70, reserved: 0, cacheDomain: 0, requestDomain: 0, crossDomainHit: false },
    ];
    const traceCheck = validateExecutionTrace(finopsBudgetCacheSpec, traceStates);
    expect(traceCheck.valid).toBe(true);

    // Resilience: primary fails 3 times -> opens circuit -> falls back -> graceful degrade when all fail
    const orch = new ResilienceOrchestrator(["deterministic_mock", "fallback_secondary"], {
      failureThreshold: 3,
      cooldownMs: 30_000,
      halfOpenSuccessTarget: 1,
    });
    const tokens = estimateTokensIn({
      request_id: "req-2",
      trace_id: "tr-2",
      session_id: "sess-2",
      domain_id: "refund_support",
      actor_id: 2,
      region_id: 1,
      turn_idx: 0,
      prompt_version: "v2_optimized",
      messages: [{ role: "user", content: "Status do reembolso" }],
      max_tokens: 256,
    });
    expect(tokens).toBeGreaterThanOrEqual(16);

    const resFallback = await orch.executeWithFallback(
      "mid_tier",
      "Status do reembolso",
      async (providerId) => {
        if (providerId === "deterministic_mock") {
          return { status: 429, providerId, rawText: "", tokensOut: 0 };
        }
        return {
          status: 200,
          providerId,
          rawText: JSON.stringify({ action: "lookup_order", status: "ok" }),
          tokensOut: 40,
        };
      },
      1_000_000,
      true,
    );
    expect(resFallback.outcome).toBe("FALLBACK_SUCCEEDED");
    expect(resFallback.fallbackTriggered).toBe(true);
    expect(resFallback.jsonSchemaValid).toBe(true);

    const resDegraded = await orch.executeWithFallback(
      "mid_tier",
      "Status do reembolso",
      async (providerId) => ({ status: 503, providerId, rawText: "", tokensOut: 0 }),
      1_000_100,
    );
    expect(resDegraded.outcome).toBe("GRACEFUL_DEGRADED");
    expect(resDegraded.jsonSchemaValid).toBe(true);
  });
});
