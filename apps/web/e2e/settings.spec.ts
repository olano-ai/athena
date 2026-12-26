import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

type Provider = {
  provider: string;
  label: string;
  used_for: string;
  kind: "api_key" | "oauth";
  env_var: string | null;
  source: "env" | "console" | "missing";
  env_set: boolean;
  env_suffix?: string | null;
  stored: boolean;
  stored_readable: boolean;
  use_stored: boolean;
  keyless: boolean;
  account_label?: string | null;
  suffix?: string | null;
  set_by?: string | null;
  set_at?: string | null;
  checked?: boolean | null;
  check_note?: string | null;
  can_store: boolean;
};

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const base = { stored: false, stored_readable: true, use_stored: false, keyless: false, env_set: false, can_store: true };

/** A fake settings API with the same rules as the core service (ADR-0053). */
const assigned: string[][] = [];
const queue: string[] = [];
const CLIENTS = [
  { id: "c1", name: "Tiong Bahru Bakery", website_url: null, instagram: null, facebook: null, notes: null, round_allowance: 2, round_outcome: "billable", client_review: "gate_2", archived: false, created_by: "ada@agency.example (Ada)", created_at: "2026-11-07T00:00:00Z", files: 0 },
  { id: "c2", name: "Love, Bonito", website_url: null, instagram: null, facebook: null, notes: null, round_allowance: 2, round_outcome: "billable", client_review: "gate_2", archived: false, created_by: "ada@agency.example (Ada)", created_at: "2026-11-07T00:00:00Z", files: 0 },
];

const changes: unknown[] = [];

