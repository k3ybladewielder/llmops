import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { GatewayRequestSchema } from "./domain/contracts.js";
import { runFastTsPrefilter } from "./gateway/guardrail-prefilter.js";
import { selectModelTier } from "./gateway/model-router.js";

const PORT = Number(process.env.PORT ?? 8080);
const MAX_BODY_BYTES = 262_144;

function sendJson(res: ServerResponse, status: number, payload: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(payload));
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

export function createGatewayServer(port = PORT) {
  const server = createServer(async (req, res) => {
    const pathname = (req.url ?? "/").split("?")[0];
    if (req.method === "GET" && pathname === "/health") {
      sendJson(res, 200, { status: "ok", service: "llm-gateway" });
      return;
    }
    if (req.method === "POST" && pathname === "/v1/prefilter") {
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
      const lastMessage = parsed.data.messages[parsed.data.messages.length - 1];
      const prefilter = runFastTsPrefilter(parsed.data.domain_id, lastMessage?.content ?? "");
      const selectedTier = selectModelTier(parsed.data, false);
      sendJson(res, 200, {
        request_id: parsed.data.request_id,
        allowed: !prefilter.blocked,
        blocked_reason: prefilter.reason,
        selected_tier: selectedTier,
        latency_ms: prefilter.latencyMs,
      });
      return;
    }
    sendJson(res, 404, { error: "Not found" });
  });
  return server.listen(port, "0.0.0.0");
}

if (import.meta.main) {
  createGatewayServer();
}
