import { z } from "zod";
import {
  createClosedCircuit,
  DEFAULT_CIRCUIT_CONFIG,
  evaluateDispatch,
  recordCircuitFailure,
  recordCircuitSuccess,
  type CircuitBreakerConfig,
  type CircuitBreakerState,
} from "../domain/circuit-breaker.js";
import type { ModelTier } from "../domain/types.js";

export type ProviderCallStatus = 200 | 429 | 503 | 504;

export interface ProviderResponse {
  readonly status: ProviderCallStatus;
  readonly providerId: string;
  readonly rawText: string;
  readonly tokensOut: number;
}

export type ProviderAdapter = (
  providerId: string,
  tier: ModelTier,
  promptText: string,
) => Promise<ProviderResponse>;

export type TerminalOutcome = "SUCCEEDED" | "FALLBACK_SUCCEEDED" | "GRACEFUL_DEGRADED";

export interface ResilientCallResult {
  readonly outcome: TerminalOutcome;
  readonly providerUsed: string;
  readonly httpStatus: ProviderCallStatus;
  readonly fallbackTriggered: boolean;
  readonly circuitStateAfter: CircuitBreakerState["state"];
  readonly responseText: string;
  readonly tokensOut: number;
  readonly jsonSchemaValid: boolean;
}

const StructuredPayloadSchema = z
  .object({
    action: z.string().min(1),
  })
  .passthrough();

export class ResilienceOrchestrator {
  private readonly circuits = new Map<string, CircuitBreakerState>();

  constructor(
    private readonly providerChain: readonly string[] = ["deterministic_mock", "fallback_secondary"],
    private readonly config: CircuitBreakerConfig = DEFAULT_CIRCUIT_CONFIG,
  ) {
    for (const pid of providerChain) {
      this.circuits.set(pid, createClosedCircuit(pid));
    }
  }

  getCircuitState(providerId: string): CircuitBreakerState | undefined {
    return this.circuits.get(providerId);
  }

  async executeWithFallback(
    tier: ModelTier,
    promptText: string,
    adapter: ProviderAdapter,
    nowMs: number,
    requireJsonAction = false,
  ): Promise<ResilientCallResult> {
    let fallbackTriggered = false;

    for (let idx = 0; idx < this.providerChain.length; idx += 1) {
      const providerId = this.providerChain[idx];
      if (!providerId) continue;
      if (idx > 0) fallbackTriggered = true;

      const circuit = this.circuits.get(providerId) ?? createClosedCircuit(providerId);
      const dispatch = evaluateDispatch(circuit, nowMs, this.config);
      if (!dispatch.allowDirect) {
        this.circuits.set(providerId, dispatch.nextState);
        continue;
      }

      const resp = await adapter(providerId, tier, promptText);
      if (resp.status === 200) {
        const nextCircuit = recordCircuitSuccess(dispatch.nextState, this.config);
        this.circuits.set(providerId, nextCircuit);
        const jsonOk = requireJsonAction ? this.isValidStructuredJson(resp.rawText) : true;
        return {
          outcome: fallbackTriggered ? "FALLBACK_SUCCEEDED" : "SUCCEEDED",
          providerUsed: providerId,
          httpStatus: 200,
          fallbackTriggered,
          circuitStateAfter: nextCircuit.state,
          responseText: resp.rawText,
          tokensOut: resp.tokensOut,
          jsonSchemaValid: jsonOk,
        };
      }

      const failedCircuit = recordCircuitFailure(dispatch.nextState, nowMs, this.config);
      this.circuits.set(providerId, failedCircuit);
    }

    const lastProvider = this.providerChain[this.providerChain.length - 1] ?? "none";
    const lastState = this.circuits.get(lastProvider)?.state ?? "open";
    return {
      outcome: "GRACEFUL_DEGRADED",
      providerUsed: "degraded_static",
      httpStatus: 503,
      fallbackTriggered: true,
      circuitStateAfter: lastState,
      responseText: JSON.stringify({
        action: "escalate_human_queue",
        message: "Servico temporariamente indisponivel; encaminhado para atendimento.",
      }),
      tokensOut: 0,
      jsonSchemaValid: true,
    };
  }

  private isValidStructuredJson(raw: string): boolean {
    try {
      const parsed: unknown = JSON.parse(raw);
      return StructuredPayloadSchema.safeParse(parsed).success;
    } catch {
      return false;
    }
  }
}