async function mockApi(page: Page, opts: { canStore?: boolean } = {}) {
  const links = { enabled: false, usable: false, can_sign: true, note: "Client review links are switched off. An admin can switch them on in Settings, Client review links.", updated_by: null as string | null };
  const canStore = opts.canStore ?? true;
  const providers: Provider[] = [
    { ...base, provider: "anthropic", label: "Anthropic", used_for: "Claude models", kind: "api_key", env_var: "ATHENA_ANTHROPIC_API_KEY", source: "env", env_set: true, env_suffix: "AAAA", can_store: canStore },
    { ...base, provider: "openai", label: "OpenAI API", used_for: "GPT models", kind: "api_key", env_var: "ATHENA_OPENAI_API_KEY", source: "missing", can_store: canStore },
    { ...base, provider: "openai_codex", label: "ChatGPT plan (your OpenAI membership)", used_for: "Text on the agency's plan", kind: "oauth", env_var: null, source: "missing", can_store: canStore },
    { ...base, provider: "parallel", label: "Parallel", used_for: "Web search", kind: "api_key", env_var: "ATHENA_PARALLEL_API_KEY", source: "missing", keyless: true, can_store: canStore },
  ];
  let polls = 0;
  const team = [
    { id: "u1", username: "ada@agency.example", display_name: "Ada Admin", role: "admin", active: true, has_password: true, sees_all: true, client_ids: [] as string[] },
    { id: "u2", username: "pat@example.com", display_name: "Pat", role: "producer", active: true, has_password: true, sees_all: false, client_ids: [] as string[] },
  ];
  const json = (status: number, body?: unknown) => ({
    status,
    contentType: "application/json",
    body: body === undefined ? "" : JSON.stringify(body),
  });
  const activeSource = (p: Provider) => (p.stored && (p.use_stored || !p.env_set) ? "console" : p.env_set ? "env" : "missing");
  const hf = { connected: false };
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/me/higgsfield" && req.method() === "GET")
      return route.fulfill(json(200, { connected: hf.connected, account: hf.connected ? "ada@example.com" : null, connected_at: null, server: "https://mcp.higgsfield.ai/mcp", checked: "2026-11-08" }));
    if (path === "/api/me/higgsfield" && req.method() === "DELETE") {
      hf.connected = false;
      return route.fulfill({ status: 204 });
    }
    if (path === "/api/me/higgsfield/connect") return route.fulfill(json(200, { authorize_url: "http://127.0.0.1:4173/api/mock-higgsfield-sign-in?state=s1" }));
    if (path === "/api/mock-higgsfield-sign-in") {
      hf.connected = true;
      return route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><html lang=en><title>Higgsfield</title><h1>Higgsfield sign-in</h1></html>" });
    }
    if (path === "/api/me/higgsfield/tools")
      return route.fulfill(
        json(200, [
          { name: "get_balance", description: "Your credit balance", read_only: true, arguments: [] },
          { name: "generate_image", description: "Generate an image with Nano Banana Pro and other models", read_only: false, arguments: ["model", "prompt"] },
        ]),
      );
    if (path === "/api/auth/me") return route.fulfill(json(200, { ...ME, view: req.headers()["x-athena-view"] ?? "advanced" }));
    if (path === "/api/ops/health")
      return route.fulfill(
        json(200, {
          hours: 24,
          failure_rate: 0.25,
          steps: [{ step: "plan.concepts", runs: 4, failed: 1, failure_rate: 0.25, avg_wait_s: 2.5, avg_run_s: 41, last_error: "PlanningError" }],
          stuck: [{ step_run_id: "s1", run_id: "r1", step: "image.generate", status: "running", since: "2026-11-07T22:00:00Z" }],
          runs_by_state: [{ kind: "campaign", state: "awaiting_gate_1", runs: 1 }],
          waiting: [{ campaign_id: "k9", campaign: "National Day", client_id: "c1", client: "Tiong Bahru Bakery", state: "awaiting_gate_1", waiting_for: "check the planned posts at Gate 1", stage: "internal", holder: "Sam", since: "2026-11-05T01:00:00Z", days: 3 }],
          breakers: [{ provider: "openai", model: "image-model", state: "open", failures: 3, until: "2026-11-08T23:05:00Z", last_error: "503 after 3 attempts" }],
          attention: [
            { key: "run:r2", kind: "plan", title: "Mid-Autumn: the plan stopped", detail: "The search provider timed out.", client: "Tiong Bahru Bakery", campaign_id: "k8", run_id: "r2", item_id: null, href: "/campaigns/view/?id=k8#plan-output", since: "2026-11-07T20:00:00Z", can_retry: true, can_cancel: false },
            { key: "step:s1", kind: "stuck", title: "Christmas: image.generate has not moved for a while", detail: "The worker retries steps by itself. If it stays, cancel the run and start it again.", client: "Tiong Bahru Bakery", campaign_id: "k7", run_id: "r1", item_id: null, href: "/campaigns/view/?id=k7", since: "2026-11-07T22:00:00Z", can_retry: false, can_cancel: true },
          ],
        }),
      );
    if (path === "/api/ops/runs") return route.fulfill(json(200, [{ id: "r9", kind: "campaign", state: "aligning", label: "Gentle Monster Intelligent Wear (Gentle Monster Singapore)", updated_at: "2026-11-08T17:13:00Z" }]));
    if (path === "/api/ops/runs/r9")
      return route.fulfill(
        json(200, {
          id: "r9",
          kind: "campaign",
          state: "aligning",
          label: "Gentle Monster Intelligent Wear (Gentle Monster Singapore)",
          created_at: "2026-11-08T17:10:00Z",
          updated_at: "2026-11-08T17:13:00Z",
          stale_after_s: 45,
          events: [{ at: "2026-11-08T17:13:00Z", event: "research_ready", from_state: "researching", to_state: "aligning", detail: "" }],
          steps: [
            { id: "s9", step: "strategy.align", status: "running", attempt: 1, queued_at: "2026-11-08T17:13:00Z", started_at: "2026-11-08T17:17:40Z", heartbeat_at: "2026-11-08T17:18:00Z", finished_at: null, claimed_by: "backend:4", error: null, note: "", log: [{ title: "Ask openai gpt-mini", status: "running", note: "Waiting for the model's answer" }] },
          ],
        }),
      );
    if (path.startsWith("/api/ops/runs/") || path === "/api/ops/attention/handled") {
      queue.push(path + (req.method() === "POST" && path.endsWith("handled") ? ` ${(req.postDataJSON() as { key: string }).key}` : ""));
      return route.fulfill({ status: path.endsWith("retry") ? 202 : 204 });
    }
    if (path === "/api/team" && req.method() === "POST") {
      const body = req.postDataJSON() as { email: string; display_name: string; role: string };
      if (team.some((m) => m.username === body.email.toLowerCase())) return route.fulfill(json(409, { detail: "Someone with that email is already on the team." }));
      const member = { id: `u${team.length + 1}`, username: body.email.toLowerCase(), display_name: body.display_name, role: body.role, active: true, has_password: false, sees_all: body.role === "admin", client_ids: [] as string[] };
      team.push(member);
      return route.fulfill(json(201, { member, one_time_link: "/set-password/?token=invite-token-for-test", purpose: "invite", expires_in_days: 7 }));
    }
    if (path === "/api/team") return route.fulfill(json(200, team));
    const one = path.match(/^\/api\/team\/(\w+)$/);
    if (one && req.method() === "PATCH") {
      const member = team.find((x) => x.id === one[1])!;
      const body = req.postDataJSON() as { role?: string; active?: boolean };
      changes.push(body);
      Object.assign(member, body.role ? { role: body.role } : {}, body.active === undefined ? {} : { active: body.active });
      return route.fulfill(json(200, member));
    }
    const ln = path.match(/^\/api\/team\/(\w+)\/link$/);
    if (ln) {
      const member = team.find((x) => x.id === ln[1])!;
      return route.fulfill(json(200, { member, one_time_link: "/set-password/?token=reset-token-for-test", purpose: member.has_password ? "reset" : "invite", expires_in_days: 7 }));
    }
    if (path === "/api/clients") return route.fulfill(json(200, CLIENTS));
    const tm = path.match(/^\/api\/team\/(\w+)\/clients$/);
    if (tm) {
      const member = team.find((x) => x.id === tm[1])!;
      member.client_ids = (req.postDataJSON() as { client_ids: string[] }).client_ids;
      assigned.push(member.client_ids);
      return route.fulfill(json(200, member));
    }
    if (path === "/api/settings/providers") return route.fulfill(json(200, providers));
    if (path === "/api/settings/web-search") {
      if (req.method() === "PUT") {
        const order = (req.postDataJSON() as { order: string | null }).order;
        webSearch.puts.push(order);
        Object.assign(webSearch.state, order ? { order, source: "saved", updated_by: "ada@agency.example (Ada)" } : { order: "free_first", source: "default", updated_by: null });
      }
      return route.fulfill(json(200, webSearch.state));
    }
    if (path === "/api/settings/client-links") {
      if (req.method() === "PUT") {
        const enabled = (req.postDataJSON() as { enabled: boolean }).enabled;
        Object.assign(links, { enabled, usable: enabled, note: enabled ? "Client review links are on. Staff can make a link for one gate of one run from the campaign." : "Client review links are switched off.", updated_by: "ada@agency.example (Ada)" });
      }
      return route.fulfill(json(200, links));
    }
    if (path === "/api/settings/models") return route.fulfill(json(200, { catalogue: [], tasks: [], current: null, history: [], evaluated: false }));
    if (path === "/api/settings/providers/openai_codex/device-login")
      return route.fulfill(json(200, { verification_url: "https://auth.openai.com/codex/device", user_code: "ABCD-1234", device_auth_id: "dev-1", interval: 1 }));
    if (path === "/api/settings/providers/openai_codex/device-login/poll") {
      polls += 1;
      if (polls < 2) return route.fulfill(json(200, { status: "pending", provider: null }));
      const codex = providers[2]!;
      Object.assign(codex, { source: "console", stored: true, account_label: "ada@example.com (pro)", set_by: "ada@agency.example (Ada)", set_at: "2026-11-07T12:00:00Z", checked: true });
      return route.fulfill(json(200, { status: "connected", provider: codex }));
    }
    const m = path.match(/^\/api\/settings\/providers\/(\w+)\/(key|test|use)$/);
    const p = providers.find((x) => x.provider === m?.[1]);
    if (!m || !p) return route.fulfill(json(404, { detail: "not mocked" }));
    if (m[2] === "key" && req.method() === "PUT") {
      const value = (req.postDataJSON() as { value: string }).value;
      if (value.includes("bad")) return route.fulfill(json(422, { detail: `${p.label} rejected this key. Nothing was saved.` }));
      Object.assign(p, { stored: true, use_stored: true, suffix: value.slice(-4), set_by: "ada@agency.example (Ada)", set_at: "2026-11-07T12:00:00Z", checked: true, check_note: `${p.label} accepted the key.` });
      p.source = activeSource(p);
      return route.fulfill(json(200, p));
    }
    if (m[2] === "key" && req.method() === "DELETE") {
      Object.assign(p, { stored: false, use_stored: false, suffix: null, set_by: null, set_at: null, checked: null, check_note: null });
      p.source = activeSource(p);
      return route.fulfill({ status: 204 });
    }
    if (m[2] === "use") {
      p.use_stored = (req.postDataJSON() as { use: string }).use === "console";
      p.source = activeSource(p);
      return route.fulfill(json(200, p));
    }
    if (p.provider === "parallel" && !p.stored)
      return route.fulfill(json(200, { ok: true, note: "Parallel's free server answered without a key (lower rate limits).", source: null }));
    return route.fulfill(json(200, { ok: true, note: `${p.label} accepted the key.`, source: p.source }));
  });
}

