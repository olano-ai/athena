import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
// A tiny PNG, so images render without a server.
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mN8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==";
const CLIENT = { id: "c1", name: "Kampong Crumb", website_url: null, instagram: null, facebook: null, notes: null, round_allowance: 2, round_outcome: "billable", archived: false, created_by: "ada@agency.example (Ada)", created_at: "2026-11-07T12:00:00Z", files: 1 };
const PHOTO = { id: "f1", filename: "tarts.jpg", kind: "image", mime: "image/jpeg", size: 200000, purpose: "media", refs: [], preview: "", rights_attested: true, shows_people: false, tags: ["tarts"], offering: "CNY Hamper", thumb_url: PNG, uploaded_by: "odysseus", created_at: "2026-11-07T12:00:00Z" };
const LAYOUTS = [
  { name: "bottom-scrim", version: "1.0", label: "Full photo, dark fade at the bottom", description: "Good for food.", ratios: ["1:1", "4:5", "9:16", "16:9"] },
  { name: "brand-panel", version: "1.0", label: "Photo above a brand-colour panel", description: "Good for offers.", ratios: ["1:1", "4:5", "9:16", "16:9"] },
];
const checks = (ok: boolean) => [
  { name: "technical", passed: ok, advisory: false, detail: ok ? "Sharp enough for this format." : "The photo is too small for 9:16." },
  { name: "contrast", passed: true, advisory: false, detail: "Text passes WCAG contrast." },
  { name: "text_fits", passed: true, advisory: false, detail: "All text fits its slot." },
  { name: "claims", passed: true, advisory: true, detail: "Not checked yet: the claims register arrives in Phase 3." },
];

const GENERATION = {
  available: true,
  note: "On the agency's account.",
  draft_usd: 0.026,
  final_usd: 0.134,
  draft_ceiling_usd: 0.07,
  final_ceiling_usd: 0.3,
  models: [{ ref: "google_ai/gemini-3-pro-image", label: "Nano Banana Pro", available: true, draft_usd: null, final_usd: 0.134 }],
};

const frame = (i: number, headline: string) => ({
  id: `k1-${i}`,
  ratio: "4:5",
  state: "ready",
  url: PNG,
  width: 1080,
  height: 1350,
  family: "brand-panel",
  plate_source: i === 0 ? "uploaded" : "generated",
  frame_index: i,
  frame_role: i === 0 ? "cover" : "body",
  headline,
  qa: { passed: true, checks: checks(true), attempt: 0, defects: [] },
});
const CAROUSEL = {
  id: "k1",
  client_id: "c1",
  state: "review",
  source: "photo",
  headline: "Three new tarts",
  family: "brand-panel",
  file_id: "f1",
  purpose: "final",
  cost_usd: 0.27,
  format: "carousel",
  frame_count: 2,
  created_at: "2026-11-07T12:00:00Z",
  items: [frame(0, "Three new tarts"), frame(1, "Pistachio, rolled by hand")],
  sets: [
    {
      ratio: "4:5",
      item_ids: ["k1-0", "k1-1"],
      continuity: [
        { name: "all_frames", passed: true, advisory: true, detail: "Every frame is ready." },
        { name: "copy_flow", passed: false, advisory: true, detail: "No frame has a button; the last frame usually carries it." },
      ],
    },
  ],
};

