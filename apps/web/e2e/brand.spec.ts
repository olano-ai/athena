import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const SITE = "https://kampongcrumb.example/";
const DRAFT = {
  brand_kit: {
    colours: [
      { hex: "#b5452b", role: "primary", origin: "measured" },
      { hex: "#f0c419", role: "secondary", origin: "measured" },
    ],
    fonts: [
      { family: "Fraunces", role: "heading", google_font: true, origin: "measured" },
      { family: "Work Sans", role: "body", google_font: true, origin: "measured" },
    ],
    logo: { source_url: SITE + "logo.svg", blob_sha256: null, mime: null, origin: "measured" },
    logo_missing: false,
    tone_descriptors: ["warm", "proud of craft"],
    tone_examples: [{ snippet_id: "s1", quote: "Handmade in our Tiong Bahru kitchen" }],
    tone_low_confidence: true,
    visual_style: "Close-up food photography in warm light.",
    dos: ["Show the pastry close up"],
    donts: ["Don't use slang"],
  },
  company: {
    name: "Kampong Crumb",
    description: "A family bakery in Tiong Bahru making pineapple tarts by hand.",
    website: SITE,
    usps: [
      { text: "Handmade since 1987", snippet_ids: ["s1"], verified: true },
      { text: "Award winning", snippet_ids: [], verified: false },
    ],
    facts: [{ label: "Phone", value: "+65 6123 4567", snippet_ids: ["s3"], verified: true }],
    audiences: [{ name: "Gift buyers", description: "Families and offices buying CNY gifts." }],
    social: ["https://instagram.com/kampongcrumb"],
    questions: ["Do you have a logo file with a transparent background?"],
  },
  offerings: [
    { kind: "product", name: "CNY Hamper", category: null, description: "Thirty tarts and love letters.", price: "S$58.00", benefits: [], product_id: "p1", snippet_ids: [], verified: true, image_url: null, source_url: null },
    { kind: "service", name: "Baking classes", category: null, description: "Learn to roll tarts.", price: null, benefits: [], product_id: null, snippet_ids: [], verified: false, image_url: null, source_url: null },
  ],
};
const CANDIDATES = {
  colours: [
    { id: "c1", hex: "#b5452b", evidence: ["primary on the home page"], weight: 10 },
    { id: "c2", hex: "#f0c419", evidence: ["secondary on the home page"], weight: 4 },
    { id: "c3", hex: "#2b2b2b", evidence: ["textPrimary on the home page"], weight: 1 },
  ],
  fonts: [
    { id: "f1", family: "Fraunces", evidence: ["heading font"], google_font: true },
    { id: "f2", family: "Work Sans", evidence: ["primary font"], google_font: true },
  ],
  logos: [{ id: "l1", url: SITE + "logo.svg", evidence: ["measured logo"], score: 5 }],
  questions: DRAFT.company.questions,
};

const step = (name: string, status: string, note: string, items: string[] = [], cost = 0) => ({
  step: name,
  status,
  started_at: new Date(Date.now() - 20_000).toISOString(),
  finished_at: status === "running" ? null : new Date(Date.now() - 5_000).toISOString(),
  done: 0,
  total: 0,
  note,
  items,
  ai_calls: cost ? 1 : 0,
  cost_usd: cost,
});
const READ = step("ingest.crawl", "succeeded", "Read 2 pages", ["/", "/products/hamper"], 0.01);
const MEASURED = step("brand.measure", "succeeded", "5 colours, 2 fonts, 1 logo and 3 products found", ["#b5452b", "Playfair Display"]);
const SOCIAL = step("social.analyse", "succeeded", "Instagram @kampongcrumb: read");
const STEPS: Record<string, unknown[]> = {
  crawling: [step("ingest.crawl", "running", `Reading ${SITE}`)],
  interpreting: [READ, MEASURED, SOCIAL, step("brand.interpret", "running", "Writing the brand kit, company profile and products")],
  awaiting_review: [READ, MEASURED, SOCIAL, step("brand.interpret", "succeeded", "Brand kit, company profile and 2 products written", ["CNY Hamper"], 0.05)],
};