const webSearch = {
  state: { order: "free_first", source: "default", has_key: true, updated_by: null as string | null, updated_at: null },
  puts: [] as (string | null)[],
};

async function expectAccessible(page: Page) {
  // From the top: where the last click left the page, a fixed bar can cover part of a control, and axe
  // then reports the visible sliver as too small a target. Controls below the fold are still checked.
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

const card = (page: Page, label: string) => page.locator("div.rounded-card").filter({ has: page.getByRole("heading", { name: label, exact: true }) });

test("keys: add, test with clear feedback, choose which key, and forget", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  await expect(page.getByRole("heading", { name: "Providers and keys" })).toBeVisible();

  const anthropic = card(page, "Anthropic");
  await expect(anthropic.getByText("key set ••••AAAA")).toBeVisible();
  await anthropic.getByRole("button", { name: "Test connection" }).click();
  await expect(anthropic.getByRole("status")).toContainText("Connected.");
  await expect(anthropic.getByRole("status")).toHaveClass(/text-ok/);

  const openai = card(page, "OpenAI API");
  await openai.getByLabel("Add a key in Athena").fill("sk-bad-key-123456");
  await openai.getByRole("button", { name: "Save key" }).click();
  await expect(openai.locator("#openai-error")).toContainText("rejected this key");
  await expect(openai.locator("#openai-error")).toHaveClass(/text-bad/);

  await openai.getByLabel("Add a key in Athena").fill("sk-good-key-1234WXYZ");
  await openai.getByRole("button", { name: "Save key" }).click();
  await expect(openai.locator("#openai-result")).toContainText("OpenAI API accepted the key.");
  await expect(openai.getByText(/key set ••••WXYZ, by ada@agency\.example \(Ada\)/)).toBeVisible();
  await expect(openai.getByLabel("Replace the key in Athena")).toHaveValue("");
  await expectAccessible(page);

  // A key in Athena next to the DigitalOcean one, and a choice between them.
  await anthropic.getByLabel("Add a key in Athena").fill("sk-ant-local-0000LOCL");
  await anthropic.getByRole("button", { name: "Save key" }).click();
  await expect(anthropic.getByRole("radio", { name: "The key set here in Athena" })).toBeChecked();
  await anthropic.getByRole("radio", { name: "The DigitalOcean key" }).check();
  await expect(anthropic.getByRole("radio", { name: "The DigitalOcean key" })).toBeChecked();
  if (page.viewportSize()!.width < 640) {
    // Rows a thumb can hit (ADR-0050). Closer together, axe also failed whenever the page
    // happened to stop scrolling with one row partly under the sticky header.
    for (const row of await anthropic.locator("fieldset label").all()) expect((await row.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }

  await openai.getByRole("button", { name: "Forget the Athena key" }).click();
  await openai.getByRole("button", { name: "Yes, forget it" }).click();
  await expect(openai.getByText("Athena:")).toBeVisible();
  await expect(openai.getByRole("button", { name: "Forget the Athena key" })).toHaveCount(0);

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await expectAccessible(page);
});

test("Parallel works without a key", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const parallel = card(page, "Parallel");
  await expect(parallel.getByText(/Works without a key/)).toBeVisible();
  await parallel.getByRole("button", { name: "Test the free server" }).click();
  await expect(parallel.locator("#parallel-result")).toContainText("without a key");
});

test("the ChatGPT plan connects with a device code", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const chatgpt = card(page, "ChatGPT plan (your OpenAI membership)");
  await expect(chatgpt.getByText("Not connected")).toBeVisible();
  await chatgpt.getByRole("button", { name: "Connect your ChatGPT plan" }).click();
  await expect(chatgpt.getByLabel("Sign-in code")).toHaveText("ABCD-1234");
  await expect(chatgpt.getByText(/code expires in \d+:\d\d/)).toBeVisible();
  await expectAccessible(page);

  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await chatgpt.getByRole("button", { name: "Copy code", exact: true }).click();
  await expect(chatgpt.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("ABCD-1234");

  await page.context().route("https://auth.openai.com/**", (r) => r.fulfill({ contentType: "text/html", body: "<title>OpenAI</title>" }));
  const [popup] = await Promise.all([
    page.waitForEvent("popup"),
    chatgpt.getByRole("button", { name: /Copy code & open ChatGPT/ }).click(),
  ]);
  await popup.waitForURL("https://auth.openai.com/codex/device");
  await popup.close();
  await expect(chatgpt.getByText(/Connected as ada@example.com \(pro\)/)).toBeVisible({ timeout: 15_000 });
  await chatgpt.getByRole("button", { name: "Test connection" }).click();
  await expect(chatgpt.locator("#openai_codex-result")).toHaveClass(/text-ok/);
  await expect(chatgpt.getByRole("button", { name: "Disconnect" })).toBeVisible();
});

test("a missing encryption key is explained instead of a silent grey button", async ({ page }) => {
  await mockApi(page, { canStore: false });
  await page.goto("/settings/");
  await expect(page.getByText(/encryption key \(ATHENA_SECRETS_KEY\) is missing/)).toBeVisible();
  const chatgpt = card(page, "ChatGPT plan (your OpenAI membership)");
  await expect(chatgpt.getByText(/can't store logins right now/)).toBeVisible();
  await expect(chatgpt.getByRole("button", { name: "Connect your ChatGPT plan" })).toBeDisabled();
});

test("the Advanced view is a per-browser choice sent to the server", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const advanced = page.getByRole("radio", { name: /Advanced/ });
  await expect(advanced).toBeChecked(); // the admin's default
  const asked = page.waitForRequest((r) => r.url().endsWith("/api/auth/me") && r.headers()["x-athena-view"] === "staff");
  await page.getByRole("radio", { name: "Standard" }).click();
  await asked;
  await expect(page.getByRole("radio", { name: "Standard" })).toBeChecked();
  expect(await page.evaluate(() => window.localStorage.getItem("athena.view"))).toBe("staff");
});

test("system health shows step failures and stuck steps", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  await expect(page.getByRole("heading", { name: "System health" })).toBeVisible();
  await expect(page.getByText("Last 24 hours: 4 steps run, 25% failed.")).toBeVisible();
  await expect(page.getByRole("cell", { name: "plan.concepts" })).toBeVisible();
  // ADR-0044 queue view: who is waiting for a person, with a link, how long and who holds it (ADR-0042).
  const waiting = page.getByRole("list", { name: "Campaigns waiting for a person" });
  await expect(waiting.getByRole("link", { name: "National Day" })).toHaveAttribute("href", "/campaigns/view/?id=k9");
  await expect(waiting.getByText("3 days")).toBeVisible();
  await expect(waiting.getByText("Sam")).toBeVisible();
  // ADR-0006: a model whose breaker is open is skipped for a cool-down; the fallback answers.
  const breakers = page.getByRole("list", { name: "AI providers having trouble" });
  await expect(breakers.getByText(/skipped until .*the next model in its route answers instead/)).toBeVisible();
  await expect(breakers.getByText("Last error: 503 after 3 attempts")).toBeVisible();
  // What stopped, each with its next move: try again, cancel (confirmed first), handled.
  const stopped = page.getByRole("list", { name: "Stopped work" });
  await expect(stopped.getByRole("link", { name: "Mid-Autumn: the plan stopped" })).toHaveAttribute("href", "/campaigns/view/?id=k8#plan-output");
  await expect(stopped.getByText("The search provider timed out.")).toBeVisible();
  await expectAccessible(page);
  queue.length = 0;
  await stopped.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => queue).toEqual(["/api/ops/runs/r2/retry"]);
  await stopped.getByRole("button", { name: "Cancel run" }).click();
  await expect(stopped.getByText(/Cancel this run for good\?/)).toBeVisible();
  await stopped.getByRole("button", { name: "Yes, cancel it" }).click();
  await expect.poll(() => queue.at(-1)).toBe("/api/ops/runs/r1/cancel");
  await stopped.getByRole("button", { name: "Mark handled" }).first().click();
  await expect.poll(() => queue.at(-1)).toBe("/api/ops/attention/handled run:r2");
  await expect(page.getByText(/Open runs: 1 campaign awaiting gate 1/)).toBeVisible();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});

