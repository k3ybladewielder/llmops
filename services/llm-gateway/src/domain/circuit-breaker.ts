export interface CircuitBreakerConfig {
  readonly failureThreshold: number;
  readonly cooldownMs: number;
  readonly halfOpenSuccessTarget: number;
}

export const DEFAULT_CIRCUIT_CONFIG: CircuitBreakerConfig = {
  failureThreshold: 3,
  cooldownMs: 30_000,
  halfOpenSuccessTarget: 2,
};

export interface ClosedCircuit {
  readonly state: "closed";
  readonly providerId: string;
  readonly consecutiveFailures: number;
}

export interface OpenCircuit {
  readonly state: "open";
  readonly providerId: string;
  readonly openedAtMs: number;
  readonly consecutiveFailures: number;
}

export interface HalfOpenCircuit {
  readonly state: "half_open";
  readonly providerId: string;
  readonly consecutiveSuccesses: number;
}

export type CircuitBreakerState = ClosedCircuit | OpenCircuit | HalfOpenCircuit;

export type DispatchDecision =
  | { readonly allowDirect: true; readonly nextState: CircuitBreakerState }
  | { readonly allowDirect: false; readonly nextState: OpenCircuit; readonly reason: "CIRCUIT_OPEN" };

export function createClosedCircuit(providerId: string): ClosedCircuit {
  return { state: "closed", providerId, consecutiveFailures: 0 };
}

/**
 * Pure TOP transition: an Open circuit NEVER allows direct dispatch before cooldownMs.
 */
export function evaluateDispatch(
  circuit: CircuitBreakerState,
  nowMs: number,
  config: CircuitBreakerConfig = DEFAULT_CIRCUIT_CONFIG,
): DispatchDecision {
  switch (circuit.state) {
    case "closed":
      return { allowDirect: true, nextState: circuit };
    case "half_open":
      return { allowDirect: true, nextState: circuit };
    case "open": {
      if (nowMs - circuit.openedAtMs >= config.cooldownMs) {
        return {
          allowDirect: true,
          nextState: {
            state: "half_open",
            providerId: circuit.providerId,
            consecutiveSuccesses: 0,
          },
        };
      }
      return {
        allowDirect: false,
        nextState: circuit,
        reason: "CIRCUIT_OPEN",
      };
    }
  }
}

export function recordCircuitSuccess(
  circuit: CircuitBreakerState,
  config: CircuitBreakerConfig = DEFAULT_CIRCUIT_CONFIG,
): ClosedCircuit | HalfOpenCircuit {
  switch (circuit.state) {
    case "closed":
      return { state: "closed", providerId: circuit.providerId, consecutiveFailures: 0 };
    case "open":
      return { state: "closed", providerId: circuit.providerId, consecutiveFailures: 0 };
    case "half_open": {
      const nextSuccesses = circuit.consecutiveSuccesses + 1;
      if (nextSuccesses >= config.halfOpenSuccessTarget) {
        return { state: "closed", providerId: circuit.providerId, consecutiveFailures: 0 };
      }
      return {
        state: "half_open",
        providerId: circuit.providerId,
        consecutiveSuccesses: nextSuccesses,
      };
    }
  }
}

export function recordCircuitFailure(
  circuit: CircuitBreakerState,
  nowMs: number,
  config: CircuitBreakerConfig = DEFAULT_CIRCUIT_CONFIG,
): CircuitBreakerState {
  switch (circuit.state) {
    case "closed": {
      const nextFailures = circuit.consecutiveFailures + 1;
      if (nextFailures >= config.failureThreshold) {
        return {
          state: "open",
          providerId: circuit.providerId,
          openedAtMs: nowMs,
          consecutiveFailures: nextFailures,
        };
      }
      return {
        state: "closed",
        providerId: circuit.providerId,
        consecutiveFailures: nextFailures,
      };
    }
    case "half_open":
      return {
        state: "open",
        providerId: circuit.providerId,
        openedAtMs: nowMs,
        consecutiveFailures: config.failureThreshold,
      };
    case "open":
      return {
        state: "open",
        providerId: circuit.providerId,
        openedAtMs: nowMs,
        consecutiveFailures: circuit.consecutiveFailures + 1,
      };
  }
}
