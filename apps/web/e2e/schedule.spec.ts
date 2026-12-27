import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

type Post = Record<string, unknown> & { id: string; state: string; overdue: boolean; scheduled_at: string; external_ref?: string | null };

function post(id: string, at: string, over: Partial<Post> = {}): Post {
  return {
    id,
    version: 1,
    client_id: "c1",
    client_name: "Tiong Bahru Bakery",
    campaign_id: "k1",
    campaign_name: "Crombolonis offer",
    placement: "instagram_feed",
    channel: "instagram",
    scheduled_at: at,
    format: "carousel",
    hook: id === "p1" ? "Three Crombolonis, one Kouign Amann on us" : "The Kouign Amann, layer by layer",
    caption: "Buy 3 Crombolonis and the Kouign Amann is on us.",
    hashtags: [],
    alt_text: "",
    state: "ready",
    external_ref: null,
    note: "",
    thumb_url: PNG,
    frames: 3,
    overdue: false,
    updated_by: null,
    updated_at: "2026-11-07T12:00:00Z",
    ...over,
  };
}

async function mockApi(page: Page, later: Partial<Post> = {}) {
  const now = Date.now();
  const iso = (ms: number) => new Date(ms).toISOString();
  const posts: Post[] = [post("p1", iso(now - 2 * 3600_000), { overdue: true }), post("p2", iso(now + 3 * 86400_000), later)];
  const sent: unknown[] = [];
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const view = () => ({ today: iso(now).slice(0, 10), posts, publishing_today: [], overdue: posts.filter((p) => p.overdue).length });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/schedule") return route.fulfill(json(200, view()));
    const pub = path.match(/^\/api\/scheduled-posts\/(\w+)\/publish$/);
    if (pub) {
      sent.push({ id: pub[1], publish: req.postDataJSON() });
      const p = posts.find((x) => x.id === pub[1])!;
      if (p.id === "p2") return route.fulfill(json(409, { detail: "Connect this client's Facebook Page first (client page)." }));
      Object.assign(p, { state: "published", external_ref: "meta:instagram:1790", overdue: false, version: 2 });
      return route.fulfill(json(200, p));
    }
    const sch = path.match(/^\/api\/scheduled-posts\/(\w+)\/schedule$/);
    if (sch) {
      sent.push({ id: sch[1], schedule: req.postDataJSON() });
      const p = posts.find((x) => x.id === sch[1])!;
      Object.assign(p, { state: "scheduled", publisher: "meta_graph", version: 2 });
      return route.fulfill(json(200, p));
    }
    const m = path.match(/^\/api\/scheduled-posts\/(\w+)\/state$/);
    if (m) {
      const body = req.postDataJSON() as { state: string; external_ref: string | null };
      sent.push({ id: m[1], ...body });
      const p = posts.find((x) => x.id === m[1])!;
      Object.assign(p, { state: body.state, external_ref: body.external_ref, overdue: false, version: 2 });
      return route.fulfill(json(200, p));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("the schedule: overdue posts first, then marking a post published with its link", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/schedule/");
  await expect(page.getByRole("heading", { name: "Past their time (1)" })).toBeVisible();
  await expect(page.getByText(/past its time: say what happened/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Coming up" })).toBeVisible();
  await expect(page.getByText("The Kouign Amann, layer by layer")).toBeVisible();
  await expectAccessible(page);

  const late = page.getByRole("listitem").filter({ hasText: "Three Crombolonis" });
  await late.getByRole("button", { name: "Published" }).click();
  await page.getByLabel("Link to the published post (optional)").fill("https://www.instagram.com/p/abc/");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("heading", { name: /Past their time/ })).toBeHidden();
  await expect(page.getByRole("link", { name: "the post" })).toHaveAttribute("href", "https://www.instagram.com/p/abc/");
  expect(sent.at(-1)).toEqual({ id: "p1", state: "published", external_ref: "https://www.instagram.com/p/abc/", note: "" });
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});

test("publish now through Meta, after a confirmation; a missing connection is explained", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/schedule/");
  const late = page.getByRole("listitem").filter({ hasText: "Three Crombolonis" });
  await late.getByRole("button", { name: "Publish now on Instagram" }).click();
  const ask = late.getByRole("group", { name: "Publish now" });
  await expect(ask.getByText(/Publish this post to Tiong Bahru Bakery's Instagram now\?/)).toBeVisible();
  await expectAccessible(page);
  await ask.getByRole("button", { name: "Publish", exact: true }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ id: "p1", publish: { confirm: true } });
  await expect(late.getByText("meta:instagram")).toHaveCount(0); // an id, not a link: not shown as one
  const next = page.getByRole("listitem").filter({ hasText: "layer by layer" });
  await next.getByRole("button", { name: "Publish now on Instagram" }).click();
  await next.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(next.getByText("Connect this client's Facebook Page first (client page).")).toBeVisible();
});

test("schedule on Instagram: Athena publishes it at its time, after a confirmation", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/schedule/");
  const late = page.getByRole("listitem").filter({ hasText: "Three Crombolonis" });
  await expect(late.getByRole("button", { name: "Schedule on Instagram" })).toHaveCount(0); // its time has passed
  const next = page.getByRole("listitem").filter({ hasText: "layer by layer" });
  await next.getByRole("button", { name: "Schedule on Instagram" }).click();
  const ask = next.getByRole("group", { name: "Schedule" });
  await expect(ask.getByText(/Athena publishes it then, in your name/)).toBeVisible();
  await ask.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await expectAccessible(page);
  await ask.getByRole("button", { name: "Schedule", exact: true }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ id: "p2", schedule: { confirm: true } });
  await expect(next.getByText(/Athena publishes this at/)).toBeVisible();
  await expect(next.getByRole("button", { name: "Schedule on Instagram" })).toHaveCount(0);
});

test("a reel post says it is a video and its length, not frames", async ({ page }) => {
  await mockApi(page, { placement: "instagram_reel", has_video: true, video_seconds: 15, frames: 0, thumb_url: null });
  await page.goto("/schedule/");
  const reel = page.getByRole("listitem").filter({ hasText: "layer by layer" });
  await expect(reel.getByText(/instagram reel · video 15 s/)).toBeVisible();
  await expect(reel.getByText(/frames/)).toHaveCount(0);
  await expectAccessible(page);
});
