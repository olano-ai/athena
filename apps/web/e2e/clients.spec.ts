import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };

type Client = {
  auto_gate1?: boolean;
  auto_gate1_hours?: number;
  auto_gate2?: boolean;
  auto_regenerate?: boolean;
  id: string;
  name: string;
  website_url: string | null;
  instagram: string | null;
  facebook: string | null;
  notes: string | null;
  round_allowance: number;
  round_outcome: string;
  archived: boolean;
  created_by: string | null;
  created_at: string;
  files: number;
};

/** A fake clients and files API with the same rules as the core service. */
const STALE = {
  work_item_id: "w1",
  run_id: "r1",
  campaign_id: "k1",
  campaign_name: "CNY tarts",
  post_set_id: null,
  label: "Pineapple tarts, rolled by hand",
  ratio: "4:5",
  frame_index: 0,
  url: null,
  causes: [{ key: "palette", label: "Brand colours changed", action: "regenerate" }],
  cost_usd: 0.134,
  funding_source: "agency",
};

const FAMILIES = [
  { name: "bottom-scrim", version: "1.0", label: "Bottom scrim", description: "", ratios: ["4:5", "1:1"], used_this_month: 3 },
  { name: "polaroid", version: "1.0", label: "Polaroid", description: "", ratios: ["4:5"], used_this_month: 0 },
  { name: "side-split", version: "1.0", label: "Side split", description: "", ratios: ["4:5", "9:16"], used_this_month: 1 },
];

