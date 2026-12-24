import { describe, expect, it } from "vitest";

import { ApiError, createApi } from "./client";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };

function fakeFetch(status: number, body?: unknown) {
  const calls: Request[] = [];
  const impl = async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push(new Request(input, init));
    return new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
  };
  return { impl: impl as typeof fetch, calls };
}

describe("api client", () => {
  it("returns null from me() when signed out", async () => {
    const { impl } = fakeFetch(401, { detail: "Not signed in." });
    expect(await createApi("http://x", impl).me()).toBeNull();
  });

  it("signs in, sends cookies and validates the response", async () => {
    const { impl, calls } = fakeFetch(200, ME);
    const me = await createApi("http://x", impl).signIn("ada@agency.example", "pw");
    expect(me.username).toBe("ada@agency.example");
    expect(calls[0]?.url).toBe("http://x/api/auth/login");
    expect(calls[0]?.credentials).toBe("include");
  });

  it("turns a lockout into a readable error", async () => {
    const { impl } = fakeFetch(429, { detail: "locked" });
    await expect(createApi("http://x", impl).signIn("ada@agency.example", "pw")).rejects.toMatchObject({
      status: 429,
      message: expect.stringContaining("15 minutes"),
    });
  });

  it("explains an edge gateway error instead of showing its HTML", async () => {
    const { impl } = fakeFetch(504);
    await expect(createApi("http://x", impl).signIn("ada@agency.example", "pw")).rejects.toMatchObject({
      status: 504,
      message: expect.stringContaining("cannot reach its server"),
    });
  });

  it("shows the server's own words for settings errors", async () => {
    const { impl } = fakeFetch(409, { detail: "This key is set in DigitalOcean, which always wins. Change it there." });
    await expect(createApi("http://x", impl).setProviderKey("openai", "sk-123456789")).rejects.toMatchObject({
      status: 409,
      message: expect.stringContaining("DigitalOcean"),
    });
  });

  it("rejects a response that does not match the schema", async () => {
    const { impl } = fakeFetch(200, { ...ME, role: "owner" });
    await expect(createApi("http://x", impl).signIn("ada@agency.example", "pw")).rejects.not.toBeInstanceOf(ApiError);
  });

  it("reads the switches and shows a new webhook secret once, from the create answer", async () => {
    const status = { webhooks_enabled: false, public_api_enabled: false, can_store_secrets: true, events: [{ name: "asset.ready", help: "x" }], scopes: [{ name: "runs:read", help: "y" }] };
    const a = fakeFetch(200, status);
    expect((await createApi("http://x", a.impl).integrations()).webhooks_enabled).toBe(false);
    expect(a.calls[0]?.url).toBe("http://x/api/settings/integrations");
    const created = {
      id: "6f1c1a52-5c0d-4a6c-9d57-0d7d8a3a9a11", workspace_id: "6f1c1a52-5c0d-4a6c-9d57-0d7d8a3a9a12", workspace_name: "Kampong Crumb", url: "https://x.test/h", label: "CRM",
      events: [], active: true, secret_suffix: "abcd", created_by: "ada@agency.example (Ada)", created_at: "2026-11-09T00:00:00Z", secret: "whsec_abcd",
    };
    const b = fakeFetch(201, created);
    const made = await createApi("http://x", b.impl).createWebhookEndpoint({ workspace_id: created.workspace_id, url: created.url, label: "CRM", events: [] });
    expect(made.secret).toBe("whsec_abcd");
  });

  it("carries the server's reason when a webhook address is refused", async () => {
    const { impl } = fakeFetch(422, { detail: "Athena will not post to that address: x." });
    await expect(createApi("http://x", impl).createWebhookEndpoint({ workspace_id: "w", url: "http://127.0.0.1", label: "", events: [] })).rejects.toMatchObject({
      status: 422,
      message: expect.stringContaining("will not post to that address"),
    });
  });
});
