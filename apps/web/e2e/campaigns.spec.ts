import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const CLIENT = {
  id: "c1",
  name: "Kampong Crumb",
  website_url: "https://kampongcrumb.example",
  instagram: "@kampongcrumb",
  facebook: null,
  notes: null,
  round_allowance: 2,
  round_outcome: "billable",
  archived: false,
  created_by: "ada@agency.example (Ada)",
  created_at: "2026-11-07T12:00:00Z",
  files: 1,
};
const FILE = {
  id: "f1",
  filename: "CNY plans.eml",
  kind: "email",
  mime: "message/rfc822",
  size: 2048,
  purpose: "brief",
  refs: ["Email"],
  preview: "Hi team! We want to push the pineapple tart hamper, $58.",
  rights_attested: false,
  shows_people: null,
  uploaded_by: "ada@agency.example (Ada)",
  created_at: "2026-11-07T12:00:00Z",
};
const src = (quote: string) => [{ file: "CNY plans.eml", ref: "Email", quote }];
const DRAFT = {
  campaign_name: { value: "Chinese New Year hampers", sources: src("Chinese New Year"), verified: true },
  objective: null,
  audience: { value: "Families buying gifts", sources: [], verified: false },
  offer: { value: "Pineapple tart hamper, $58", sources: src("pineapple tart hamper, $58"), verified: true },
  key_messages: [{ value: "Handmade in Singapore", sources: src("handmade in our Tiong Bahru kitchen"), verified: true }],
  mandatory: [],
  avoid: [],
  dates: [{ label: "First post", date: "2027-01-06", sources: src("first post on 6 January"), verified: true }],
  channels: [{ channel: "instagram_feed", detail: null, sources: src("on Instagram"), verified: true }],
  languages: ["en", "zh"],
  budget: null,
  tone: null,
  open_questions: [
    { question: "What is the media budget?", why: "We cannot plan boosted posts without it." },
    { question: "Should posts also go on Facebook?", why: "Formats depend on the channels." },
  ],
};

const photos = [] as Record<string, unknown>[];
const deleted: string[] = [];
const cancelled: string[] = [];
let tidyAction = "";

