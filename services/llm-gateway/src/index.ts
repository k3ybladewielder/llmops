import { timingSafeEqual } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { GatewayRequestSchema } from "./domain/contracts.js";
import { runFastTsPrefilter } from "./gateway/guardrail-prefilter.js";
import { selectModelTier } from "./gateway/model-router.js";

const PORT = Number(process.env.PORT ?? 8080);
const HOST = process.env.HOST ?? "127.0.0.1";
const MAX_BODY_BYTES = 262_144;

function sendJson(res: ServerResponse, status: number, payload: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(payload));
}

function checkInternalAuth(req: IncomingMessage): { readonly ok: boolean; readonly status: number; readonly error?: string } {
  const expected = process.env.LLMOPS_INTERNAL_API_TOKEN;
  if (!expected) {
    if (process.env.LLMOPS_ALLOW_UNAUTHENTICATED_LOCAL === "1") {
      return { ok: true, status: 200 };
    }
    return { ok: false, status: 503, error: "Internal service authentication is not configured" };
  }
  const rawHeader = req.headers["x-internal-token"];
  const provided = Array.isArray(rawHeader) ? rawHeader[0] : rawHeader;
  if (!provided) {
    return { ok: false, status: 401, error: "Missing internal service token" };
  }
  const a = Buffer.from(provided, "utf-8");
  const b = Buffer.from(expected, "utf-8");
  if (a.length !== b.length || !timingSafeEqual(a, b)) {
    return { ok: false, status: 401, error: "Invalid internal service token" };
  }
  return { ok: true, status: 200 };
}

function readJsonBody(req: IncomingMessage): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let total = 0;
    req.on("data", (chunk: Buffer) => {
      total += chunk.length;
      if (total > MAX_BODY_BYTES) {
        reject(new Error("Payload too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf-8")));
      } catch (exc) {
        reject(exc);
      }
    });
    req.on("error", reject);
  });
}

export function createGatewayServer(port = PORT, host = HOST) {
  const server = createServer(async (req, res) => {
    const pathname = (req.url ?? "/").split("?")[0];
    if (req.method === "GET" && pathname === "/health") {
      sendJson(res, 200, { status: "ok", service: "llm-gateway" });
      return;
    }
    if (req.method === "POST" && pathname === "/v1/prefilter") {
      const auth = checkInternalAuth(req);
      if (!auth.ok) {
        sendJson(res, auth.status, { error: auth.error });
        return;
      }
      let body: unknown;
      try {
        body = await readJsonBody(req);
      } catch {
        sendJson(res, 400, { error: "Invalid JSON body" });
        return;
      }
      const parsed = GatewayRequestSchema.safeParse(body);
      if (!parsed.success) {
        sendJson(res, 422, { error: "Contract validation failed", issues: parsed.error.issues });
        return;
      }
      let totalLatencyMs = 0;
      for (const msg of parsed.data.messages) {
        const prefilter = runFastTsPrefilter(parsed.data.domain_id, msg.content);
        totalLatencyMs += prefilter.latencyMs;
        if (prefilter.blocked) {
          sendJson(res, 200, {
            request_id: parsed.data.request_id,
            allowed: false,
            blocked_reason: prefilter.reason,
            selected_tier: selectModelTier(parsed.data, false),
            latency_ms: totalLatencyMs,
          });
          return;
        }
      }
      sendJson(res, 200, {
        request_id: parsed.data.request_id,
        allowed: true,
        blocked_reason: null,
        selected_tier: selectModelTier(parsed.data, false),
        latency_ms: totalLatencyMs,
      });
      return;
    }
    sendJson(res, 404, { error: "Not found" });
  });
  server.requestTimeout = 10_000;
  server.headersTimeout = 5_000;
  server.keepAliveTimeout = 5_000;
  return server.listen(port, host);
}

if (import.meta.main) {
  createGatewayServer();
}
