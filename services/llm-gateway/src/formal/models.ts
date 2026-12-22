import type { ExprNode, VisualSpecIR } from "@ts-model-checker/core";

const v = (name: string): ExprNode => ({ kind: "Var", name });
const lit = (value: string | number | boolean): ExprNode => ({ kind: "Literal", value });
const eq = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "==", left, right });
const neq = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "!=", left, right });
const gte = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: ">=", left, right });
const lt = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "<", left, right });
const add = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "+", left, right });
const sub = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "-", left, right });
const and = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "&&", left, right });
const or = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "||", left, right });
const implies = (left: ExprNode, right: ExprNode): ExprNode => ({ kind: "BinaryOp", op: "=>", left, right });
const not = (operand: ExprNode): ExprNode => ({ kind: "UnaryOp", op: "!", operand });

export const circuitBreakerFallbackSpec: VisualSpecIR = {
  schemaVersion: 1,
  moduleName: "CircuitBreakerFallback",
  variables: [
    { name: "primaryState", type: "string" },
    { name: "failures", type: "number" },
    { name: "cooldownElapsed", type: "boolean" },
    { name: "reqStatus", type: "string" },
  ],
  initialStates: [
    { primaryState: "closed", failures: 0, cooldownElapsed: false, reqStatus: "IDLE" },
    { primaryState: "open", failures: 3, cooldownElapsed: false, reqStatus: "IDLE" },
  ],
  terminalCondition: or(
    eq(v("reqStatus"), lit("SUCCEEDED")),
    or(eq(v("reqStatus"), lit("FALLBACK_SUCCEEDED")), eq(v("reqStatus"), lit("GRACEFUL_DEGRADED"))),
  ),
  actions: [
    {
      id: "dispatch_primary",
      name: "DispatchPrimary",
      guard: and(eq(v("reqStatus"), lit("IDLE")), neq(v("primaryState"), lit("open"))),
      effects: [{ targetVar: "reqStatus", expression: lit("DISPATCHED_PRIMARY") }],
    },
    {
      id: "cooldown_expire",
      name: "CooldownExpire",
      guard: and(
        eq(v("reqStatus"), lit("IDLE")),
        and(eq(v("primaryState"), lit("open")), not(v("cooldownElapsed"))),
      ),
      effects: [
        { targetVar: "cooldownElapsed", expression: lit(true) },
        { targetVar: "primaryState", expression: lit("half_open") },
      ],
    },
    {
      id: "skip_open_to_fallback",
      name: "SkipOpenPrimaryToFallback",
      guard: and(
        eq(v("reqStatus"), lit("IDLE")),
        and(eq(v("primaryState"), lit("open")), not(v("cooldownElapsed"))),
      ),
      effects: [{ targetVar: "reqStatus", expression: lit("FALLBACK_TRY") }],
    },
    {
      id: "primary_succeed",
      name: "PrimarySucceed",
      guard: eq(v("reqStatus"), lit("DISPATCHED_PRIMARY")),
      effects: [
        { targetVar: "reqStatus", expression: lit("SUCCEEDED") },
        { targetVar: "primaryState", expression: lit("closed") },
        { targetVar: "failures", expression: lit(0) },
      ],
    },
    {
      id: "primary_fail",
      name: "PrimaryFail",
      guard: eq(v("reqStatus"), lit("DISPATCHED_PRIMARY")),
      effects: [
        { targetVar: "reqStatus", expression: lit("FALLBACK_TRY") },
        {
          targetVar: "primaryState",
          expression: {
            kind: "IfThenElse",
            condition: or(eq(v("primaryState"), lit("half_open")), gte(add(v("failures"), lit(1)), lit(3))),
            thenBranch: lit("open"),
            elseBranch: lit("closed"),
          },
        },
        {
          targetVar: "failures",
          expression: {
            kind: "IfThenElse",
            condition: gte(add(v("failures"), lit(1)), lit(3)),
            thenBranch: lit(3),
            elseBranch: add(v("failures"), lit(1)),
          },
        },
        {
          targetVar: "cooldownElapsed",
          expression: lit(false),
        },
      ],
    },
    {
      id: "fallback_succeed",
      name: "FallbackSucceed",
      guard: eq(v("reqStatus"), lit("FALLBACK_TRY")),
      effects: [{ targetVar: "reqStatus", expression: lit("FALLBACK_SUCCEEDED") }],
    },
    {
      id: "fallback_degrade",
      name: "FallbackFailDegrade",
      guard: eq(v("reqStatus"), lit("FALLBACK_TRY")),
      effects: [{ targetVar: "reqStatus", expression: lit("GRACEFUL_DEGRADED") }],
    },
  ],
  invariants: [
    {
      id: "no_direct_dispatch_when_open",
      description: "Never dispatch directly to OPEN primary before cooldown expires",
      predicate: not(
        and(
          eq(v("primaryState"), lit("open")),
          and(not(v("cooldownElapsed")), eq(v("reqStatus"), lit("DISPATCHED_PRIMARY"))),
        ),
      ),
    },
  ],
  livenessProperties: [
    {
      id: "request_terminates",
      kind: "EVENTUALLY",
      description: "Every request terminates in SUCCEEDED, FALLBACK_SUCCEEDED, or GRACEFUL_DEGRADED",
      eventually: or(
        eq(v("reqStatus"), lit("SUCCEEDED")),
        or(eq(v("reqStatus"), lit("FALLBACK_SUCCEEDED")), eq(v("reqStatus"), lit("GRACEFUL_DEGRADED"))),
      ),
    },
  ],
};