async function mockApi(page: Page, opts: { stale?: boolean } = {}) {
  let kit: { version: number | null; kit: { base_version: string; excluded: string[]; defaults: Record<string, string>; signature: string | null }; max_share: number; client_id: string } = {
    client_id: "c1",
    version: null,
    kit: { base_version: "1", excluded: [], defaults: {}, signature: null },
    max_share: 0.4,
  };
  const sent: unknown[] = [];
  let stale = opts.stale ? [STALE, { ...STALE, work_item_id: "w2", label: "Tart tins for gifting", campaign_name: "CNY gifts", campaign_id: "k2" }] : [];
  const outOfDate = () => ({
    client_id: "c1",
    library_version: 3,
    items: stale,
    groups: stale.length ? [{ key: "palette", label: "Brand colours changed", count: stale.length, cost_usd: 0.134 * stale.length }] : [],
    total_usd: Math.round(0.134 * stale.length * 100) / 100,
    by_funding: { agency: Math.round(0.134 * stale.length * 100) / 100 },
    kept: 2 - stale.length > 0 && opts.stale ? 2 - stale.length : 0,
  });
  let rivals: { competitors: { competitors: { name: string }[] }; posts: unknown; state: string | null; error: string | null; steps?: unknown[]; analyses?: unknown; landscape?: unknown; reels?: unknown; sites?: unknown; client_social?: unknown[] } = {
    competitors: { competitors: [] },
    posts: null,
    state: null,
    error: null,
  };
  const clients: Client[] = [];
  const files: Record<string, unknown>[] = [];
  const photo = (n: number) => `http://127.0.0.1:4173/api/mock-photo/${n}.png`;
  const suggestions = [
    { url: photo(1), source: "instagram", found_on: "https://www.instagram.com/p/P1/", caption: "Fresh tarts", imported: false },
    { url: photo(2), source: "instagram", found_on: "https://www.instagram.com/p/P2/", caption: "Behind the counter", imported: false },
    { url: photo(3), source: "website", found_on: "https://kampongcrumb.sg/", caption: "Shop front", imported: false },
  ];
  const json = (status: number, body?: unknown) => ({
    status,
    contentType: "application/json",
    body: body === undefined ? "" : JSON.stringify(body),
  });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/clients" && req.method() === "GET") return route.fulfill(json(200, clients));
    if (path === "/api/clients" && req.method() === "POST") {
      const body = req.postDataJSON() as Partial<Client>;
      if (clients.some((c) => c.name.toLowerCase() === body.name?.toLowerCase()))
        return route.fulfill(json(409, { detail: `There is already a client called ${body.name}.` }));
      const c: Client = {
        id: `c${clients.length + 1}`,
        name: body.name!,
        website_url: body.website_url ?? null,
        instagram: body.instagram ?? null,
        facebook: body.facebook ?? null,
        notes: null,
        round_allowance: body.round_allowance ?? 2,
        round_outcome: body.round_outcome ?? "billable",
        auto_gate1: false,
        auto_gate1_hours: 24,
        auto_gate2: false,
        auto_regenerate: false,
        archived: false,
        created_by: "ada@agency.example (Ada)",
        created_at: "2026-11-07T12:00:00Z",
        files: 0,
      };
      clients.push(c);
      return route.fulfill(json(201, c));
    }
    if (path === "/api/team/people") return route.fulfill(json(200, [{ id: "u1", display_name: "Sam" }, { id: "u2", display_name: "Pat" }]));
    if (path.endsWith("/competitors/reference")) {
      sent.push(req.postDataJSON());
      return route.fulfill(json(201, { id: "ref1", filename: "Tiong Bahru Bakery reference.png", kind: "image", mime: "image/png", size: 10, purpose: "brand", refs: [], preview: "", rights_attested: false, tags: ["competitor reference"], uploaded_by: "x", created_at: "2026-11-08T12:00:00Z" }));
    }
    let m = path.match(/^\/api\/clients\/(\w+)$/);
    if (m) {
      const c = clients.find((x) => x.id === m![1]);
      if (!c) return route.fulfill(json(404, { detail: "No such client." }));
      if (req.method() === "PATCH") {
        sent.push(req.postDataJSON());
        Object.assign(c, req.postDataJSON());
      }
      return route.fulfill(json(200, c));
    }
    if (/^\/api\/clients\/\w+\/layout-kit\/preview\/[\w-]+$/.test(path)) {
      return route.fulfill({ status: 200, contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64") });
    }
    if (/^\/api\/clients\/\w+\/layout-kit$/.test(path)) {
      if (req.method() === "PUT") {
        const body = req.postDataJSON() as { excluded: string[]; defaults: Record<string, string>; signature: string | null };
        sent.push(body);
        kit = { ...kit, version: (kit.version ?? 0) + 1, kit: { base_version: "1", ...body } };
      }
      return route.fulfill(json(200, { ...kit, families: FAMILIES.map((f) => ({ ...f, excluded: kit.kit.excluded.includes(f.name) })) }));
    }
    if (/^\/api\/clients\/\w+\/competitors$/.test(path)) {
      if (req.method() === "PUT") {
        sent.push(req.postDataJSON());
        rivals = { ...rivals, competitors: req.postDataJSON() };
      }
      return route.fulfill(json(200, rivals));
    }
    if (/^\/api\/clients\/\w+\/competitors\/suggest$/.test(path)) {
      return route.fulfill(
        json(200, {
          searched: ["Kampong Crumb competitors Singapore"],
          dropped: 1,
          errors: [],
          suggestions: [{ name: "Tiong Bahru Bakery", website: "https://tiongbahrubakery.com", instagram: "@tiongbahrubakery", why: "Hand-made pastries in the same neighbourhood.", sources: ["https://tiongbahrubakery.com/"] }],
        }),
      );
    }
    if (/^\/api\/clients\/\w+\/competitors\/collect$/.test(path)) {
      const [first] = rivals.competitors.competitors;
      rivals = {
        ...rivals,
        state: "ready",
        client_social: [{ name: "Kampong Crumb", platform: "instagram", handle: "@kampongcrumb", url: "https://www.instagram.com/kampongcrumb/", read_ok: true, followers: 2000, posts: [], median_er: 0.025 }],
        analyses: { skipped: 0, posts: [{ post_id: "c1p1", competitor: first!.name, url: "https://www.instagram.com/p/1", er: 0.0242, hook: "Fresh at 7am", hook_mechanism: "a time", topic: "bakes", narrative: "", format: "single image", series: "", setting: "", subject: "", visual_style: "", product_placement: "", voice: "informational", pillar: "promotional", emotion: "craving" }] },
        landscape: { checked_at: "2026-11-08", dropped: 1, competitors: [], works: [{ text: "Morning timing", post_ids: ["c1p1"] }], white_space: [{ text: "Nobody shows the bakers", post_ids: ["c1p1"] }], stand_apart: [] },
        reels: {
          skipped: 0,
          note: "Reels marked as watched were broken down from the video with its sound, the caption and the team's notes; the others from the cover picture, caption and notes only (the video could not be read).",
          reels: [
            { post_id: "c1p2", competitor: first!.name, url: "https://www.instagram.com/p/2", er: 0.05, er_by: "views", watched_video: true, hook_text: "The 4am alarm", hook_visual: "", opening_shot: "", on_screen_text: ["4am"], voiceover: "", scenes: [], cta: "", style: "", why_hook_works: "", adaptations: ["Film the first tray"] },
            { post_id: "c1p3", competitor: first!.name, url: "https://www.instagram.com/p/3", er: 0.04, er_by: "views", watched_video: false, hook_text: "Fresh out", hook_visual: "", opening_shot: "", on_screen_text: [], voiceover: "", scenes: [], cta: "", style: "", why_hook_works: "", adaptations: [] },
          ],
        },
        steps: [{ step: "social.collect", status: "succeeded", started_at: "2026-11-08T08:00:00Z", finished_at: "2026-11-08T08:00:30Z", done: 1, total: 1, note: "Reading 1 competitors' public pages", items: ["Tiong Bahru Bakery: 1 posts"], ai_calls: 0, cost_usd: 0.01 }],
        posts: {
          checked_at: "2026-11-08",
          competitors: [
            { name: first!.name, platform: "instagram", handle: "@tiongbahrubakery", url: "https://www.instagram.com/x", read_ok: true, followers: 12400, posts: [{ url: "https://www.instagram.com/p/1", image_url: "https://cdn.example.test/p1.jpg", likes: 300, er: 0.0242, er_basis: ["likes"] }], median_er: 0.0242, top_post_url: "https://www.instagram.com/p/1" },
            { name: first!.name, platform: "xiaohongshu", handle: "https://www.xiaohongshu.com/user/profile/tbb", url: "https://www.xiaohongshu.com/user/profile/tbb", read_ok: false, note: "Not read automatically yet; kept with your notes.", posts: [] },
          ],
        },
        sites: {
          checked_at: "2026-11-08",
          sites: [
            {
              name: first?.name ?? "Competitor",
              website: "https://tiongbahrubakery.com/",
              read_ok: true,
              note: "Read 4 pages; 2 products found",
              pages_read: 4,
              products: [
                { name: "Kouign-amann", url: "https://tiongbahrubakery.com/kouign-amann", price: "$4.80", image: null, description: null },
                { name: "Croissant", url: "https://tiongbahrubakery.com/croissant", price: "$3.60", image: null, description: null },
              ],
              analysis: {
                positioning: "French-style bakery for neighbourhood regulars.",
                audience: "Young professionals",
                price_position: "premium",
                offers: ["Free delivery over $50"],
                campaigns: ["Mid-Autumn mooncake collection"],
                tone: "Warm, short",
                proof_points: [],
                strengths: ["Strong signature product"],
                gaps: ["No local Singaporean flavours"],
                quotes: ["Baked fresh every morning"],
              },
            },
          ],
        },
      };
      return route.fulfill(json(202, rivals));
    }
    if (/^\/api\/clients\/\w+\/auto-digest$/.test(path))
      return route.fulfill(
        json(200, { client_id: "c1", days: 7, events: [{ at: "2026-11-07T10:00:00Z", what: "Approved Gate 1", detail: {} }], spent_estimate_usd: 0.6 }),
      );
    if (/^\/api\/clients\/\w+\/out-of-date$/.test(path)) return route.fulfill(json(200, outOfDate()));
    if (/^\/api\/clients\/\w+\/out-of-date\/regenerate$/.test(path)) {
      const body = req.postDataJSON() as { work_item_ids: string[] | null; confirm_total_usd: number };
      sent.push(body);
      const ids = body.work_item_ids ?? stale.map((s) => s.work_item_id);
      stale = stale.filter((s) => !ids.includes(s.work_item_id));
      return route.fulfill(json(202, { queued: ids.length, total_usd: body.confirm_total_usd, work_item_ids: ids }));
    }
    if (/^\/api\/clients\/\w+\/out-of-date\/keep$/.test(path)) {
      const body = req.postDataJSON() as { work_item_ids: string[]; reason: string };
      sent.push(body);
      stale = stale.filter((s) => !body.work_item_ids.includes(s.work_item_id));
      return route.fulfill(json(200, outOfDate()));
    }
    if (/^\/api\/clients\/\w+\/campaigns$/.test(path)) return route.fulfill(json(200, []));
    if (/^\/api\/clients\/\w+\/brand-library$/.test(path))
      return route.fulfill(json(200, { client_id: "c1", website_url: null, build: null, confirmed: null }));
    if (/^\/api\/mock-photo\/\d+\.png$/.test(path)) {
      return route.fulfill({ status: 200, contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64") });
    }
    if (/^\/api\/clients\/\w+\/media\/suggestions$/.test(path)) return route.fulfill(json(200, suggestions));
    m = path.match(/^\/api\/clients\/(\w+)\/media\/import$/);
    if (m && req.method() === "POST") {
      const body = req.postDataJSON() as { urls: string[]; rights_attested: boolean };
      if (!body.rights_attested) return route.fulfill(json(422, { detail: "Confirm the client owns or licensed these photos before importing them." }));
      const results = body.urls.map((url) => {
        const s = suggestions.find((x) => x.url === url)!;
        s.imported = true;
        const f = {
          id: `f${files.length + 1}`,
          filename: `${s.source}-photo.jpg`,
          kind: "image",
          mime: "image/jpeg",
          size: 204800,
          purpose: "media",
          refs: [],
          preview: "",
          rights_attested: true,
          shows_people: null,
          people_consent: false,
          tags: [`from ${s.source}`],
          thumb_url: url,
          source_url: url,
          uploaded_by: "ada@agency.example (Ada)",
          created_at: "2026-11-08T12:00:00Z",
        };
        files.unshift(f);
        return { url, status: "imported", file_id: f.id };
      });
      return route.fulfill(json(200, { imported: results.length, results }));
    }
    m = path.match(/^\/api\/clients\/(\w+)\/files$/);
    if (m && req.method() === "GET") return route.fulfill(json(200, files));
    if (m && req.method() === "POST") {
      const body = req.postDataBuffer()?.toString("latin1") ?? "";
      const filename = body.match(/filename="([^"]+)"/)?.[1] ?? "file";
      const purpose = body.match(/name="purpose"\r\n\r\n(\w+)/)?.[1] ?? "brief";
      const f = {
        id: `f${files.length + 1}`,
        filename,
        kind: filename.endsWith(".eml") ? "email" : "text",
        mime: "text/plain",
        size: 2048,
        purpose,
        refs: ["Email"],
        preview: "Hi team, for Chinese New Year we would like a pineapple tart hamper campaign",
        rights_attested: false,
        shows_people: /name="shows_people"\r\n\r\ntrue/.test(body) ? true : null,
        people_consent: /name="people_consent"\r\n\r\ntrue/.test(body),
        uploaded_by: "ada@agency.example (Ada)",
        created_at: "2026-11-07T12:00:00Z",
      };
      files.unshift(f);
      clients.find((x) => x.id === m![1])!.files += 1;
      return route.fulfill(json(201, f));
    }
    m = path.match(/^\/api\/files\/(\w+)$/);
    if (m && req.method() === "PATCH") {
      const f = files.find((x) => x.id === m![1])!;
      Object.assign(f, req.postDataJSON());
      return route.fulfill(json(200, f));
    }
    if (m && req.method() === "DELETE") {
      files.splice(
        files.findIndex((f) => f.id === m![1]),
        1,
      );
      return route.fulfill({ status: 204 });
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("add a client, edit its details, and upload a brief", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/clients/");
  await expect(page.getByText("No clients yet")).toBeVisible();
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Kampong Crumb");
  await page.getByLabel("Website").fill("kampongcrumb.sg");
  await page.getByLabel("Instagram").fill("@kampongcrumb");
  await expectAccessible(page);
  await page.locator("form").getByRole("button", { name: "Add client" }).click();

  const card = page.getByRole("main").getByRole("link", { name: /Kampong Crumb/ });
  await expect(card).toContainText("kampongcrumb.sg");
  await expect(card).toContainText("0 files · 2 revision rounds included");

  // A duplicate name is refused with a readable message.
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("kampong crumb");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await expect(page.getByText("There is already a client called kampong crumb.")).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();

  await card.click();
  await expect(page.getByRole("heading", { name: "Kampong Crumb", level: 1 })).toBeVisible();
  await page.getByLabel("Revision rounds included per campaign").fill("3");
  await page.getByLabel("Beyond that, by default").selectOption("include");
  await page.getByLabel("What the client reviews").selectOption("gate_1_and_2");
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide).toBeLessThanOrEqual(0); // a wide control here once rescaled the phone view
  await page.getByRole("group", { name: /Also posts in/ }).getByLabel("Chinese").check(); // ADR-0041
  // ADR-0072: other links on any platform.
  const other = page.getByRole("group", { name: "Other links" });
  await other.getByRole("button", { name: "Add a link" }).click();
  await other.getByLabel("the client link 1 address").fill("https://www.xiaohongshu.com/user/profile/kc");
  await other.getByLabel("the client link 1 note").fill("Chinese-speaking customers");
  await expect(other.getByLabel("the client link 1 platform")).toHaveValue("xiaohongshu");
  // ADR-0042: who holds the team's check and who chases the client.
  await page.getByRole("group", { name: "The team's check" }).getByLabel("Sam").check();
  await page.getByRole("group", { name: "Chasing the client's review" }).getByLabel("Pat").check();
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  expect(sent.at(-1)).toMatchObject({
    stage_assignees: { internal: ["u1"], client: ["u2"] },
    languages: ["zh"],
    links: [{ platform: "xiaohongshu", url: "https://www.xiaohongshu.com/user/profile/kc", label: "", note: "Chinese-speaking customers" }],
  });

  // Photos need the rights confirmation before anything can be uploaded.
  await page.getByRole("radio", { name: /Photos and videos/ }).check();
  await expect(page.getByRole("button", { name: "Choose files", exact: true })).toBeDisabled();
  await page.getByRole("checkbox", { name: /The client owns these/ }).check();
  await expect(page.getByRole("button", { name: "Choose files", exact: true })).toBeEnabled();

  await page.getByRole("radio", { name: /A client brief/ }).check();
  await page.getByLabel("Choose files to upload").setInputFiles({
    name: "Fwd CNY plans.eml",
    mimeType: "message/rfc822",
    buffer: Buffer.from("Subject: CNY\n\nHi team, for Chinese New Year we would like a hamper campaign."),
  });
  await expect(page.getByRole("status").filter({ hasText: "Added Fwd CNY plans.eml: read Email." })).toBeVisible();
  const row = page.getByRole("listitem").filter({ hasText: "Fwd CNY plans.eml" });
  await expect(row).toContainText("A client brief · 2 KB · 1 part read");
  await row.getByRole("button", { name: "Text" }).click();
  await expect(row).toContainText("pineapple tart hamper");
  await expectAccessible(page);

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await row.getByRole("button", { name: "Delete Fwd CNY plans.eml" }).click();
  await row.getByRole("button", { name: "Yes, delete it" }).click();
  await expect(page.getByText("No files yet.")).toBeVisible();
});

test("photos from Instagram and the website are imported after the rights confirmation", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Kampong Crumb");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Kampong Crumb/ }).click();
  await page.getByRole("button", { name: /Find photos/ }).click();
  const finder = page.getByRole("region", { name: "Find photos" });
  await expect(finder.getByRole("heading", { name: /Instagram/ })).toBeVisible();
  await expect(finder.getByRole("heading", { name: /Website/ })).toBeVisible();
  await finder.getByRole("checkbox", { name: "Import Fresh tarts" }).check();
  await finder.getByRole("checkbox", { name: "Import Shop front" }).check();
  const go = finder.getByRole("button", { name: "Import 2 photos" });
  await expect(go).toBeDisabled(); // ADR-0069: not before a person confirms the rights
  await finder.getByRole("checkbox", { name: /owns or licensed the selected photos/ }).check();
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await go.click();
  await expect(finder.getByRole("status").filter({ hasText: "2 imported." })).toBeVisible();
  await expect(finder.getByText("In the library")).toHaveCount(2);
  await expect(finder.getByRole("checkbox", { name: "Import Fresh tarts" })).toBeDisabled();
  await expect(page.getByText(/No photos yet/)).toHaveCount(0);
});

test("photos appear in the media library and can be tagged", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Kampong Crumb");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Kampong Crumb/ }).click();
  await expect(page.getByText(/No photos yet/)).toBeVisible();
  await page.getByRole("radio", { name: /Photos and videos/ }).check();
  await page.getByRole("checkbox", { name: /The client owns these/ }).check();
  // ADR-0024: people in a photo need their consent before AI edits or animates it.
  await page.getByRole("checkbox", { name: /show people who can be recognised/ }).check();
  await expect(page.getByRole("checkbox", { name: /The people shown agreed to AI-edited/ })).not.toBeChecked();
  await page.getByLabel("Choose files to upload").setInputFiles({ name: "shopfront.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  const tags = page.getByLabel("Tags for shopfront.txt");
  await tags.fill("shopfront, outlet");
  await tags.blur();
  await expect(page.getByText("Saved")).toBeVisible();
  await expect(page.getByText("shopfront.txt · shows people")).toBeVisible();
  const consent = page.getByRole("checkbox", { name: "The people shown agreed to AI edits and video" });
  await expect(consent).not.toBeChecked();
  await consent.check();
  await expect(consent).toBeChecked();
  await expectAccessible(page);
});

test("the Facebook and Instagram connection lists the permissions for reading and publishing", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Kampong Crumb");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Kampong Crumb/ }).click();
  const help = page.getByText("Which permissions does the token need?");
  await help.scrollIntoViewIfNeeded();
  await help.click();
  for (const p of ["pages_show_list", "pages_read_engagement", "instagram_basic", "instagram_manage_insights", "instagram_content_publish", "pages_manage_posts", "business_management"]) {
    await expect(page.locator("details").getByText(p, { exact: true })).toBeVisible();
  }
  await expectAccessible(page);
});

test("an unknown client id shows a clear message", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/view/?id=nope");
  await expect(page.getByText("No such client.")).toBeVisible();
});

test("pictures left out of date by a brand change: keep one, regenerate the rest after seeing the cost", async ({ page }) => {
  const sent = await mockApi(page, { stale: true });
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Tiong Bahru Bakery");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Tiong Bahru Bakery/ }).click();
  await expect(page.getByRole("heading", { name: "Out of date" })).toBeVisible();
  await expect(page.getByText("Brand colours changed: 2")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("checkbox", { name: /Tart tins for gifting/ }).check();
  await page.getByRole("button", { name: "Keep as is" }).click();
  await page.getByLabel(/Why keep it/).fill("The client approved this version");
  await page.getByRole("button", { name: "Keep as is" }).click();
  await expect(page.getByText("Tart tins for gifting")).toBeHidden();
  expect(sent.at(-1)).toEqual({ work_item_ids: ["w2"], reason: "The client approved this version" });

  await page.getByRole("button", { name: "Regenerate all (US$0.13)" }).click();
  await expect(page.getByText(/Regenerate all 1 picture for up to/)).toBeVisible();
  await page.getByRole("button", { name: "Confirm, up to US$0.13" }).click();
  await expect(page.getByText(/1 picture is being made again/)).toBeVisible();
  expect(sent.at(-1)).toEqual({ work_item_ids: null, confirm_total_usd: 0.13 });
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});

test("auto mode is off until switched on per client, with what it did listed", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("GoodCool Aircon");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /GoodCool Aircon/ }).click();
  await expect(page.getByRole("heading", { name: "Auto mode" })).toBeVisible();
  const gate1 = page.getByRole("checkbox", { name: /Approve Gate 1 after a waiting time/ });
  await expect(gate1).not.toBeChecked();
  await gate1.click();
  await expect(page.getByLabel("Hours to wait before approving Gate 1")).toHaveValue("24");
  expect(sent.at(-1)).toEqual({ auto_gate1: true });
  await page.getByLabel("Hours to wait before approving Gate 1").selectOption("48");
  await expect(page.getByLabel("Hours to wait before approving Gate 1")).toHaveValue("48");
  await expect.poll(() => sent.at(-1)).toEqual({ auto_gate1_hours: 48 });
  await expect(page.getByText("Approved Gate 1")).toBeVisible();
  await expectAccessible(page);
});

