import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

// The client's review link (ADR-0042): no login, the key is in the address fragment, only cleared posts
// are shown, and it works at iPhone width (ADR-0050). The API is mocked with the core service's contract.
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mN8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==";
const TOKEN = "example-link-key";

type Item = {
  id: string;
  date: string;
  channel: string;
  hook: string;
  format: string;
  frames: { headline: string; subline: string; photo_url?: string | null; to_film?: string | null }[];
  copy: { placement: string; caption: string; hashtags: string[] }[];
  pictures: { ratio: string; frame_index: number; url: string; language: string }[];
  decision: "approve" | "reject" | null;
  comment: string;
};

const post = (id: string, hook: string, toFilm?: string): Item => ({
  id,
  date: "2026-12-01",
  channel: "instagram_feed",
  hook,
  format: "single_image",
  frames: [{ headline: hook, subline: "Fresh every morning", to_film: toFilm ?? null }],
  copy: [{ placement: "feed", caption: `Caption for ${hook}`, hashtags: ["#bakery", "sg"] }],
  pictures: [{ ratio: "4:5", frame_index: 0, url: PNG, language: "en" }],
  decision: null,
  comment: "",
});

/** A fake of /api/review/*: only the posts the "team" cleared, the client's decisions, plain refusals. */
async function mockApi(page: Page, opts: { items?: Item[]; gate?: 1 | 2; refuse?: { status: number; detail: string }; open?: boolean } = {}) {
  let items: Item[] = opts.items ?? [post("c1", "Pineapple tarts, rolled by hand"), post("c4", "Kaya toast for Lunar New Year", "Your hands spreading kaya on warm toast, close up, about 5 seconds")];
  const seen: { headers: Record<string, string>; method: string; path: string; body?: unknown }[] = [];
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const view = () => ({
    client_name: "Kampong Crumb",
    campaign_name: "Lunar New Year",
    gate: opts.gate ?? 2,
    stage_title: (opts.gate ?? 2) === 1 ? "Concepts" : "Finished posts",
    reviewer: "Mei Lin",
    expires_at: "2030-01-08T00:00:00Z",
    open: opts.open ?? true,
    items,
    waiting: items.filter((i) => !i.decision).length,
  });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    seen.push({ headers: req.headers(), method: req.method(), path, body: req.postDataJSON() ?? undefined });
    if (opts.refuse) return route.fulfill(json(opts.refuse.status, { detail: opts.refuse.detail }));
    if (path === "/api/review/page") return route.fulfill(json(200, view()));
    const m = path.match(/^\/api\/review\/items\/([^/]+)\/decision$/);
    if (m) {
      const body = req.postDataJSON() as { action: "approve" | "reject"; comment: string };
      if (body.action === "reject") items = items.filter((i) => i.id !== m[1]); // back with the team
      else items = items.map((i) => (i.id === m[1] ? { ...i, decision: "approve", comment: body.comment } : i));
      return route.fulfill(json(200, view()));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return seen;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

test("the client opens the link without signing in and sees the cleared posts", async ({ page }) => {
  const seen = await mockApi(page);
  await page.goto(`/review/#t=${TOKEN}`);
  await expect(page.getByRole("heading", { level: 1, name: "Lunar New Year" })).toBeVisible();
  await expect(page.getByText("Kampong Crumb", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/review\/#t=/); // never sent to sign-in
  await expect(page.getByText("2 of 2 posts are waiting for your decision.")).toBeVisible();
  const first = page.getByRole("article", { name: "Pineapple tarts, rolled by hand" });
  await expect(first.getByText("Caption for Pineapple tarts, rolled by hand")).toBeVisible();
  await expect(first.getByText("#bakery #sg")).toBeVisible();
  await expect(first.getByRole("img", { name: /picture 1, 4:5/ })).toBeVisible();
  // The key travels in a header, never in the path or the query, and the staff app's sign-in is not asked for.
  const call = seen.find((s) => s.path === "/api/review/page");
  expect(call?.headers["x-review-token"]).toBe(TOKEN);
  expect(seen.some((s) => s.path.startsWith("/api/auth/"))).toBe(false);
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
});

test("approving a post records it and shows what the client decided", async ({ page }) => {
  const seen = await mockApi(page);
  await page.goto(`/review/#t=${TOKEN}`);
  const first = page.getByRole("article", { name: "Pineapple tarts, rolled by hand" });
  await first.getByLabel(/Your comment/).fill("Love it");
  await first.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("You approved “Pineapple tarts, rolled by hand”.")).toBeVisible();
  await expect(first.getByText("You approved this")).toBeVisible();
  await expect(page.getByText("1 of 2 post")).toBeVisible();
  const sent = seen.find((s) => s.method === "POST");
  expect(sent?.path).toBe("/api/review/items/c1/decision");
  expect(sent?.body).toEqual({ action: "approve", comment: "Love it" });
  expect(sent?.headers["x-review-token"]).toBe(TOKEN);
  await expectAccessible(page);
});

test("a rejection needs a comment and sends the post back to the agency", async ({ page }) => {
  const seen = await mockApi(page);
  await page.goto(`/review/#t=${TOKEN}`);
  const first = page.getByRole("article", { name: "Pineapple tarts, rolled by hand" });
  const reject = first.getByRole("button", { name: "Reject and send back" });
  await expect(reject).toBeDisabled(); // no reason yet
  await first.getByLabel(/Your comment/).fill("The tarts look burnt");
  await reject.click();
  await expect(page.getByText("went back to the agency with your comment.")).toBeVisible();
  await expect(page.getByRole("article", { name: "Pineapple tarts, rolled by hand" })).toHaveCount(0);
  expect(seen.find((s) => s.method === "POST")?.body).toEqual({ action: "reject", comment: "The tarts look burnt" });
  await expectAccessible(page);
});

test("Gate 1 shows the words of each picture instead of pictures", async ({ page }) => {
  await mockApi(page, { gate: 1 });
  await page.goto(`/review/#t=${TOKEN}`);
  await expect(page.getByText("Concepts for your review")).toBeVisible();
  await expect(page.getByRole("list", { name: "What each picture will say" }).first()).toBeVisible();
  // ADR-0061: a shot the client films says what to film; pictures Athena makes keep their notes inside.
  await expect(page.getByText("For you to film:")).toHaveCount(1);
  await expect(page.getByText("Your hands spreading kaya on warm toast")).toBeVisible();
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
});

test("a long link in a caption wraps inside its post (ADR-0050)", async ({ page }) => {
  const long = post("c1", "Pineapple tarts, rolled by hand");
  long.copy[0]!.caption = "Order at https://www.kampongcrumb.example/order?utm_campaign=lunar_new_year_2027_pineapple_tarts_rolled_by_hand_early_orders";
  await mockApi(page, { gate: 1, items: [long] });
  await page.goto(`/review/#t=${TOKEN}`);
  const article = page.getByRole("article", { name: long.hook });
  await expect(article).toBeVisible();
  expect(await article.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  await expectNoSidewaysScroll(page);
});

test("a closed review is view only", async ({ page }) => {
  await mockApi(page, { open: false });
  await page.goto(`/review/#t=${TOKEN}`);
  await expect(page.getByText("This review is closed")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await expectAccessible(page);
});

for (const [name, refuse] of [
  ["an expired link", { status: 410, detail: "This review link has expired. Ask the agency for a new one." }],
  ["a switched-off link", { status: 410, detail: "The agency has switched this review link off. Ask them for a new one." }],
  ["a link that is not valid", { status: 404, detail: "This review link is not valid. Ask the agency for a new one." }],
  ["links the agency has not switched on", { status: 403, detail: "Client review links are switched off. An admin can switch them on in Settings." }],
  ["too many tries", { status: 429, detail: "Too many requests from this device. Wait a minute and try again." }],
] as const) {
  test(`${name} says so in plain words and shows nothing`, async ({ page }) => {
    await mockApi(page, { refuse });
    await page.goto(`/review/#t=${TOKEN}`);
    await expect(page.getByRole("heading", { level: 1, name: "This link cannot be opened" })).toBeVisible();
    await expect(page.getByRole("main").getByRole("alert")).toContainText(refuse.detail);
    await expect(page.getByRole("article")).toHaveCount(0);
    await expectAccessible(page);
    await expectNoSidewaysScroll(page);
  });
}

test("an address without the key explains it and calls nothing", async ({ page }) => {
  const seen = await mockApi(page);
  await page.goto("/review/");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("missing the part that unlocks your review");
  expect(seen.filter((s) => s.path.startsWith("/api/review/"))).toHaveLength(0);
  await expectAccessible(page);
});