async function mockApi(page: Page, opts: { lostPhoto?: boolean } = {}) {
  let polls = 0;
  let retried = false;
  let state = "producing";
  let sent: Record<string, unknown> | null = null;
  let edited = false;
  let regenerated = false;
  let clip = false;
  const set = () => ({
    id: "p1",
    client_id: "c1",
    state,
    headline: "Pineapple tarts, rolled by hand",
    family: "brand-panel",
    file_id: "f1",
    created_at: "2026-11-07T12:00:00Z",
    items:
      polls < 1
        ? [
            { id: "i1", ratio: "4:5", state: "preparing" },
            { id: "i2", ratio: "9:16", state: "compiling" },
          ]
        : [
            edited
              ? { id: "i3", ratio: "4:5", state: "ready", url: PNG, width: 1080, height: 1350, family: "brand-panel", version: 2, previous_id: "i1", previous_url: PNG, change: "Warmer morning light", qa: { passed: true, checks: checks(true), attempt: 0 } }
              : {
                  id: "i1",
                  ratio: "4:5",
                  state: "ready",
                  url: PNG,
                  width: 1080,
                  height: 1350,
                  family: "brand-panel",
                  qa: { passed: true, checks: checks(true), attempt: 0 },
                  steps: [
                    { step: "spec.compile", status: "succeeded", started_at: "2026-11-07T12:00:00Z", finished_at: "2026-11-07T12:00:02Z", note: "", items: [], ai_calls: 1, cost_usd: 0.002, done: 0, total: 0 },
                    { step: "media.prepare", status: "succeeded", started_at: "2026-11-07T12:00:02Z", finished_at: "2026-11-07T12:00:05Z", note: "Cropped to 4:5 and placed the headline", items: [], ai_calls: 0, cost_usd: 0, done: 0, total: 0 },
                    { step: "qa.check", status: "succeeded", started_at: "2026-11-07T12:00:05Z", finished_at: "2026-11-07T12:00:09Z", note: "", items: [], ai_calls: 1, cost_usd: 0.004, done: 0, total: 0 },
                  ],
                  videos: clip ? [{ id: "v1", state: "ready", duration: 5, url: "data:video/mp4;base64,AAAA", cost_usd: 0.75, model: "Kling 2.6 Pro" }] : [],
                },
            opts.lostPhoto && retried
              ? { id: "i4", ratio: "9:16", state: "compositing", version: 2, previous_id: "i2" }
              : opts.lostPhoto
                ? { id: "i2", ratio: "9:16", state: "needs_attention", error: "A file this picture needs (the client's photo, a reference picture or the logo) is missing from file storage, so it could not be made. Nothing was spent." }
                : regenerated
                  ? { id: "i5", ratio: "9:16", state: "generating", version: 2, previous_id: "i2" }
                  : { id: "i2", ratio: "9:16", state: "needs_attention", url: PNG, width: 1080, height: 1920, family: "brand-panel", can_regenerate: true, regenerate_usd: 0.13, qa: { passed: false, checks: checks(false), attempt: 0 } },
          ],
  });
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/clients/c1") return route.fulfill(json(200, CLIENT));
    if (path === "/api/clients/c1/files") return route.fulfill(json(200, [PHOTO]));
    if (path === "/api/layouts") return route.fulfill(json(200, LAYOUTS));
    if (path === "/api/generation") return route.fulfill(json(200, GENERATION));
    if (path === "/api/video")
      return route.fulfill(json(200, { available: true, note: "", pricing: "Higgsfield prices each clip.", models: [{ label: "Kling 3.0 Standard", durations: [3, 5, 10, 15], sound: true, purpose: "draft" }, { label: "Kling 2.6 Pro", durations: [5, 10], sound: true, purpose: "final" }] }));
    if (path === "/api/items/i1/video/price") {
      // Stands in for Higgsfield's estimate: Athena keeps no prices of its own.
      const ask = req.postDataJSON() as { duration: number; sound: boolean; purpose: string };
      const final = ask.purpose === "final";
      return route.fulfill(json(200, { label: final ? "Kling 2.6 Pro" : "Kling 3.0 Standard", duration: ask.duration, sound: ask.sound, usd: (final ? 0.15 : 0.1) * ask.duration * (ask.sound ? 2 : 1), priced_by: "Higgsfield" }));
    }
    if (path === "/api/items/i1/video") {
      sent = req.postDataJSON() as Record<string, unknown>;
      clip = true;
      return route.fulfill(json(202, { id: "v1", state: "ready", duration: 5, url: "data:video/mp4;base64,AAAA", cost_usd: 0.75, model: "Kling 2.6 Pro" }));
    }
    if (path === "/api/items/i1/edit/propose") {
      sent = req.postDataJSON() as Record<string, unknown>;
      return route.fulfill(json(200, { plan: { kind: "edit_image", instruction: "Warmer morning light", summary: "Warmer light on the tarts." }, cost_usd: 0.134, note: "Edits the picture with an image model: about US$0.13 on the agency's account." }));
    }
    if (path === "/api/items/i2/regenerate") {
      sent = { regenerate: "i2" };
      regenerated = true;
      return route.fulfill(json(202, { work_item_id: "i5", version: 2, kind: "generate", run_id: "p1", campaign_id: null }));
    }
    if (path === "/api/items/i2/retry") {
      sent = req.postDataJSON() as Record<string, unknown>;
      retried = true;
      return route.fulfill(json(202, { work_item_id: "i4", version: 2, kind: "photo", run_id: "p1", campaign_id: null }));
    }
    if (path === "/api/items/i1/edit/apply") {
      sent = req.postDataJSON() as Record<string, unknown>;
      edited = true;
      return route.fulfill(json(202, { work_item_id: "i3", version: 2, kind: "edit", run_id: "p1", campaign_id: null }));
    }
    if (path === "/api/clients/c1/posts" && req.method() === "POST") {
      sent = req.postDataJSON() as Record<string, unknown>;
      if (Array.isArray(sent.frames) && sent.frames.length) return route.fulfill(json(202, CAROUSEL));
      return route.fulfill(json(202, set()));
    }
    if (path === "/api/posts/k1") return route.fulfill(json(200, CAROUSEL));
    if (path === "/api/posts/p1/approve") {
      state = "approved";
      return route.fulfill(json(200, set()));
    }
    if (path === "/api/posts/p1") {
      polls += 1;
      if (polls >= 1) state = state === "producing" ? "review" : state;
      return route.fulfill(json(200, set()));
    }
    if (path === "/api/assistant/thread") return route.fulfill(json(200, { id: "t1", client_id: "c1", messages: [] }));
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as { message: string };
      const at = "2026-11-08T12:00:00Z";
      return route.fulfill(
        json(200, {
          id: "t1",
          client_id: "c1",
          messages: [
            { id: "u1", role: "user", text: body.message, tools: [], proposal: null, cost_usd: 0, created_at: at },
            { id: "a1", role: "assistant", text: "The photo's file was lost on a redeploy. Pick another photo, or upload it again.", tools: [], proposal: null, cost_usd: 0.01, created_at: at },
          ],
        }),
      );
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return () => sent;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("make posts from a client photo, see the checks, and approve", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/posts/new/?client=c1&file=f1");
  await expect(page.getByRole("heading", { name: "Make a post" })).toBeVisible();
  const make = page.getByRole("button", { name: "Make 2 posts" });
  await expect(make).toBeDisabled();
  await page.getByLabel("Headline").fill("Pineapple tarts, rolled by hand");
  await page.getByLabel("Button (optional)").fill("Order now");
  await page.getByRole("radio", { name: /brand-colour panel/ }).check();
  await expectAccessible(page);
  await make.click();

  await expect(page.getByRole("heading", { name: "Pineapple tarts, rolled by hand" })).toBeVisible();
  expect(sent()).toMatchObject({ file_id: "f1", family: "brand-panel", ratios: ["4:5", "9:16"], text: { headline: "Pineapple tarts, rolled by hand", cta: "Order now" } });
  await expect(page.getByText("1 ready, 1 need attention")).toBeVisible({ timeout: 10_000 });
  const story = page.getByRole("list", { name: "Checks for 9:16" });
  await expect(story).toContainText("The photo is too small for 9:16.");
  await expect(page.getByRole("link", { name: "Download" })).toHaveCount(1);
  // ADR-0067: how each picture was made, step by step, with its time.
  await page.getByText("How it was made").first().click();
  const made = page.getByRole("list", { name: "How the 4:5 picture was made" });
  await expect(made.getByText("Lay out the photo")).toBeVisible();
  await expect(made.getByText("Cropped to 4:5 and placed the headline")).toBeVisible();
  await expect(made.getByText("4 s")).toBeVisible();
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  // Edit with AI on the ready picture: the change and its cost first, then a new version.
  await page.getByRole("button", { name: "Edit with AI" }).first().click();
  await page.getByLabel("What should change?").fill("Make the light warmer");
  await page.getByRole("button", { name: "Show me the change" }).click();
  await expect(page.getByText("Warmer light on the tarts.")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Apply (about US$0.13)" }).click();
  await expect(page.getByText("Version 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Use the previous version" })).toBeVisible();
  expect(sent()).toMatchObject({ kind: "edit_image", instruction: "Warmer morning light" });
  // ADR-0054: the two versions side by side, with what changed.
  await page.getByRole("button", { name: "Compare" }).click();
  await expect(page.getByRole("img", { name: "Version 1, before the change" })).toBeVisible();
  await expect(page.getByRole("img", { name: "Version 2, now" })).toBeVisible();
  await expect(page.getByText("What changed: Warmer morning light")).toBeVisible();
  await expectAccessible(page);
  const [before, now] = await Promise.all([page.getByRole("img", { name: "Version 1, before the change" }).boundingBox(), page.getByRole("img", { name: "Version 2, now" }).boundingBox()]);
  const narrow = (page.viewportSize()?.width ?? 1280) < 640;
  expect(narrow ? now!.y > before!.y : Math.abs(now!.y - before!.y) < 2).toBe(true); // stacked on a phone, side by side wider

  await page.getByRole("button", { name: "Approve for the client" }).click();
  await expect(page.getByText(/Approved by the team/)).toBeVisible();

});