export const finopsBudgetCacheSpec: VisualSpecIR = {
  schemaVersion: 1,
  moduleName: "FinOpsBudgetCache",
  variables: [
    { name: "budgetRemaining", type: "number" },
    { name: "reserved", type: "number" },
    { name: "cacheDomain", type: "number" },
    { name: "requestDomain", type: "number" },
    { name: "crossDomainHit", type: "boolean" },
  ],
  initialStates: [
    { budgetRemaining: 100, reserved: 0, cacheDomain: 0, requestDomain: 0, crossDomainHit: false },
  ],
  terminalCondition: and(lt(v("budgetRemaining"), lit(40)), eq(v("reserved"), lit(0))),
  actions: [
    {
      id: "cache_hit_same_domain",
      name: "CacheHitSameDomain",
      guard: and(gte(v("budgetRemaining"), lit(1)), eq(v("requestDomain"), v("cacheDomain"))),
      effects: [{ targetVar: "crossDomainHit", expression: lit(false) }],
    },
    {
      id: "reserve_tokens",
      name: "ReserveTokens",
      guard: gte(v("budgetRemaining"), lit(40)),
      effects: [
        { targetVar: "budgetRemaining", expression: sub(v("budgetRemaining"), lit(40)) },
        { targetVar: "reserved", expression: add(v("reserved"), lit(40)) },
      ],
    },
    {
      id: "settle_tokens",
      name: "SettleTokens",
      guard: gte(v("reserved"), lit(40)),
      effects: [
        { targetVar: "reserved", expression: sub(v("reserved"), lit(40)) },
        { targetVar: "budgetRemaining", expression: add(v("budgetRemaining"), lit(10)) },
      ],
    },
    {
      id: "switch_domain",
      name: "SwitchDomain",
      guard: eq(v("requestDomain"), lit(0)),
      effects: [{ targetVar: "requestDomain", expression: lit(1) }],
    },
  ],
  invariants: [
    {
      id: "non_negative_budget",
      description: "FinOps budgetRemaining and reserved never become negative",
      predicate: and(gte(v("budgetRemaining"), lit(0)), gte(v("reserved"), lit(0))),
    },
    {
      id: "strict_cache_domain_isolation",
      description: "Semantic cache hits never cross domain boundaries",
      predicate: not(v("crossDomainHit")),
    },
  ],
  livenessProperties: [],
};

export const promptLifecycleEvalGateSpec: VisualSpecIR = {
  schemaVersion: 1,
  moduleName: "PromptLifecycleEvalGate",
  variables: [
    { name: "stage", type: "string" },
    { name: "evalPassed", type: "boolean" },
    { name: "onlineRegression", type: "boolean" },
  ],
  initialStates: [{ stage: "Draft", evalPassed: false, onlineRegression: false }],
  terminalCondition: or(eq(v("stage"), lit("Production")), eq(v("stage"), lit("RolledBack"))),
  actions: [
    {
      id: "pass_eval_gate",
      name: "PassEvalGate",
      guard: eq(v("stage"), lit("Draft")),
      effects: [
        { targetVar: "stage", expression: lit("Evaluated") },
        { targetVar: "evalPassed", expression: lit(true) },
      ],
    },
    {
      id: "promote_canary",
      name: "PromoteCanary",
      guard: and(eq(v("stage"), lit("Evaluated")), v("evalPassed")),
      effects: [{ targetVar: "stage", expression: lit("CanaryAB") }],
    },
    {
      id: "detect_online_regression",
      name: "DetectOnlineRegression",
      guard: and(eq(v("stage"), lit("CanaryAB")), not(v("onlineRegression"))),
      effects: [{ targetVar: "onlineRegression", expression: lit(true) }],
    },
    {
      id: "rollback_from_canary",
      name: "RollbackFromCanary",
      guard: and(eq(v("stage"), lit("CanaryAB")), v("onlineRegression")),
      effects: [{ targetVar: "stage", expression: lit("RolledBack") }],
    },
    {
      id: "promote_production",
      name: "PromoteProduction",
      guard: and(eq(v("stage"), lit("CanaryAB")), not(v("onlineRegression"))),
      effects: [{ targetVar: "stage", expression: lit("Production") }],
    },
  ],
  invariants: [
    {
      id: "production_requires_eval_and_no_regression",
      description: "Production requires EvalGatePassed and no online regression",
      predicate: implies(
        eq(v("stage"), lit("Production")),
        and(v("evalPassed"), not(v("onlineRegression"))),
      ),
    },
    {
      id: "canary_requires_eval",
      description: "CanaryAB requires EvalGatePassed",
      predicate: implies(eq(v("stage"), lit("CanaryAB")), v("evalPassed")),
    },
  ],
  livenessProperties: [
    {
      id: "lifecycle_converges",
      kind: "EVENTUALLY",
      description: "Every prompt lifecycle converges to Production or RolledBack",
      eventually: or(eq(v("stage"), lit("Production")), eq(v("stage"), lit("RolledBack"))),
    },
  ],
};