async function mockApi(page: Page) {
  let campaign: Record<string, unknown> | null = null;
  const json = (status: number, body?: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/clients/c1") return route.fulfill(json(200, CLIENT));
    if (path === "/api/clients/c1/files") return route.fulfill(json(200, [FILE, ...photos]));
    const fdel = path.match(/^\/api\/files\/(\w+)$/);
    if (fdel && req.method() === "DELETE") {
      deleted.push(fdel[1] ?? "");
      photos.splice(photos.findIndex((x) => x.id === fdel[1]), 1);
      return route.fulfill({ status: 204 });
    }
    if (path === "/api/clients/c1/tidy") {
      tidyAction = req.headers()["x-athena-action"] ?? "";
      await new Promise((r) => setTimeout(r, 15000)); // a slow model
      return route.fulfill(json(200, { title: "Brief", text: "Tidied brief", removed: [] }));
    }
    if (path.startsWith("/api/actions/") && path.endsWith("/cancel")) {
      cancelled.push(path.split("/")[3] ?? "");
      return route.fulfill({ status: 204 });
    }
    if (path.startsWith("/api/actions/")) {
      const step = (title: string, status: string, note: string) => ({ title, status, note, started_at: new Date(Date.now() - 3000).toISOString(), finished_at: status === "running" ? null : new Date().toISOString() });
      return route.fulfill(
        json(200, {
          id: path.split("/")[3],
          started_at: new Date(Date.now() - 3000).toISOString(),
          done: false,
          cancelled: false,
          steps: [
            step("Get ready to tidy the text", "succeeded", "Within the budget"),
            step("Ask google_ai_free gemini-flash", "failed", "No answer (timed out after 2 attempts); asking the next model"),
            step("Ask openai gpt-mini", "running", "Waiting for the model's answer"),
          ],
        }),
      );
    }
    if (path === "/api/clients/c1/brand-library") return route.fulfill(json(200, { client_id: "c1", website_url: null, build: null, confirmed: null }));
    if (path === "/api/clients/c1/campaigns") return route.fulfill(json(200, campaign ? [campaign] : []));
    if (path === "/api/clients/c1/campaigns/from-brief") {
      const body = req.postDataJSON() as { text: string; file_ids: string[] };
      expect(body.file_ids).toEqual(["f1"]);
      campaign = {
        id: "k1",
        client_id: "c1",
        client_name: "Kampong Crumb",
        name: "Chinese New Year hampers",
        status: "brief_draft",
        created_by: "ada@agency.example (Ada)",
        created_at: "2026-11-07T12:00:00Z",
        updated_at: "2026-11-07T12:00:00Z",
        brief_text: body.text,
        files: [{ id: "f1", filename: "CNY plans.eml", refs: ["Email"] }],
        draft: DRAFT,
        reading: { prompt: "brief.extract@1.0", model: "anthropic/claude-sonnet-5-5", cost_usd: 0.03, duration_ms: 14000, unverified: 1 },
        brief: null,
        brief_version: null,
      };
      return route.fulfill(json(201, campaign));
    }
    if (path === "/api/campaigns/k1/suggest")
      return route.fulfill(
        json(200, {
          answers: [{ question: "Should posts also go on Facebook?", answer: "Yes, the same posts on Facebook", basis: "brand_library", source: "Brand library: social" }],
          fields: [{ field: "tone", value: "Warm and festive", basis: "assumption", source: "Usual for CNY" }],
        }),
      );
    if (path === "/api/campaigns/k1" && req.method() === "DELETE") {
      campaign = { ...campaign!, deleted_at: "2026-11-07T13:00:00Z", deleted_by: "ada@agency.example (Ada)" };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1" && campaign) return route.fulfill(json(200, campaign));
    if (path === "/api/campaigns/k1/brief" && campaign) {
      const body = req.postDataJSON() as { name: string; brief: Record<string, unknown> };
      campaign = { ...campaign, name: body.name, status: "briefed", brief: body.brief, brief_version: ((campaign.brief_version as number) ?? 0) + 1 };
      return route.fulfill(json(200, campaign));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("a campaign starts from the client's brief, with sources and open questions", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/view/?id=c1");
  await expect(page.getByText("No campaigns yet")).toBeVisible();
  await page.getByRole("link", { name: "New campaign from a brief" }).click();

  await expect(page.getByRole("heading", { name: "New campaign from a brief" })).toBeVisible();
  const read = page.getByRole("button", { name: "Process the brief with AI" });
  await expect(read).toBeDisabled();
  await page.getByLabel("The brief").fill("Forwarding Mei Ling's email, see attached.");
  await page.getByRole("checkbox", { name: /CNY plans.eml/ }).check();
  await expectAccessible(page);
  await read.click();

  await expect(page.getByRole("heading", { name: "Chinese New Year hampers", level: 1 })).toBeVisible();
  await expect(page.locator("#reading")).toContainText("1 value has no quote in the brief");
  await expect(page.getByText("CNY plans.eml, Email:").first()).toBeVisible();
  await expect(page.getByText("No quote found in the brief: check this.")).toHaveCount(1);
  await expect(page.getByLabel("Offer")).toHaveValue("Pineapple tart hamper, $58");

  // Fix the unquoted value, answer one question, copy the other for an email.
  await page.getByLabel("Audience").fill("Families and office teams buying gifts");
  await expect(page.getByText("No quote found in the brief: check this.")).toHaveCount(0);
  await page.getByLabel("What is the media budget?", { exact: true }).fill("$300 for boosting");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: "Copy 1 for an email" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("1. Should posts also go on Facebook?");
  await page.getByLabel("Campaign name").fill("CNY hampers 2027");
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Confirm the brief" }).click();
  await expect(page.getByRole("heading", { name: "Brief, version 1" })).toBeVisible();
  await expect(page.getByText("$300 for boosting")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Should posts also go on Facebook?" })).toContainText("Open");

  await page.getByRole("button", { name: "Edit the brief" }).click();
  await page.getByRole("button", { name: "Save as a new version" }).click();
  await expect(page.getByRole("heading", { name: "Brief, version 2" })).toBeVisible();

  await page.getByRole("link", { name: "Kampong Crumb" }).click();
  await expect(page.getByRole("link", { name: /CNY hampers 2027/ })).toContainText("Brief confirmed");
});


test("AI suggests answers, marked for checking, and a campaign can be deleted", async ({ page }) => {
  await mockApi(page);
  await page.goto("/campaigns/new/?client=c1");
  await page.getByLabel("The brief").fill("Forwarding Mei Ling's email, see attached.");
  await page.getByRole("checkbox", { name: /CNY plans.eml/ }).check();
  await page.getByRole("button", { name: "Process the brief with AI" }).click();
  await expect(page.getByRole("heading", { name: "Goal and audience" })).toBeVisible();

  await page.getByRole("button", { name: "Suggest answers with AI" }).click();
  await expect(page.getByLabel("Should posts also go on Facebook?", { exact: true })).toHaveValue("Yes, the same posts on Facebook");
  await expect(page.getByLabel("Tone")).toHaveValue("Warm and festive");
  await expect(page.getByText("2 AI suggestions to check").first()).toBeVisible();
  const q = page.getByRole("listitem").filter({ hasText: "Should posts also go on Facebook?" });
  await expect(q).toContainText("AI suggestion");
  await expect(q).toContainText("AI, from the brand library");
  await q.getByRole("button", { name: "Dismiss the suggestion" }).click();
  await expect(page.getByLabel("Should posts also go on Facebook?", { exact: true })).toHaveValue("");
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Yes, delete it" }).click();
  await expect(page).toHaveURL(/\/clients\/view\/\?id=c1/);
});

test("Tidy with AI shows which model it is asking, how long it has taken, and can be cancelled (ADR-0067)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/campaigns/new/?client=c1");
  await page.getByLabel("The brief", { exact: true }).fill("campaign for google gentle monster AI glasses");
  await page.getByRole("button", { name: "Tidy with AI" }).first().click();
  const box = page.getByRole("status", { name: "Tidying the text" });
  await expect(box.getByText("Ask openai gpt-mini")).toBeVisible();
  await expect(box.getByText(/timed out after 2 attempts\); asking the next model/)).toBeVisible();
  await expect(box.getByText(/Tidying the text · \d+ s/)).toBeVisible();
  expect(tidyAction).toMatch(/^[\w-]{8,}$/); // the request carries its action id
  await expectAccessible(page);
  await box.getByRole("button", { name: "Cancel" }).click();
  await expect.poll(() => cancelled.at(-1)).toBe(tidyAction);
  await expect(page.getByRole("status", { name: "Tidying the text" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Tidy with AI" }).first()).toBeEnabled();
});

test("attachments and photos can be selected all at once and deleted, with a confirm first", async ({ page }) => {
  const photo = (id: string, name: string) => ({ ...FILE, id, filename: name, kind: "image", mime: "image/png", purpose: "media", rights_attested: true, refs: [], thumb_url: "data:image/png;base64,iVBORw0KGgo=" });
  photos.splice(0, photos.length, photo("p1", "gentle-monster-photo1.png"), photo("p2", "gentle-monster-photo2.png"), photo("p3", "gentle-monster-photo3.png"));
  deleted.length = 0;
  await mockApi(page);
  await page.goto("/campaigns/new/?client=c1");
  const bar = page.getByRole("group", { name: "Select photos and videos" });
  await bar.getByRole("button", { name: "Select all (3)" }).click();
  await expect(bar.getByText("3 of 3 selected")).toBeVisible();
  await bar.getByRole("button", { name: "Delete selected (3)" }).click();
  const confirm = page.getByRole("group", { name: "Confirm: delete photos and videos" });
  await expect(confirm.getByText(/Delete 3 files\?/)).toBeVisible();
  await expectAccessible(page);
  await confirm.getByRole("button", { name: "Yes, delete 3" }).click();
  await expect.poll(() => deleted.slice().sort()).toEqual(["p1", "p2", "p3"]);
  // One file on its own: the bin on the tile, then Delete.
  photos.splice(0, photos.length, photo("p4", "gentle-monster-photo4.png"));
  await page.reload();
  await page.getByRole("button", { name: "Delete gentle-monster-photo4.png" }).click();
  await page.getByRole("button", { name: "Yes, delete gentle-monster-photo4.png" }).click();
  await expect.poll(() => deleted.at(-1)).toBe("p4");
});
