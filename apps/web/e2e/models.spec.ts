import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const opt = (provider: string, model: string, label: string, pin: number, pout: number, available: boolean, caps = ["text", "structured", "vision"]) => ({
  ref: `${provider}/${model}`, provider, label, family: provider === "anthropic" ? "claude" : provider === "google_ai" ? "gemini" : "gpt",
  usd_per_mtok_in: pin, usd_per_mtok_out: pout, checked: "2026-11-07", capabilities: caps, available,
  reasoning: caps.includes("text") ? ["low", "medium", "high"] : [],
});
const CATALOGUE = [
  opt("anthropic", "claude-sonnet-5-5", "Claude Sonnet 5.5", 2, 10, true),
  opt("anthropic", "claude-opus-5-5", "Claude Opus 5.5", 4, 20, true),
  opt("openai", "gpt-6.1-sol", "GPT-6.1 Sol", 2, 10, false),
  opt("openai_codex", "gpt-6-astra", "GPT-6 Astra (ChatGPT plan)", 0, 0, true),
  opt("google_ai", "gemini-3-pro-image", "Nano Banana Pro", 2, 120, true, ["image_generation"]),
];
const task = (t: string, label: string, primary: string, reasoning: string | null = null) => ({
  task: t, label, description: `${label} work.`, needs: ["structured", "text"], primary, fallbacks: [], reasoning, source: "default",
});

async function mockApi(page: Page) {
  const saved: Record<string, unknown>[] = [];
  const state = {
    catalogue: CATALOGUE,
    tasks: [
      task("T1", "Planning and concepts", "anthropic/claude-opus-5-5"),
      task("T2", "Writing and structured output", "anthropic/claude-sonnet-5-5"),
      task("CHAT", "Assistant: Thorough", "openai_codex/gpt-6-astra", "high"),
      { ...task("IMAGE", "Image generation", "google_ai/gemini-3-pro-image"), needs: ["image_generation"] },
    ],
    current: null as null | { id: number; saved_by: string; created_at: string; note: string | null },
    history: [] as { id: number; saved_by: string; created_at: string; note: string | null }[],
    evaluated: false,
  };
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/settings/providers") return route.fulfill(json(200, []));
    if (path === "/api/settings/web-search") return route.fulfill(json(200, { order: "free_first", source: "default", has_key: false }));
    if (path === "/api/settings/models" && req.method() === "GET") return route.fulfill(json(200, state));
    if (path === "/api/settings/models" && req.method() === "PUT") {
      const routes = (req.postDataJSON() as { routes: Record<string, { primary: string; fallbacks: string[]; reasoning: string | null }> }).routes;
      saved.push(routes);
      for (const [k, v] of Object.entries(routes)) {
        const t = state.tasks.find((x) => x.task === k)!;
        Object.assign(t, { primary: v.primary, fallbacks: v.fallbacks, reasoning: v.reasoning, source: "saved" });
      }
      const v = { id: state.history.length + 1, saved_by: "ada@agency.example (Ada)", created_at: "2026-11-07T13:00:00Z", note: null };
      state.current = v;
      state.history = [v, ...state.history];
      return route.fulfill(json(200, state));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return saved;
}

test("staff choose a model per task type and save it as a version", async ({ page }) => {
  await mockApi(page);
  await page.goto("/settings/");
  await expect(page.getByRole("heading", { name: "Models" })).toBeVisible();
  const writing = page.locator("#T2-primary");
  await expect(writing).toHaveValue("anthropic/claude-sonnet-5-5");
  await expect(page.locator('#T2-primary option[value="openai/gpt-6.1-sol"]')).toBeDisabled(); // no OpenAI key
  await expect(page.locator('#T2-primary option[value="openai_codex/gpt-6-astra"]')).toHaveText(/ChatGPT plan, no extra cost/);
  await expect(page.getByRole("button", { name: "No changes" })).toBeDisabled();

  await writing.selectOption("openai_codex/gpt-6-astra");
  await page.locator("#T2-fallback").selectOption("anthropic/claude-sonnet-5-5");
  await page.getByRole("button", { name: "Save 1 change" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  await expect(page.getByText("In use")).toBeVisible();
  await expect(writing).toHaveValue("openai_codex/gpt-6-astra");

  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("the assistant row takes a reasoning level; image models offer none", async ({ page }) => {
  const saved = await mockApi(page);
  await page.goto("/settings/");
  const reasoning = page.locator("#CHAT-reasoning");
  await expect(reasoning).toHaveValue("high");
  await expect(page.locator("#IMAGE-reasoning")).toHaveCount(0);
  await reasoning.selectOption("low");
  await page.getByRole("button", { name: "Save 1 change" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  expect(saved[0]).toEqual({ CHAT: { primary: "openai_codex/gpt-6-astra", fallbacks: [], reasoning: "low" } });
  await expect(reasoning).toHaveValue("low");
});
