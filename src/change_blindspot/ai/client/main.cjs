"use strict";
// Protocol: one JSON request on stdin, one JSON response on stdout. Credentials come from the
// environment or from an `ant auth login` profile, as the SDK resolves them. They are never
// part of the request, nor of the response.
const fs = require("node:fs");
const Anthropic = require("@anthropic-ai/sdk");

// Models for which a declined request may be answered by another one, chosen by the API.
const WITH_FALLBACK =
  /^claude-(opus-5(-5)?|sonnet-5-5|fable-5-[12])$/;

function describe(error) {
  // Most specific first.
  if (error instanceof Anthropic.AuthenticationError) return "invalid_credentials";
  if (error instanceof Anthropic.PermissionDeniedError) return "permission_denied";
  if (error instanceof Anthropic.NotFoundError) return "unknown_model";
  if (error instanceof Anthropic.RateLimitError) return "rate_limited";
  if (error instanceof Anthropic.APIConnectionTimeoutError) return "timeout";
  if (error instanceof Anthropic.APIConnectionError) return "network";
  if (error instanceof Anthropic.APIError && error.status) {
    if (error.status === 402 || /credit balance/i.test(error.message)) return "no_credit";
    return error.status >= 500 ? "server" : "rejected_request";
  }
  return /authentication|api.?key|credential/i.test(error.message) ? "no_credentials" : "unexpected";
}

async function main() {
  const request = JSON.parse(fs.readFileSync(0, "utf8"));
  try {
    const client = new Anthropic({ timeout: request.timeout_ms, maxRetries: request.max_retries });
    const fallback = WITH_FALLBACK.test(request.model)
      ? { betas: ["server-side-fallback-2026-07-01"], fallbacks: "default" }
      : {};
    const message = await client.beta.messages.create({
      model: request.model,
      max_tokens: request.max_tokens,
      thinking: { type: "adaptive" },
      output_config: {
        effort: request.effort,
        format: { type: "json_schema", schema: request.schema },
      },
      system: request.system,
      messages: [{ role: "user", content: request.content }],
      ...fallback,
    });
    return {
      stop_reason: message.stop_reason,
      refusal_category: message.stop_details?.category ?? null,
      text: message.content.filter((b) => b.type === "text").map((b) => b.text).join(""),
      model: message.model,
      input_tokens: message.usage.input_tokens,
      output_tokens: message.usage.output_tokens,
    };
  } catch (error) {
    return { error: describe(error), detail: String(error.message).slice(0, 500) };
  }
}

main().then((response) => fs.writeFileSync(1, JSON.stringify(response)));
