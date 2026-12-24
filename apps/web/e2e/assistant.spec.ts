import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const CAMPAIGN = {
  id: "k1",
  client_id: "c1",
  client_name: "Kampong Crumb",
  name: "CNY hampers",
  status: "brief_draft",
  created_by: "ada@agency.example (Ada)",
  created_at: "2026-11-07T12:00:00Z",
  updated_at: "2026-11-07T12:00:00Z",
  brief_text: "Please plan our CNY posts.",
  files: [],
  assets: [],
  draft: {
    campaign_name: null,
    objective: { value: "Sell CNY hampers", sources: [], verified: true },
    audience: null,
    offer: null,
    key_messages: [],
    mandatory: [],
    avoid: [],
    dates: [],
    channels: [],
    languages: ["en"],
    budget: null,
    tone: null,
    open_questions: [{ question: "Who is the audience?", why: "Targeting." }],
  },
  reading: { prompt: "brief.extract@1.0", model: "anthropic/x", cost_usd: 0.02, duration_ms: 9000, unverified: 0 },
  brief: null,
  brief_version: null,
};

async function mockApi(page: Page) {
  const messages: Record<string, unknown>[] = [];
  const sent: Record<string, unknown>[] = [];
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const thread = () => ({ id: "t1", client_id: "c1", messages });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/campaigns/k1") return route.fulfill(json(200, CAMPAIGN));
    if (path === "/api/clients/c1/files") return route.fulfill(json(200, []));
    if (path === "/api/assistant/thread") return route.fulfill(json(200, thread()));
    if (path === "/api/campaigns/k1/gate1/approve") {
      sent.push({ approved: "k1" });
      return route.fulfill(json(200, CAMPAIGN));
    }
    if (path === "/api/settings/providers/dataforseo/key" && req.method() === "PUT") {
      sent.push({ key: req.postDataJSON() as Record<string, unknown> });
      return route.fulfill(json(200, { provider: "dataforseo", source: "console", checked: true, suffix: "ass1" }));
    }
    if (path === "/api/me/higgsfield/call") {
      sent.push(req.postDataJSON() as Record<string, unknown>);
      return route.fulfill(json(200, { text: "Done: your picture is ready.", links: ["https://higgsfield.ai/asset/1"], is_error: false }));
    }
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as { message: string; context: Record<string, unknown> };
      sent.push(body);
      messages.push({ id: `u${messages.length}`, role: "user", text: body.message, tools: [], proposal: null, cost_usd: 0, created_at: "2026-11-07T12:00:00Z" });
      const fill = /fill/i.test(body.message);
      const gate = /gate 1/i.test(body.message);
      const hf = /higgsfield/i.test(body.message);
      const key = /dataforseo/i.test(body.message);
      messages.push({
        id: `a${messages.length}`,
        role: "assistant",
        text: fill ? "I can fill the audience from the brand library." : "Kampong Crumb has one campaign, CNY hampers, with a brief to check.",
        tools: [{ name: "get_brand_library", why: "Reading the brand library", ok: true, summary: "ok" }],
        proposal: key
          ? {
              action: "api_call",
              summary: "Save the DataForSEO login and check it",
              changes: ["PUT /api/settings/providers/dataforseo/key"],
              args: { method: "PUT", path: "/api/settings/providers/dataforseo/key", body: { value: "<ask the person>" }, ask: ["value"] },
              cost_note: "No cost.",
            }
          : hf
          ? {
              action: "higgsfield_call",
              summary: "Make a pineapple tart picture with Nano Banana Pro on your Higgsfield",
              changes: ["generate_image: Pineapple tarts on a cream plate"],
              args: { tool: "generate_image", arguments: { prompt: "Pineapple tarts on a cream plate", model: "nano-banana-pro" } },
              cost_note: "Spends your own Higgsfield credits.",
            }
          : gate
          ? { action: "approve_gate1", summary: "Make the 6 approved posts", changes: ["6 posts, up to US$1.80"], args: { campaign_id: "k1" }, cost_note: "Up to US$1.80." }
          : fill
          ? {
              action: "fill_form",
              summary: "Fill the audience and answer the open question",
              changes: ["Audience: families buying CNY gifts (brand library)"],
              args: { patch: { audience: { value: "Families buying CNY gifts" }, answers: [{ question: "Who is the audience?", answer: "Families buying CNY gifts" }] } },
              cost_note: "No cost.",
            }
          : null,
        cost_usd: 0.01,
        created_at: "2026-11-07T12:00:01Z",
      });
      return route.fulfill(json(200, thread()));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("the assistant sees the open brief, proposes a fill, and applies it on confirm", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByRole("heading", { name: "Goal and audience" })).toBeVisible();
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await expect(drawer.getByText(/I can see this campaign/)).toBeVisible();

  await drawer.getByLabel("Ask the assistant").fill("What is going on with this client?");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText(/one campaign, CNY hampers/)).toBeVisible();
  await expect(drawer.getByText("Reading the brand library")).toBeVisible();
  expect(sent[0]!.context).toMatchObject({ client_id: "c1", campaign_id: "k1", form: { objective: { value: "Sell CNY hampers" } } });

  await drawer.getByLabel("Ask the assistant").fill("Help me fill out this brief");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Fill the form")).toBeVisible();
  await expect(drawer.getByText("Audience: families buying CNY gifts (brand library)")).toBeVisible();
  await expectAccessible(page);
  await expect(page.getByLabel("Audience", { exact: true })).toHaveValue(""); // nothing changes before Apply
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText("Applied")).toBeVisible();
  await expect(page.getByLabel("Audience", { exact: true })).toHaveValue("Families buying CNY gifts");
  await expect(page.getByLabel("Who is the audience?", { exact: true })).toHaveValue("Families buying CNY gifts");
  await expect(page.getByText("2 AI suggestions to check").first()).toBeVisible();

  await drawer.getByRole("button", { name: "Close the assistant" }).click();
  await expect(drawer).toHaveCount(0);
});