test("generate a post from an idea when there is no photo, with the cost shown first", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/posts/new/?client=c1");
  await expect(page.getByRole("radio", { name: /Generate an image/ })).toBeChecked();
  await expect(page.getByRole("heading", { name: "Picture", exact: true })).toBeVisible();
  await page.getByLabel("What should the image show?").fill("Our pineapple tarts on a Tiong Bahru kitchen counter, morning light");
  await page.getByRole("button", { name: "tarts.jpg" }).click(); // a product reference
  await page.getByLabel("Headline").fill("Pineapple tarts, rolled by hand");
  await page.getByRole("radio", { name: /Draft/ }).check();
  await expect(page.getByText(/About US\$0\.05 on the agency's account/)).toBeVisible(); // 2 formats × $0.026
  await expectAccessible(page);
  await page.getByRole("button", { name: "Make 2 posts" }).click();
  await expect(page.getByRole("heading", { name: "Pineapple tarts, rolled by hand" })).toBeVisible();
  expect(sent()).toMatchObject({
    source: "generate",
    file_id: null,
    purpose: "draft",
    product_file_ids: ["f1"],
    funding_source: "agency",
    idea: "Our pineapple tarts on a Tiong Bahru kitchen counter, morning light",
  });
});

test("a carousel: frames with their own pictures and text, then shown as a swipeable set", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/posts/new/?client=c1&file=f1");
  await page.getByRole("radio", { name: /Carousel/ }).check();
  const frames = page.getByRole("list", { name: "Frames" });
  await expect(frames.getByRole("heading", { name: /^Frame \d$/ })).toHaveCount(3);
  await page.getByRole("button", { name: "Remove frame 3" }).click();
  await page.locator("#f0-headline").fill("Three new tarts");
  await page.locator("#f1-idea").fill("The pistachio tart, cut open, on a marble counter");
  await page.locator("#f1-headline").fill("Pistachio, rolled by hand");
  await expect(page.getByRole("checkbox", { name: /Story or reel cover/ })).toBeDisabled();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Make the carousel (2 frames × 1)" }).click();
  await expect(page.getByRole("heading", { name: "Carousel, 4:5" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Frames, 4:5" }).locator(":scope > li")).toHaveCount(2);
  await expect(page.getByText("No frame has a button")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await expectAccessible(page);
  expect(sent()).toMatchObject({
    ratios: ["4:5"],
    frames: [
      { source: "photo", file_id: "f1", role: "cover", text: { headline: "Three new tarts" } },
      { source: "generate", idea: "The pistachio tart, cut open, on a marble counter", role: "body" },
    ],
  });
});

test("a short video from a finished picture, with the price shown first", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/posts/view/?id=p1");
  await expect(page.getByText("1 ready, 1 need attention")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: "Make a short video" }).first().click();
  await page.getByLabel("How should it move?").fill("Steam rises from the tarts; a slow push in");
  // The cheaper draft model unless someone ticks final quality (cost, ADR-0044); the price is Higgsfield's.
  await expect(page.getByRole("button", { name: "Make it (US$0.50)" })).toBeVisible();
  await expect(page.getByText("Higgsfield's price: US$0.50 for 5 seconds with Kling 3.0 Standard.")).toBeVisible();
  await page.getByLabel(/Final quality/).check();
  await expect(page.getByRole("button", { name: "Make it (US$0.75)" })).toBeVisible();
  await expect(page.getByText("Higgsfield's price: US$0.75 for 5 seconds with Kling 2.6 Pro.")).toBeVisible();
  await page.getByLabel("Length").selectOption("10");
  await expect(page.getByRole("button", { name: "Make it (US$1.50)" })).toBeVisible();
  await page.getByLabel("Generated sound").check(); // sound changes Higgsfield's price
  await expect(page.getByRole("button", { name: "Make it (US$3.00)" })).toBeVisible();
  await page.getByLabel("Generated sound").uncheck();
  await page.getByLabel("Length").selectOption("5");
  await page.getByLabel(/Final quality/).uncheck();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Make it (US$0.50)" }).click();
  await expect(page.getByLabel("A 5-second clip")).toBeVisible();
  expect(sent()).toEqual({ motion: "Steam rises from the tarts; a slow push in", duration: 5, purpose: "draft", sound: false });
});

test("a picture that could not be made says so, with no endless spinner, and can be made again from another photo", async ({ page }) => {
  const sent = await mockApi(page, { lostPhoto: true });
  await page.goto("/posts/view/?id=p1");
  await expect(page.getByText("Not made")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/missing from file storage/)).toBeVisible();
  // ADR-0070: the error says how to fix it, links to the fix, and offers Ask Athena.
  await expect(page.getByText("How to fix it")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the client's files" })).toHaveAttribute("href", /#files$/);
  const asked = page.waitForRequest((r) => r.url().endsWith("/api/assistant/chat"));
  await page.getByRole("button", { name: "Ask Athena" }).click();
  expect(((await asked).postDataJSON() as { message: string }).message).toMatch(/missing from file storage.*how do I fix it/s);
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await expect(drawer.getByText("The photo's file was lost on a redeploy.")).toBeVisible();
  await drawer.getByRole("button", { name: "Close the assistant" }).click();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await page.getByRole("button", { name: "Use another photo" }).click();
  await expect(page.getByRole("list", { name: "The client's photos" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Use tarts.jpg" }).click();
  await expect(page.getByText("Not made")).toHaveCount(0);
  expect(sent()).toEqual({ photo_file_id: "f1" });
});

test("a generated picture can be made again, with the cost shown first", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/posts/view/?id=p1");
  const again = page.getByRole("button", { name: "Regenerate", exact: true });
  await expect(again).toHaveCount(1); // only the generated picture; the client's own photo has nothing to regenerate
  await again.click();
  const ask = page.getByRole("group", { name: "Regenerate the picture" });
  await expect(ask.getByText(/Make a fresh picture from the post's idea/)).toBeVisible();
  await expect(ask.getByText(/About US\$0\.13 on the agency's account/)).toBeVisible();
  await expectAccessible(page);
  await ask.getByRole("button", { name: "Regenerate (about US$0.13)" }).click();
  await expect.poll(() => sent()).toEqual({ regenerate: "i2" });
});

test("a stopped shot of a reel is made again on its own, with the price shown first", async ({ page }) => {
  let retried = false;
  const shot = (index: number, state: string, error: string | null = null) => ({
    index,
    source_item_id: `k1-${index}`,
    clip_id: `v${index}${retried && index === 1 ? "b" : ""}`,
    state,
    duration: 5,
    motion: `Slow push in on frame ${index + 1}`,
    error,
    can_retry: state === "needs_attention",
  });
  const step = (name: string, status: string, note: string, cost: number) => ({ step: name, status, note, items: [], ai_calls: 0, cost_usd: cost, done: 0, total: 0 });
  const reel = () => ({
    id: "r1",
    state: retried ? "waiting" : "needs_attention",
    ratio: "4:5",
    transition: "cut",
    shots: [shot(0, "ready"), retried ? shot(1, "rendering") : shot(1, "needs_attention", "Higgsfield could not make this video (nsfw)")],
    error: retried ? null : "The reel was not put together because shot 2 (Higgsfield could not make this video (nsfw)). Try those shots again from the reel; the other shots are kept, and the reel is joined when they are done.",
    steps: [
      step("shot.0", "succeeded", "", 0.75),
      retried ? step("shot.1", "running", "Higgsfield is making the clip: a few minutes, no need to wait here.", 0.75) : step("shot.1", "failed", "Higgsfield could not make this video (nsfw)", 0),
    ],
    checks: [],
  });
  await mockApi(page);
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/posts/k1") return route.fulfill(json(200, { ...CAROUSEL, reels: [reel()] }));
    if (path === "/api/reels") return route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" }));
    if (path === "/api/posts/k1/reels/r1/shots/1/retry/price") return route.fulfill(json(200, { index: 1, duration: 5, usd: 0.75, label: "Kling 3.0 Standard", funding_source: "agency", priced_by: "Higgsfield" }));
    if (path === "/api/posts/k1/reels/r1/shots/1/retry") {
      retried = true;
      return route.fulfill(json(202, reel()));
    }
    return route.fallback();
  });
  await page.goto("/posts/view/?id=k1");
  const stopped = page.getByRole("group", { name: "Shot 2 stopped" });
  await expect(stopped.getByText(/nsfw/)).toBeVisible();
  await expect(stopped.getByText(/Higgsfield's price for this shot: US\$0\.75/)).toBeVisible();
  await expect(page.getByRole("group", { name: "Shot 1 stopped" })).toHaveCount(0); // only the shot that stopped
  await expectAccessible(page);
  await stopped.getByRole("button", { name: "Try this shot again (US$0.75)" }).click();
  await expect(page.getByRole("group", { name: "Shot 2 stopped" })).toHaveCount(0);
  await expect(page.getByText(/Higgsfield is making the clip/).first()).toBeVisible();
});

test("a reel whose frame changed later is marked out of date and kept, not remade", async ({ page }) => {
  const shot = (index: number, outOfDate: boolean) => ({ index, source_item_id: `k1-${index}`, clip_id: `v${index}`, state: "ready", duration: 5, motion: `Slow push in on frame ${index + 1}`, error: null, can_retry: false, out_of_date: outOfDate });
  const reel = {
    id: "r1",
    state: "ready",
    ratio: "4:5",
    transition: "cut",
    shots: [shot(0, false), shot(1, true)],
    url: "/reel.mp4",
    duration: 10,
    cost_usd: 1.5,
    error: null,
    steps: [],
    checks: [],
    out_of_date: ["Shot 2: its frame has changed since the shot was made."],
  };
  await mockApi(page);
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/posts/k1") return route.fulfill(json(200, { ...CAROUSEL, reels: [reel] }));
    if (path === "/api/reels") return route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" }));
    return route.fallback();
  });
  await page.goto("/posts/view/?id=k1");
  const note = page.getByRole("status", { name: "Reel out of date" });
  await expect(note.getByText("Shot 2: its frame has changed since the shot was made.")).toBeVisible();
  await expect(note.getByText(/nothing is remade on its own/)).toBeVisible();
  await expect(page.getByLabel("The finished reel, without sound")).toBeVisible(); // the old reel is kept
  await expectAccessible(page);
});