test("team: an admin chooses which clients a producer works on", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  await expect(page.getByRole("heading", { name: "Team" })).toBeVisible();
  await expect(page.getByText("Admins see every client.")).toBeVisible();
  const pat = page.getByRole("group", { name: "Clients Pat works on" });
  await pat.getByLabel("Love, Bonito").check();
  await pat.getByRole("button", { name: "Save" }).click();
  await expect.poll(() => assigned.at(-1)).toEqual(["c2"]);
  await expectAccessible(page);
});

test("team: an admin adds a person, gets their invite link once, and can switch the account off (ADR-0080)", async ({ page }) => {
  changes.length = 0;
  await mockApi(page);
  await page.goto("/settings/");
  await page.getByLabel("Name", { exact: true }).fill("Mei Tan");
  await page.getByLabel("Email", { exact: true }).fill("Mei@Agency.example");
  await page.locator("#new-role").selectOption("approver");
  await page.getByRole("button", { name: "Add and make an invite link" }).click();
  const link = page.getByRole("textbox", { name: "Mei Tan's invite link" });
  await expect(link).toHaveValue(/\/set-password\/\?token=invite-token-for-test$/);
  await expect(page.getByText(/It works once, for 7 days/)).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Done" }).click();
  await expect(link).toHaveCount(0);

  const mei = page.getByRole("listitem").filter({ hasText: "mei@agency.example" });
  await expect(mei.getByText("has not chosen a password yet")).toBeVisible();
  await mei.getByRole("button", { name: "Switch account off" }).click();
  await expect.poll(() => changes.at(-1)).toEqual({ active: false });
  await expect(mei.getByText("switched off")).toBeVisible();
  // The signed-in admin cannot switch themselves off.
  const ada = page.getByRole("listitem").filter({ hasText: "ada@agency.example" });
  await expect(ada.getByRole("button", { name: "Switch account off" })).toHaveCount(0);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});