test("workflow actions from the assistant call the same API as the screens", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await drawer.getByLabel("Ask the assistant").fill("Approve gate 1 for this campaign");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Approve Gate 1 and make the posts")).toBeVisible();
  await expect(drawer.getByText("Up to US$1.80.")).toBeVisible();
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText("Applied")).toBeVisible();
  expect(sent.at(-1)).toEqual({ approved: "k1" });
});

test("the Fast or Thorough switch is sent with each message and remembered", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  const modes = drawer.getByRole("radiogroup", { name: "How the assistant answers" });
  await expect(modes.getByRole("radio", { name: "Thorough" })).toHaveAttribute("aria-checked", "true");

  await drawer.getByLabel("Ask the assistant").fill("What is going on with this client?");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText(/one campaign, CNY hampers/)).toBeVisible();
  expect(sent[0]).toMatchObject({ mode: "thorough" });

  await modes.getByRole("radio", { name: "Fast" }).click();
  await expect(modes.getByRole("radio", { name: "Fast" })).toHaveAttribute("aria-checked", "true");
  await drawer.getByLabel("Ask the assistant").fill("And now quickly?");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1]).toMatchObject({ mode: "fast" });
  await expectAccessible(page);

  await drawer.getByRole("button", { name: "Close the assistant" }).click();
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  await expect(drawer.getByRole("radio", { name: "Fast" })).toHaveAttribute("aria-checked", "true");
});

test("a Higgsfield call on the person's own account runs only after Apply (ADR-0074)", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await drawer.getByLabel("Ask the assistant").fill("Make the tart picture with Nano Banana Pro on my Higgsfield");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Run on your Higgsfield account")).toBeVisible();
  await expect(drawer.getByText("Spends your own Higgsfield credits.")).toBeVisible();
  expect(sent.some((b) => "tool" in b)).toBe(false); // nothing ran before Apply
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText(/Higgsfield: Done: your picture is ready\./)).toBeVisible();
  await expect(drawer.getByRole("link", { name: "Open the result" })).toHaveAttribute("href", "https://higgsfield.ai/asset/1");
  expect(sent.find((b) => "tool" in b)).toEqual({ tool: "generate_image", arguments: { prompt: "Pineapple tarts on a cream plate", model: "nano-banana-pro" }, confirm: true });
  await expectAccessible(page);
});

test("a change that needs a key asks for it on the card, never in the chat (ADR-0079)", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await drawer.getByLabel("Ask the assistant").fill("Set up DataForSEO for research");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Make this change in Athena")).toBeVisible();
  await expect(drawer.getByText(/never shown to the assistant/)).toBeVisible();
  const apply = drawer.getByRole("button", { name: "Apply" });
  await expect(apply).toBeDisabled(); // nothing to send until the person types the key
  await drawer.getByLabel("Key (as the provider gives it)").fill("me@agency.sg:s3cret-pass");
  await expectAccessible(page);
  const recorded = page.waitForRequest((r) => /\/api\/assistant\/messages\/[^/]+\/outcome$/.test(r.url()));
  await apply.click();
  await expect(drawer.getByText(/PUT \/api\/settings\/providers\/dataforseo\/key done/)).toBeVisible();
  expect(sent.find((b) => "key" in b)).toEqual({ key: { value: "me@agency.sg:s3cret-pass" } });
  // What is recorded (and what the assistant reads next) never holds the key.
  const outcome = (await recorded).postData() ?? "";
  expect(outcome).toContain("done");
  expect(outcome).not.toContain("s3cret");
  expect(JSON.stringify(sent.filter((b) => "message" in b))).not.toContain("s3cret");
});