test("a client's layout kit: leave out a template, set a default and a signature", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Love, Bonito");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Love, Bonito/ }).click();
  await expect(page.getByRole("heading", { name: "Layout kit" })).toBeVisible();
  await expect(page.getByText("4:5, 1:1 · 3 this month")).toBeVisible();
  // ADR-0040: each template previews with this client's brand.
  await expect(page.getByRole("img", { name: /Polaroid with this client's brand/ })).toHaveCount(0); // not until asked
  await page.getByRole("button", { name: "Show each template with this client's brand" }).click();
  const preview = page.getByRole("img", { name: /Polaroid with this client's brand/ });
  await expect(preview).toBeVisible();
  await expect.poll(() => preview.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0); // wait for it to load
  await page.getByRole("checkbox", { name: /Polaroid/ }).uncheck();
  await page.getByLabel("Default for carousels").selectOption("side-split");
  await page.getByLabel("Signature template").selectOption("bottom-scrim");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save the kit" }).click();
  await expect(page.getByText(/Version 1\. New plans use these templates\./)).toBeVisible();
  expect(sent.at(-1)).toEqual({ base_version: "1", excluded: ["polaroid"], defaults: { carousel: "side-split" }, signature: "bottom-scrim" });
  // A designer adapts a template with extra CSS, previews it, then saves it into the kit.
  await page.getByText(/^Designer CSS/).click();
  await page.getByLabel(/Extra CSS for/).fill("[data-slot=headline] { text-transform: uppercase; }");
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByRole("img", { name: /with this CSS/ })).toBeVisible();
  await page.getByRole("button", { name: "Save the kit" }).click();
  await expect.poll(() => (sent.at(-1) as { overrides?: Record<string, string> } | undefined)?.overrides).toEqual({ "bottom-scrim": "[data-slot=headline] { text-transform: uppercase; }" });
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});

test("while a client's campaigns load, the page says so instead of 'No campaigns yet'", async ({ page }) => {
  await mockApi(page);
  let release: () => void = () => {};
  const held = new Promise<void>((r) => (release = r));
  await page.route(/\/api\/clients\/\w+\/campaigns/, async (route) => {
    await held; // a slow server
    await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
  });
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Slow Bakery");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Slow Bakery/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Loading this client's campaigns" })).toBeVisible();
  await expect(page.getByText(/No campaigns yet/)).toHaveCount(0);
  await expectAccessible(page);
  release();
  await expect(page.getByText(/No campaigns yet/)).toBeVisible();
});