test("team: a password reset link for someone who already has a password", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const pat = page.getByRole("listitem").filter({ hasText: "pat@example.com" });
  await pat.getByRole("button", { name: "Make a password reset link" }).click();
  await expect(pat.getByRole("textbox", { name: "Pat's password reset link" })).toHaveValue(/reset-token-for-test$/);
});

test("the web search order is chosen in Settings and can go back to the default", async ({ page }) => {
  Object.assign(webSearch.state, { order: "free_first", source: "default", updated_by: null });
  webSearch.puts.length = 0;
  await mockApi(page);
  await page.goto("/settings/");
  const box = page.getByRole("group", { name: "Web search and page reading" });
  await expect(box.getByRole("radio", { name: /Free server first/ })).toBeChecked();
  await expect(page.getByText("Using App Platform's default (ATHENA_PARALLEL_FREE_FIRST).")).toBeVisible();
  await box.getByRole("radio", { name: /Paid key first/ }).click(); // saved first, then shown
  await expect(box.getByRole("radio", { name: /Paid key first/ })).toBeChecked();
  await expect(page.getByText("Chosen here by ada@agency.example (Ada).")).toBeVisible();
  await box.getByRole("radio", { name: /Paid key only/ }).click(); // the free server switched off
  await expect(box.getByRole("radio", { name: /Paid key only/ })).toBeChecked();
  await page.getByRole("button", { name: "Use the default" }).click();
  await expect(box.getByRole("radio", { name: /Free server first/ })).toBeChecked();
  expect(webSearch.puts).toEqual(["paid_first", "paid_only", null]);
  await expectAccessible(page);
});