async function mockApi(page: Page) {
  let state: "none" | "crawling" | "interpreting" | "awaiting_review" | "confirmed" = "none";
  let polls = 0;
  let confirmed: typeof DRAFT | null = null;
  const build = (s: string) => ({
    run_id: "r1",
    state: s,
    error: null,
    crawler: "firecrawl",
    pages: [SITE, SITE + "products/hamper"],
    skipped: [],
    cost_usd: 0.06,
    started_at: "2026-11-07T12:00:00Z",
    updated_at: "2026-11-07T12:01:00Z",
    steps: STEPS[s] ?? STEPS.awaiting_review,
  });
  const view = () => ({
    client_id: "c1",
    website_url: SITE,
    build: state === "none" ? null : build(state),
    draft: state === "awaiting_review" ? DRAFT : null,
    candidates: state === "awaiting_review" || state === "confirmed" ? CANDIDATES : null,
    social:
      state === "awaiting_review" || state === "confirmed"
        ? [
            {
              platform: "instagram",
              handle: "@kampongcrumb",
              url: "https://www.instagram.com/kampongcrumb/",
              read_ok: true,
              note: "Read from the public page; 2 recent posts visible",
              display_name: "Kampong Crumb",
              bio: "Pineapple tarts rolled by hand since 1987",
              followers: 12400,
              following: 310,
              post_count: 1205,
              recent_posts: [{ url: "https://www.instagram.com/p/AAA111/", caption: "Rolled by hand since 1987", likes: 240 }],
              insights: { themes: ["pineapple tarts", "kitchen"], visual_style: "Warm close-ups.", tone: "Warm.", audience_signals: "Families and gift buyers.", what_works: ["Show the kitchen"] },
              checked_at: "2026-11-07",
            },
            { platform: "facebook", handle: "kampongcrumb", url: "https://www.facebook.com/kampongcrumb/", read_ok: false, note: "The profile shows a login wall to visitors, so nothing public could be read.", recent_posts: [], checked_at: "2026-11-07" },
          ]
        : [],
    confirmed,
    version: confirmed ? 1 : null,
    confirmed_by: confirmed ? "ada@agency.example (Ada)" : null,
    confirmed_at: confirmed ? "2026-11-07T12:05:00Z" : null,
    logo_url: null,
  });
  const json = (status: number, body?: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.context().route(SITE + "**", (r) => r.fulfill({ contentType: "image/svg+xml", body: "<svg xmlns='http://www.w3.org/2000/svg' width='80' height='20'/>" }));
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/clients/c1/brand-library/build") {
      state = "crawling";
      return route.fulfill(json(202, view()));
    }
    if (path === "/api/clients/c1/brand-library" && req.method() === "PUT") {
      confirmed = (req.postDataJSON() as { library: typeof DRAFT }).library;
      state = "confirmed";
      return route.fulfill(json(200, view()));
    }
    if (path === "/api/clients/c1/brand-library") {
      if (state === "crawling" && ++polls >= 1) state = "interpreting";
      else if (state === "interpreting") state = "awaiting_review";
      return route.fulfill(json(200, view()));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("build the brand library, check it and confirm it", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/brand/?id=c1");
  await expect(page.getByRole("heading", { name: "Brand library" })).toBeVisible();
  await page.getByRole("button", { name: "Build the brand library" }).click();
  await expect(page.getByText("Building the brand library…")).toBeVisible();
  // Each step shows as it runs: what it is doing now, then what it did.
  const steps = page.getByRole("list", { name: "Brand library build" });
  await expect(steps).toBeVisible();
  await expect(steps.getByRole("listitem").first()).toContainText(/Read the website: (Working on it now|Done)/);
  await expect(steps.getByText(/Write the library: Working on it now/)).toBeVisible({ timeout: 10_000 });
  await expect(steps.getByText("5 colours, 2 fonts, 1 logo and 3 products found")).toBeVisible();
  await expectAccessible(page);

  // The page polls until the draft is ready.
  await expect(page.getByRole("heading", { name: "Brand kit" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/2 pages read with Firecrawl/)).toBeVisible();
  await expect(page.getByText("Not found on the website: keep it only if the client confirms it.", { exact: false })).toBeVisible();
  await expectAccessible(page);

  const social = page.getByRole("heading", { name: "Social" }).locator("..").locator("..").locator("..");
  await expect(social).toContainText("12,400");
  await expect(social).toContainText("pineapple tarts, kitchen");
  await expect(social).toContainText("login wall");
  await page.getByLabel("Role of #f0c419").selectOption("accent");
  await page.getByRole("button", { name: "Add #2b2b2b" }).click();
  await page.getByRole("button", { name: "Remove Baking classes" }).click();
  await page.getByLabel("Tone of voice").fill("warm, proud of craft, cheeky");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "Confirm the brand library" }).click();
  await expect(page.getByRole("heading", { name: "Brand library, version 1" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Brand colours" })).toContainText("accent #f0c419");
  await expect(page.getByRole("list", { name: "Brand colours" })).toContainText("neutral #2b2b2b");
  await expect(page.getByText("1 product and services")).toBeVisible();
  await expect(page.getByText(/cheeky/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Refresh from the website" })).toBeVisible();
  await expectAccessible(page);
});

test("a refresh shows what changed, and staff take changes one by one", async ({ page }) => {
  const confirmed = DRAFT;
  const draft = {
    ...DRAFT,
    brand_kit: { ...DRAFT.brand_kit, colours: [DRAFT.brand_kit.colours[0], { hex: "#f0c419", role: "accent", origin: "measured" }] },
    offerings: [{ ...DRAFT.offerings[0], price: "S$62.00" }],
  };
  let saved: typeof DRAFT | null = null;
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const json = (body: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/api/auth/me") return json(ME);
    if (req.method() === "PUT") saved = (req.postDataJSON() as { library: typeof DRAFT }).library;
    return json({
      client_id: "c1",
      website_url: SITE,
      build: { run_id: "r2", state: "awaiting_review", error: null, crawler: "firecrawl", pages: [SITE], skipped: [], cost_usd: 0.05, started_at: "2026-11-07T12:00:00Z", updated_at: "2026-11-07T12:01:00Z" },
      draft,
      candidates: CANDIDATES,
      confirmed,
      diff: {
        colours: [{ hex: "#f0c419", change: "changed", role: "accent", before: "secondary" }],
        fonts: [],
        logo_changed: false,
        offerings: [
          { name: "CNY Hamper", change: "changed", price: "S$62.00", before: "S$58.00" },
          { name: "Baking classes", change: "removed", before: null },
        ],
        description_changed: false,
      },
      version: 1,
      confirmed_by: "ada@agency.example (Ada)",
      confirmed_at: "2026-11-07T12:05:00Z",
      logo_url: null,
    });
  });
  await page.goto("/clients/brand/?id=c1");
  await expect(page.getByRole("heading", { name: "What changed on the website" })).toBeVisible();
  await expect(page.getByText("CNY Hamper: S$58.00 → S$62.00")).toBeVisible();
  await expect(page.getByLabel("Role of #f0c419")).toHaveValue("secondary"); // still the confirmed library
  await page.getByRole("listitem").filter({ hasText: "#f0c419: secondary → accent" }).getByRole("button", { name: "Use this" }).click();
  await expect(page.getByLabel("Role of #f0c419")).toHaveValue("accent");
  await expect(page.getByRole("listitem").filter({ hasText: "#f0c419: secondary → accent" })).toContainText("Taken");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a new version" }).click();
  await expect.poll(() => saved?.brand_kit.colours.find((c) => c.hex === "#f0c419")?.role).toBe("accent");
  expect(saved!.offerings.map((o) => o.price)).toEqual(["S$58.00", null]); // the price change was not taken
});