test("competitors: add a handle, save the list and read their recent posts", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/clients/");
  await page.getByRole("button", { name: "Add client" }).first().click();
  await page.getByLabel("Client name").fill("Kampong Crumb");
  await page.locator("form").getByRole("button", { name: "Add client" }).click();
  await page.getByRole("main").getByRole("link", { name: /Kampong Crumb/ }).click();
  await expect(page.getByRole("heading", { name: "Competitors" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Read their recent posts/ })).toBeDisabled(); // nothing to read yet
  // ADR-0071: suggestions from a web search, added with one click.
  await page.getByRole("button", { name: /Suggest competitors/ }).click();
  const suggested = page.getByRole("region", { name: "Suggested competitors" });
  await expect(suggested.getByText("Hand-made pastries in the same neighbourhood.")).toBeVisible();
  await suggested.getByRole("button", { name: "Add" }).click();
  await expect(suggested.getByRole("button", { name: "Added" })).toBeDisabled();
  await expect(page.getByLabel("Competitor 1 website")).toHaveValue("https://tiongbahrubakery.com");
  // Every link field can be copied or opened in a new tab.
  const site = page.getByLabel("Competitor 1 website").locator("xpath=..");
  await expect(site.getByRole("link", { name: "Open link in a new tab" })).toHaveAttribute("href", "https://tiongbahrubakery.com");
  await expect(site.getByRole("link", { name: "Open link in a new tab" })).toHaveAttribute("target", "_blank");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await site.getByRole("button", { name: "Copy link" }).click();
  await expect(site.getByRole("button", { name: "Link copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("https://tiongbahrubakery.com");
  // ADR-0072: any other links, on any platform, and what the team noticed.
  const card = page.getByRole("list", { name: "Competitors" });
  await expect(card.getByLabel("Tiong Bahru Bakery link 1 address")).toHaveValue("https://www.instagram.com/tiongbahrubakery/");
  await expect(card.getByLabel("Tiong Bahru Bakery link 1 platform")).toHaveValue("instagram");
  await card.getByRole("button", { name: "Add a link" }).click();
  await card.getByLabel("Tiong Bahru Bakery link 2 address").fill("https://www.xiaohongshu.com/user/profile/tbb");
  await expect(card.getByLabel("Tiong Bahru Bakery link 2 platform")).toHaveValue("xiaohongshu");
  await card.getByLabel("A note on Tiong Bahru Bakery").fill("Giveaway every Friday");
  await card.getByRole("button", { name: "Add note" }).click();
  await expect(card.getByRole("list", { name: "Notes on Tiong Bahru Bakery" })).toContainText("Giveaway every Friday");
  // ADR-0061: posts copied by hand, for an account Athena cannot read; a wrong link says how to fix it.
  await card.getByRole("button", { name: "Posts entered by hand for Tiong Bahru Bakery" }).click();
  const hand = page.getByRole("region", { name: "Posts entered by hand for Tiong Bahru Bakery" });
  await hand.getByRole("button", { name: "Add a post" }).click();
  await hand.getByLabel("Post 1 link").fill("https://shop.example.com/p/1");
  const wrong = page.getByText(/Tiong Bahru Bakery, post 1: the link must be an https link to the post on Instagram/);
  await expect(wrong).toBeVisible();
  await expect(page.getByRole("button", { name: "Save the list" })).toBeDisabled();
  await hand.getByLabel("Post 1 link").fill("https://www.tiktok.com/@tbb/video/1");
  await hand.getByLabel("Post 1 format").selectOption("video");
  await hand.getByLabel("Post 1 likes").fill("250");
  await hand.getByLabel("Post 1 views").fill("5000");
  await hand.getByLabel("Tiong Bahru Bakery followers on TikTok").fill("8000");
  await expect(wrong).toHaveCount(0);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save the list" }).click();
  await expect.poll(() => sent.at(-1)).toMatchObject({
    competitors: [
      {
        name: "Tiong Bahru Bakery",
        handle: "",
        website: "https://tiongbahrubakery.com",
        links: [
          { platform: "instagram", url: "https://www.instagram.com/tiongbahrubakery/", label: "", note: "" },
          { platform: "xiaohongshu", url: "https://www.xiaohongshu.com/user/profile/tbb", label: "", note: "" },
        ],
        observations: [{ text: "Giveaway every Friday", by: "", at: "" }],
        by_hand: {
          followers: { tiktok: 8000 },
          posts: [{ url: "https://www.tiktok.com/@tbb/video/1", format: "video", likes: 250, views: 5000 }],
        },
      },
    ],
  });
  const saved = sent.at(-1) as { competitors: { by_hand: { checked_at: string; posts: Record<string, unknown>[] } }[] };
  expect(saved.competitors[0]!.by_hand.checked_at).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(saved.competitors[0]!.by_hand.posts[0]).not.toHaveProperty("comments"); // blank stays unknown
  await page.getByRole("button", { name: /Read their recent posts/ }).click();
  const results = page.getByRole("list", { name: "What competitors post" });
  await expect(results.getByText(/12,400 followers · 1 recent posts · median engagement by followers 2\.42%/)).toBeVisible();
  await expect(results.getByRole("link", { name: "top post" })).toHaveAttribute("href", "https://www.instagram.com/p/1");
  // ADR-0060: a competitor's picture kept as a style reference for generated pictures.
  await results.getByRole("button", { name: /post 1 as a style reference/ }).click();
  await expect(results.getByText("kept as a style reference")).toBeVisible();
  expect(sent.at(-1)).toEqual({ post_url: "https://www.instagram.com/p/1" });
  await expect(results.getByText(/Xiaohongshu:/)).toBeVisible();
  await expect(page.getByRole("list", { name: "This client's own pages" })).toContainText("on Instagram: 2,000 followers · median engagement by followers 2.50%");
  await expect(results.getByText("Not read automatically yet; kept with your notes.")).toBeVisible();
  await expect(page.getByText("Read their pages")).toBeVisible(); // ADR-0067: the run's steps, not a spinner
  await expect(results.getByRole("link", { name: /Ads in Meta's Ad Library/ })).toHaveAttribute("href", /ads\/library.*country=SG.*q=Tiong%20Bahru%20Bakery/);
  const sites = page.getByRole("region", { name: "Competitors' websites and products" });
  await expect(sites.getByText("French-style bakery for neighbourhood regulars.")).toBeVisible();
  await expect(sites.getByText("No local Singaporean flavours")).toBeVisible();
  await expect(sites.getByRole("list", { name: "Tiong Bahru Bakery's products" })).toContainText("Kouign-amann · $4.80");
  // ADR-0061: the landscape, each point linked to the post that shows it.
  const land = page.getByRole("region", { name: "Competitor landscape" });
  await expect(land.getByRole("heading", { name: "What nobody owns" })).toBeVisible();
  await expect(land.getByText("Nobody shows the bakers")).toBeVisible();
  // ADR-0061: each broken-down reel says whether its video was watched or only its cover read.
  const reels = page.getByRole("region", { name: "Top reels broken down" });
  await expect(reels.getByText(/c1p2 · engagement .* · watched with its sound/)).toBeVisible();
  await expect(reels.getByText(/c1p3 · engagement .* · from the cover and caption/)).toBeVisible();
  await expect(land.getByRole("link", { name: "Tiong Bahru Bakery's post" }).first()).toHaveAttribute("href", "https://www.instagram.com/p/1");
  await expect(land.getByText(/1 posts studied; 1 point\(s\) left out because they cited no post/)).toBeVisible();
  await expectAccessible(page);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
});