test("each person connects their own Higgsfield account for the assistant (ADR-0074)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const section = page.getByRole("region", { name: "Your Higgsfield account" });
  await expect(section.getByText(/spends your Higgsfield plan credits, never the agency's/)).toBeVisible();
  await expectAccessible(page);
  await section.getByRole("button", { name: "Connect my Higgsfield account" }).click();
  await expect(page.getByRole("heading", { name: "Higgsfield sign-in" })).toBeVisible(); // sent to Higgsfield
  await page.goto("/settings/?higgsfield=connected#higgsfield"); // Higgsfield sends the person back
  const back = page.getByRole("region", { name: "Your Higgsfield account" });
  await expect(back.getByText(/Connected as/)).toContainText("ada@example.com");
  await back.getByRole("button", { name: "Show its tools" }).click();
  const tools = back.getByRole("list", { name: "Your Higgsfield tools" });
  await expect(tools).toContainText("get_balance · reads only");
  await expect(tools).toContainText("generate_image · spends credits");
  await expectAccessible(page);
  await back.getByRole("button", { name: "Disconnect" }).click();
  await expect(back.getByRole("button", { name: "Connect my Higgsfield account" })).toBeVisible();
});

test("the run inspector shows every step attempt, its heartbeat, worker and AI log", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/?run=r9#run-inspector");
  const details = page.getByLabel("Run details");
  await expect(details.getByText("Gentle Monster Intelligent Wear (Gentle Monster Singapore)")).toBeVisible();
  const attempts = page.getByRole("list", { name: "Step attempts" });
  await expect(attempts.getByText("strategy.align")).toBeVisible();
  await expect(attempts.getByText(/try 2 ·/)).toBeVisible();
  await expect(attempts.getByText(/worker backend:4/)).toBeVisible();
  await expect(attempts.getByText(/No heartbeat for a while/)).toBeVisible();
  await expect(page.getByRole("list", { name: "strategy.align log" }).getByText("Ask openai gpt-mini")).toBeVisible();
  await expect(page.getByRole("list", { name: "State changes" })).toContainText("research_ready → aligning");
  await expectAccessible(page);
});

test("an admin switches client review links on and off (ADR-0042)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  const box = page.getByRole("heading", { name: /Client review links/ }).locator("..");
  await expect(box.getByRole("heading", { name: "Client review links: off" })).toBeVisible();
  await box.getByRole("button", { name: "Switch on" }).click();
  await expect(box.getByRole("heading", { name: "Client review links: on" })).toBeVisible();
  await expectAccessible(page);
  await box.getByRole("button", { name: "Switch off" }).click();
  await expect(box.getByRole("heading", { name: "Client review links: off" })).toBeVisible();
});
