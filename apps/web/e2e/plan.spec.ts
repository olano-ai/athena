import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mN8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==";
const BRIEF = {
  campaign_name: { value: "Crombolonis", sources: [], verified: true },
  objective: { value: "Sell more Crombolonis in December", sources: [], verified: true },
  audience: null,
  offer: { value: "Buy 3 Crombolonis, get a FREE Kouign Amann", sources: [], verified: true },
  key_messages: [],
  mandatory: [],
  avoid: [],
  dates: [],
  channels: [],
  languages: ["en"],
  budget: null,
  tone: null,
  open_questions: [],
  answers: [],
};
const BASE = {
  id: "k1",
  client_id: "c1",
  client_name: "Tiong Bahru Bakery",
  name: "Crombolonis",
  status: "briefed",
  created_by: "ada@agency.example (Ada)",
  created_at: "2026-11-07T12:00:00Z",
  updated_at: "2026-11-07T12:00:00Z",
  brief_text: "",
  files: [],
  draft: null,
  reading: null,
  brief: BRIEF,
  brief_version: 1,
  assets: [],
};
const DIRS = {
  directions: [
    { lens: "product_hero", name: "Layers up close", big_idea: "Every Cromboloni is 27 layers of patience.", tone: "Warm", visual_direction: "Macro shots", sample_headlines: ["Three Crombolonis, one free Kouign Amann"], why_it_fits: "The product sells itself.", emotion: "warmth", message: "Good pastry takes patience." },
    { lens: "community", name: "Neighbourhood mornings", big_idea: "Tiong Bahru wakes up with us.", tone: "Friendly", visual_direction: "The queue at 8am", sample_headlines: [], why_it_fits: "" },
  ],
  note: "Product versus place.",
};
const plan = (state: string, extra: Record<string, unknown> = {}) => ({
  run_id: "r1",
  state,
  created_at: "2026-11-07T12:00:00Z",
  start: "2026-12-01",
  end: "2026-12-14",
  cost_usd: 0.42,
  error: null,
  directions: DIRS,
  concepts: [],
  estimate_usd: 0,
  ...extra,
});
const GATE1 = {
  strategy: { audience: "Pastry lovers", proposition: "Buy 3, the Kouign Amann is on us.", big_idea: "Layers", tone: "Warm", visual_direction: "Close", channels: [], kpis: [], pillars: ["product", "offer"], direction_name: "Layers up close", mandatory: [], avoid: [], offer: "Buy 3" },
  calendar: {
    start: "2026-12-01",
    end: "2026-12-14",
    slots: [{ id: "s01", date: "2026-12-01", channel: "instagram_feed", ratios: ["4:5"], moment: null, theme: "Meet the layers", pillar: "product" }],
    moments: ["2026-12-12 12.12 sales"],
    notes: ["tiktok needs video, which arrives in Phase 5; no slots made."],
  },
  concepts: [
    {
      concept: {
        slot_id: "s01",
        hook: "27 layers, and one is free",
        angle: "Show the layers, then the offer.",
        format: "carousel",
        frames: [
          { role: "cover", headline: "Three Crombolonis", subline: "", visual_note: "Client photo", media: "photo", photo_id: "p1" },
          { role: "offer", headline: "Kouign Amann on us", subline: "", visual_note: "A Kouign Amann on marble", media: "generate", photo_id: null },
        ],
        template_family: "brand-panel",
        cta: "Visit us",
        id: "c-1",
        date: "2026-12-01",
        channel: "instagram_feed",
        ratios: ["4:5"],
        notes: [],
      },
      copy: { concept_id: "c-1", placements: [{ placement: "instagram_feed", caption: "Three Crombolonis, a free Kouign Amann. While stocks last.", hashtags: ["#tiongbahrubakery"], alt_text: "Pastries" }], lint: [], rewritten: true },
      estimate_usd: 0.3,
      competitor_matches: [{ name: "Rival Bakes", url: "https://www.instagram.com/p/rival1/", excerpt: "Three Crombolonis and a free Kouign Amann", score: 0.8 }],
      picture_matches: [{ name: "Rival Bakes", url: "https://www.instagram.com/p/rival2/", excerpt: "Their picture", score: 0.91 }],
      photo_urls: { p1: PNG },
    },
  ],
  estimate_usd: 0.3,
};

const ALIGNMENT = {
  positioning: "The neighbourhood bakery that still laminates by hand.",
  brand_traits: ["warm"],
  audience: { who: "Tiong Bahru regulars", cares_about: [], where_they_scroll: [] },
  emotions: ["warmth", "fear of missing out"],
  avoid_emotions: ["guilt"],
  think: "The best morning starts here.",
  do: "Come before the trays run out.",
  stand_apart: "",
  edited_by: null,
};

// ADR-0061: the client's latest competitor read, whose findings a new plan can use.
const RIVALS = {
  competitors: { competitors: [{ name: "Kampong Crumb", platform: "instagram", handle: "@kampongcrumb" }] },
  posts: null,
  state: "ready",
  error: null,
  steps: [],
  landscape_id: "11111111-1111-4111-8111-111111111111",
  landscape: {
    checked_at: "2026-11-08",
    dropped: 0,
    competitors: [],
    works: [{ text: "Recipe carousels earn saves", post_ids: ["c1p1"] }],
    white_space: [{ text: "Nobody shows the 4am shift", post_ids: ["c1p2"] }],
    stand_apart: [],
  },
};
// ADR-0061: the social research panel reads these: the reads, and one read's evidence.
const OLDER = "22222222-2222-4222-8222-222222222222";
const READS = [
  { landscape_id: RIVALS.landscape_id, checked_at: "2026-11-08", created_at: "2026-11-08T09:00:00Z", findings: 2, posts: 2 },
  { landscape_id: OLDER, checked_at: "2026-10-01", created_at: "2026-10-01T09:00:00Z", findings: 1, posts: 1 },
];
const SNAPSHOT = {
  landscape_id: RIVALS.landscape_id,
  checked_at: "2026-11-08",
  landscape: RIVALS.landscape,
  sites: null,
  posts: {
    checked_at: "2026-11-08",
    competitors: [
      {
        name: "Kampong Crumb",
        platform: "instagram",
        handle: "@kampongcrumb",
        url: "https://www.instagram.com/kampongcrumb/",
        read_ok: true,
        note: "",
        followers: 10000,
        median_er: 0.02,
        median_er_views: 0.05,
        top_post_url: "https://www.instagram.com/p/AAA/",
        posts: [
          { url: "https://www.instagram.com/p/ZZZ/", caption: "Five-step croissant recipe", format: "carousel", likes: 180, comments: 20, er: 0.02, er_basis: ["likes", "comments"], er_by: "followers", by_hand: false, staff_hook: "", staff_breakdown: "" },
          {
            url: "https://www.instagram.com/p/AAA/",
            caption: "Our 4am bake, start to finish",
            format: "reel",
            likes: 300,
            views: 6000,
            er: 0.05,
            er_basis: ["likes"],
            er_by: "views",
            by_hand: true,
            staff_pillar: "personal_story",
            staff_hook: "The 4am alarm",
            staff_breakdown: "Opens on the alarm clock, then the dough, then the queue.",
          },
        ],
      },
    ],
  },
  analyses: {
    skipped: 0,
    posts: [
      { post_id: "c1p1", competitor: "Kampong Crumb", url: "https://www.instagram.com/p/ZZZ/", er: 0.02, er_by: "followers", hook: "Five steps", hook_mechanism: "a number", topic: "recipe", format: "carousel", pillar: "educational", staff_hook: "" },
      { post_id: "c1p2", competitor: "Kampong Crumb", url: "https://www.instagram.com/p/AAA/", er: 0.05, er_by: "views", hook: "Dark kitchen", hook_mechanism: "a reveal", topic: "bakers", format: "reel", pillar: "promotional", staff_pillar: "personal_story", staff_hook: "The 4am alarm" },
    ],
  },
};

const FRESH = "33333333-3333-4333-8333-333333333333";

const LINKS_OFF = "Client review links are switched off. An admin can switch them on in Settings, Client review links, when the agency is ready to send them.";

async function mockApi(page: Page, initial: Record<string, unknown> = { ...BASE, plan: null }) {
  let campaign: Record<string, unknown> = initial;
  let analysis: Record<string, unknown> | null = null; // the "Analyse patterns with AI" run
  let reads: Record<string, unknown>[] = READS;
  // ADR-0075: this campaign's own competitors, and its read.
  let own: Record<string, unknown> = { campaign_id: "k1", competitors: { competitors: [] }, client_competitors: ["Kampong Crumb"], state: null, error: null, steps: [] };
  const sent: Record<string, unknown>[] = [];
  const json = (status: number, body?: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/clients/c1/files" && req.method() === "POST")
      return route.fulfill(json(201, { id: "fb1", filename: "Client notes.pdf", kind: "pdf", mime: "application/pdf", size: 2048, purpose: "feedback", refs: ["page 1"], preview: "Love it", rights_attested: false, uploaded_by: "ada@agency.example (Ada)", created_at: "2026-11-08T12:00:00Z" }));
    if (path === "/api/clients/c1/files") return route.fulfill(json(200, []));
    if (path === "/api/clients/c1/competitors") return route.fulfill(json(200, RIVALS));
    if (path === "/api/clients/c1/competitors/reads") return route.fulfill(json(200, reads));
    if (path === "/api/campaigns/k1/competitors") {
      if (req.method() === "PUT") {
        sent.push({ campaignCompetitors: req.postDataJSON() });
        own = { ...own, competitors: req.postDataJSON() };
      } else if (own.state === "collecting") {
        // The next look finds the campaign read done.
        own = { ...own, state: "ready", steps: [] };
        reads = [{ landscape_id: FRESH, checked_at: "2026-11-08", created_at: "2026-11-08T14:00:00Z", findings: 1, posts: 3, analysed_again: false, posts_checked_at: "2026-11-08", campaign_id: "k1" }, ...READS];
      }
      return route.fulfill(json(200, own));
    }
    if (path === "/api/campaigns/k1/competitors/collect") {
      sent.push({ campaignRead: true });
      own = { ...own, state: "collecting", steps: [{ step: "social.collect", status: "running", started_at: "2026-11-08T14:00:00Z", finished_at: null, done: 0, total: 3, note: "Reading 3 competitor links", items: [], ai_calls: 0, cost_usd: 0 }] };
      return route.fulfill(json(202, own));
    }
    if (path === "/api/clients/c1/competitors/analysis") {
      const now = analysis;
      if (analysis?.state === "analysing") {
        // The next look finds it done, with a new read made from the same posts.
        analysis = { state: "ready", error: null, steps: [], landscape_id: FRESH };
        reads = [{ landscape_id: FRESH, checked_at: "2026-11-08", created_at: "2026-11-08T13:00:00Z", findings: 1, posts: 2, analysed_again: true, posts_checked_at: "2026-11-08" }, ...READS];
      }
      return route.fulfill(json(200, now));
    }
    if (path === `/api/clients/c1/competitors/reads/${RIVALS.landscape_id}/analyse`) {
      sent.push({ analyse: RIVALS.landscape_id });
      analysis = {
        state: "analysing",
        error: null,
        landscape_id: null,
        steps: [{ step: "social.post_analysis", status: "running", started_at: "2026-11-08T13:00:00Z", finished_at: null, done: 1, total: 2, note: "Reading 2 competitor posts", items: ["Kampong Crumb: educational, carousel"], ai_calls: 1, cost_usd: 0 }],
      };
      return route.fulfill(json(202, analysis));
    }
    if (path === `/api/clients/c1/competitors/reads/${FRESH}`)
      return route.fulfill(json(200, { ...SNAPSHOT, landscape_id: FRESH, landscape: { ...RIVALS.landscape, works: [{ text: "A fresh hypothesis from the same posts", post_ids: ["c1p2"] }], white_space: [] } }));
    if (path === `/api/clients/c1/competitors/reads/${RIVALS.landscape_id}`) return route.fulfill(json(200, SNAPSHOT));
    if (path === `/api/clients/c1/competitors/reads/${OLDER}`)
      return route.fulfill(json(200, { ...SNAPSHOT, landscape_id: OLDER, checked_at: "2026-10-01", posts: null, analyses: null, landscape: { ...RIVALS.landscape, checked_at: "2026-10-01", works: [{ text: "October finding", post_ids: [] }], white_space: [] } }));
    if (path === "/api/campaigns/k1/plan") {
      const body = req.postDataJSON() as Record<string, unknown>;
      sent.push(body);
      const research = body.research
        ? {
            market_snapshot: "Laminated pastry is crowded in Tiong Bahru.",
            competitors: [{ name: "Other Bakery", positioning: "", offers: "1-for-1 on Mondays", source_ids: ["S1"] }],
            audience_language: [],
            trends: [],
            risks: ["Do not claim best in Singapore"],
            angles: [{ insight: "Queues as social proof", why_now: "Weekend crowds", source_ids: ["S1"], risk: "" }],
            sources: [{ id: "S1", title: "Tiong Bahru bakeries", url: "https://example.com/s1", excerpt: "", query: "x", retrieved_at: "2026-11-07" }],
            dropped: 1,
            degraded: null,
          }
        : null;
      const pick = body.competitors as { findings: string[] } | null;
      const competitors = pick
        ? {
            landscape_id: RIVALS.landscape_id,
            checked_at: "2026-11-08",
            chosen: "staff",
            competitors: [],
            findings: pick.findings.includes("white_space-1")
              ? [{ id: "white_space-1", section: "white_space", text: "Nobody shows the 4am shift", post_ids: ["c1p2"], posts: [{ post_id: "c1p2", competitor: "Kampong Crumb", url: "https://www.instagram.com/p/AAA/", er: 0.05, er_by: "views", caption: "Our 4am bake, start to finish", pillar: "promotional", hook: "Dark kitchen", staff_pillar: "personal_story", staff_hook: "The 4am alarm", staff_breakdown: "Opens on the alarm clock", platform: "instagram", format: "reel", likes: 300, views: 6000, by_hand: true, er_basis: ["likes"], checked_at: "2026-11-08" }] }]
              : [],
          }
        : null;
      campaign = { ...campaign, plan: { ...plan("awaiting_alignment"), research, competitors, directions: null, alignment: ALIGNMENT } };
      return route.fulfill(json(202, campaign));
    }
    if (path === "/api/campaigns/k1/concepts/c-1/captions") {
      sent.push({ captions: req.postDataJSON() });
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/plan/strategy/versions") {
      const s = (campaign.plan as { strategy: Record<string, unknown> }).strategy;
      return route.fulfill(json(200, [
        { version: 2, by: "ada@agency.example (Ada)", created_at: "2026-11-08T07:00:00Z", body: s },
        { version: 1, by: "Athena (strategy.write)", created_at: "2026-11-08T06:00:00Z", body: { ...s, proposition: "Buy 3, the Kouign Amann is on us." } },
      ]));
    }
    if (path === "/api/campaigns/k1/plan/strategy/restore") {
      sent.push({ restore: (req.postDataJSON() as { version: number }).version });
      const p = campaign.plan as { strategy: Record<string, unknown> };
      campaign = { ...campaign, plan: { ...p, strategy: { ...p.strategy, proposition: "Buy 3, the Kouign Amann is on us." } } };
      return route.fulfill(json(200, campaign));
    }
    const edit = path.match(/^\/api\/campaigns\/k1\/plan\/(directions|strategy|calendar)$/);
    if (edit && req.method() === "PUT") {
      const body = req.postDataJSON() as Record<string, unknown>;
      const step = edit[1] as string;
      sent.push({ edit: step, ...body });
      const p = campaign.plan as Record<string, unknown>;
      campaign = { ...campaign, plan: { ...p, [step]: body, edited: [step], out_of_date: step === "strategy" ? ["calendar", "posts", "captions"] : ["posts", "captions"] } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/alignment") {
      sent.push(req.postDataJSON() as Record<string, unknown>);
      const p = campaign.plan as Record<string, unknown>;
      const edited = (req.postDataJSON() as { alignment: unknown }).alignment;
      campaign = { ...campaign, plan: { ...plan("awaiting_strategy_pick"), research: p.research, alignment: edited ?? ALIGNMENT } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/strategy-pick") {
      sent.push(req.postDataJSON() as Record<string, unknown>);
      campaign = { ...campaign, plan: plan("awaiting_gate_1", { ...GATE1, regulated: "education", languages_wanted: ["ms"], localise_usd: 0.06 }) };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/plan/rerun") {
      const body = req.postDataJSON() as { step: string; instructions: string };
      sent.push(body);
      const p = campaign.plan as Record<string, unknown>;
      campaign = { ...campaign, plan: { ...p, state: "awaiting_gate_1", error: null, regenerated: { step: body.step, instructions: body.instructions, by: "ada@agency.example (Ada)", from_run: "r1" } } };
      return route.fulfill(json(202, campaign));
    }
    if (path === "/api/campaigns/k1/concepts/c-1/decision") {
      const body = req.postDataJSON() as { action: string; stage?: string; reasons?: string[] };
      sent.push(body);
      const p = campaign.plan as Record<string, unknown>;
      const g = p.state === "awaiting_gate_2" ? "2" : "1";
      const key = body.stage === "client" ? `client${g}` : `gate${g}`;
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => ({ ...x, [key]: body.action, reasons: body.action === "reject" ? (body.reasons ?? []) : [] }));
      campaign = { ...campaign, plan: { ...p, concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/resume") {
      sent.push({ resume: true });
      campaign = { ...campaign, plan: plan("awaiting_gate_1", GATE1) };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/gate1/approve") {
      const p = campaign.plan as Record<string, unknown>;
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => ({
        ...x,
        gate1: "approve",
        continuity: [
          { name: "all_frames", passed: true, advisory: true, detail: "Every frame is ready." },
          { name: "copy_flow", passed: false, advisory: true, detail: "The button should appear once, on the last frame." },
        ],
        items: [
          { id: "i1", ratio: "4:5", frame_index: 0, state: "ready", url: PNG, qa_passed: true },
          { id: "i2", ratio: "4:5", frame_index: 1, state: "ready", url: PNG, qa_passed: true },
        ],
      }));
      campaign = { ...campaign, plan: { ...p, state: "awaiting_gate_2", concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/feedback/read") {
      sent.push(req.postDataJSON() as Record<string, unknown>);
      return route.fulfill(json(200, { items: [{ concept_id: "c-1", decision: "approve", quote: "Love it", summary: "Happy with it", verified: true }], unmatched: [] }));
    }
    if (path === "/api/campaigns/k1/feedback") {
      sent.push(req.postDataJSON() as Record<string, unknown>);
      const p = campaign.plan as Record<string, unknown>;
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => ({ ...x, client2: "approve", client_quote: "Love it" }));
      campaign = { ...campaign, plan: { ...p, concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/concepts/c-1/localise") {
      const body = req.postDataJSON() as { language: string };
      sent.push(body);
      const p = campaign.plan as Record<string, unknown>;
      const zh = {
        concept_id: "c-1",
        language: body.language,
        frames: [{ headline: "买三个送一个", subline: "" }],
        placements: [{ placement: "instagram_feed", caption: "买三个可颂卷，送一个 Kouign Amann。@tiongbahrubakery", hashtags: [], alt_text: "" }],
        back_check: { back_translation: "Buy three, get one free.", added: [], missing: [] },
        repaired: true,
        lint: [],
        reviewed_locale: false,
      };
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => ({ ...x, translations: [zh] }));
      campaign = { ...campaign, plan: { ...p, concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/localise") {
      const body = req.postDataJSON() as { language: string };
      sent.push({ all: body.language });
      const p = campaign.plan as Record<string, unknown>;
      const ms = { concept_id: "c-1", language: body.language, frames: [{ headline: "Beli tiga, percuma satu", subline: "" }], placements: [], back_check: { back_translation: "", added: [], missing: [] }, repaired: false, lint: [], reviewed_locale: false };
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => ({ ...x, translations: [...((x.translations as unknown[]) ?? []), ms] }));
      campaign = { ...campaign, plan: { ...p, concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/concepts/c-1/reopen") {
      const body = req.postDataJSON() as { reason: string; frames: { headline: string }[] };
      sent.push(body);
      const p = campaign.plan as Record<string, unknown>;
      const concepts = (p.concepts as Record<string, unknown>[]).map((x) => {
        const c = x.concept as { frames: Record<string, unknown>[] };
        const frames = c.frames.map((f, i) => ({ ...f, headline: body.frames[i]?.headline ?? f.headline }));
        return { ...x, gate2: "request_changes", concept: { ...c, frames } };
      });
      campaign = { ...campaign, plan: { ...p, state: "awaiting_gate_2", concepts } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/months") {
      const body = req.postDataJSON() as { month: string };
      sent.push(body);
      campaign = { ...campaign, mode: "always_on", months: [{ month: body.month, run_id: "r2", state: "calendaring", started_by: "ada@agency.example (Ada)" }] };
      return route.fulfill(json(202, campaign));
    }
    if (path === "/api/campaigns/k1/export") {
      campaign = {
        ...campaign,
        plan: { ...(campaign.plan as Record<string, unknown>), state: "completed", export_url: "/api/blob?key=x", export_files: 6, schedule_channels: ["facebook", "instagram"] },
      };
      return route.fulfill(json(202, campaign));
    }
    const split = path.match(/^\/api\/campaigns\/k1\/rounds\/(\d+)\/split$/);
    if (split) {
      const body = req.postDataJSON() as { concept_ids: string[]; outcome: string | null };
      sent.push({ split: Number(split[1]), ...body });
      const p = campaign.plan as Record<string, unknown>;
      const rounds = (p.rounds as { number: number; concept_ids: string[] }[]).map((r) => (r.number === Number(split[1]) ? { ...r, concept_ids: r.concept_ids.filter((x) => !body.concept_ids.includes(x)) } : r));
      rounds.push({ ...rounds[0], number: rounds.length + 1, concept_ids: body.concept_ids, outcome: body.outcome ?? "billable", within_allowance: false } as never);
      campaign = { ...campaign, plan: { ...p, rounds } };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/client-review") {
      const body = req.postDataJSON() as { client_review: string | null };
      sent.push(body);
      campaign = { ...campaign, review_override: body.client_review };
      return route.fulfill(json(200, campaign));
    }
    if (path === "/api/campaigns/k1/review-links" && req.method() === "GET") return route.fulfill(json(200, { enabled: false, can_create: false, note: LINKS_OFF, gate: 2, links: [] }));
    // A whole client: a partial one fails the client's schema check, and the query's retries
    // (1 s, 2 s, 4 s) then hold up anything that waits for it, such as an upload.
    if (path === "/api/clients/c1") return route.fulfill(json(200, { id: "c1", name: "Tiong Bahru Bakery", client_review: "gate_2", archived: false, created_at: "2026-11-01T09:00:00Z" }));
    if (path === "/api/campaigns/k1") return route.fulfill(json(200, campaign));
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help} ${JSON.stringify(v.nodes.map((n) => n.target))}`)).toEqual([]);
}

test("plan a campaign: pick a direction, then see the calendar and posts for Gate 1", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("checkbox", { name: /Research the market first/ }).check();
  await page.getByRole("button", { name: "Plan the campaign" }).click();
  // ADR-0062: brand, audience, emotion and message first; the team edits what is off and confirms.
  await expect(page.getByRole("heading", { name: "Your turn: confirm the alignment" })).toBeVisible();
  await expect(page.getByLabel("They should feel")).toHaveValue("warmth, fear of missing out");
  await page.getByLabel("They should feel").fill("pride");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save my changes and write the directions" }).click();
  await expect.poll(() => (sent.at(-1) as { alignment?: { emotions: string[] } } | undefined)?.alignment?.emotions).toEqual(["pride"]);
  await expect(page.getByRole("heading", { name: "Pick a direction", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Your turn: choose a direction" })).toBeVisible();
  // ADR-0010: what research found, each finding linked to its source.
  await expect(page.getByRole("heading", { name: "Research" })).toBeVisible();
  await expect(page.getByText("Queues as social proof")).toBeVisible();
  await expect(page.getByRole("link", { name: "S1" }).first()).toHaveAttribute("href", "https://example.com/s1");
  await expect(page.getByText(/1 finding\(s\) left out because no source backed them/)).toBeVisible();
  await expect(page.getByText("Every Cromboloni is 27 layers of patience.")).toBeVisible();
  await expect(page.getByText("Feeling: warmth. Takeaway: Good pastry takes patience.")).toBeVisible();
  // ADR-0063: edit a direction before picking it.
  await page.getByRole("button", { name: "Edit Layers up close" }).click();
  const editor = page.getByRole("group", { name: "Edit Layers up close" });
  await editor.getByLabel("Big idea").fill("Patience you can taste");
  await editor.getByLabel("Feeling").fill("pride");
  await editor.getByRole("button", { name: "Save the direction" }).click();
  await expect(page.getByText("Patience you can taste")).toBeVisible();
  await expect(page.getByText(/^Feeling: pride/)).toBeVisible();
  const dirEdit = sent.find((s) => (s as { edit?: string }).edit === "directions") as { directions: { big_idea: string; emotion: string }[] };
  expect(dirEdit.directions[0]).toMatchObject({ big_idea: "Patience you can taste", emotion: "pride" });
  await page.getByRole("radio", { name: /Neighbourhood mornings/ }).check();
  await page.getByLabel("Your own ideas (optional)").fill("Show the morning queue");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Use this direction" }).click();

  await expect(page.getByRole("heading", { name: "Your turn: check the posts at Gate 1" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Calendar" })).toBeVisible();
  await expect(page.getByText("Meet the layers")).toBeVisible();
  await expect(page.getByText(/12\.12 sales/)).toBeVisible();
  await expect(page.getByRole("list", { name: "Competitor posts close to 27 layers, and one is free" }).getByRole("link", { name: "see it" })).toHaveAttribute("href", "https://www.instagram.com/p/rival1/");
  // ADR-0060: the picture itself looks close to a competitor's, shown with a link, never a block.
  const pics = page.getByRole("list", { name: "Competitor pictures close to 27 layers, and one is free" });
  await expect(pics).toContainText("The picture looks close to a Rival Bakes post (91 % alike)");
  await expect(pics.getByRole("link", { name: "see it" })).toHaveAttribute("href", "https://www.instagram.com/p/rival2/");
  await expect(page.getByRole("heading", { name: "27 layers, and one is free" })).toBeVisible();
  await expect(page.getByText("Three Crombolonis, a free Kouign Amann. While stocks last.")).toBeVisible();
  await expect(page.getByText("Copy checks passed after one rewrite.")).toBeVisible();
  await expect(page.getByText("up to US$0.30").first()).toBeVisible();
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  // The panel's rule (#77): no snapshot chosen and nothing ticked, so the plan uses no social evidence.
  expect(sent[0]).toEqual({ start: null, end: null, cadence: {}, research: true, competitors: { landscape_id: RIVALS.landscape_id, findings: [] } });
  expect(sent[1]).toMatchObject({ alignment: { emotions: ["pride"] } }); // ADR-0062
  expect(sent[2]).toMatchObject({ edit: "directions" });
  expect(sent[3]).toMatchObject({ direction_index: 1, own_ideas: "Show the morning queue" });

  // Always-on (ADR-0029): keep the strategy and plan the next month.
  await expect(page.getByRole("heading", { name: "Month by month" })).toBeVisible();
  const label = await page.getByLabel("Plan", { exact: true }).locator("option").first().textContent();
  await page.getByRole("button", { name: `Plan ${label}` }).click();
  await expect(page.getByText(new RegExp(`^${label}: `))).toBeVisible();
  expect(sent.at(-1)).toMatchObject({ month: expect.stringMatching(/^20\d\d-\d\d$/) });
});

test("Social research panel: a snapshot is reviewed and its findings explicitly selected into the plan", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  // Her panel sits in "Plan the campaign", between the dates and "Research the market first".
  const panel = page.locator("div.rounded-card", { has: page.getByRole("heading", { name: "Social research" }) }).first();
  await expect(panel.getByLabel("Research snapshot", { exact: true })).toHaveValue(""); // "No social evidence selected"
  await panel.getByLabel("Research snapshot", { exact: true }).selectOption(RIVALS.landscape_id);
  await expect(panel.getByText("c1p2: 5.00% by views · included: likes; missing: comments, shares, saves. Rates with different bases or missing counts are not comparable.")).toBeVisible();
  await expect(panel.getByText(/instagram:Kampong Crumb: unclassified 1\/2 \(50%\); personal_story 1\/2 \(50%\)/)).toBeVisible();
  await expect(panel.getByText("Top performers within each account: instagram:Kampong Crumb: c1p1, c1p2")).toBeVisible();
  await panel.getByText(/Kampong Crumb · instagram · reel/).click();
  await expect(panel.getByRole("link", { name: "Source post", exact: true })).toHaveAttribute("href", "https://www.instagram.com/p/AAA/");
  await expect(panel.getByText("Staff interpretation · Pillar: personal_story · Hook: The 4am alarm")).toBeVisible();
  await expect(panel.getByText("Model interpretation · Pillar: promotional · Hook: Dark kitchen")).toBeVisible();
  await panel.getByText("Creative breakdown (staff interpretation)", { exact: true }).last().click();
  await expect(panel.getByText("Opens on the alarm clock, then the dough, then the queue.")).toBeVisible();
  const box = panel.getByRole("checkbox", { name: /white space: Nobody shows the 4am shift/ });
  await expect(box).not.toBeChecked(); // nothing is used until she ticks it
  await box.check();
  await expectAccessible(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Plan the campaign", exact: true }).click();
  await expect.poll(() => (sent.at(-1) as { competitors?: unknown } | undefined)?.competitors).toEqual({ landscape_id: RIVALS.landscape_id, findings: ["white_space-1"] });
  // On the plan: her "Social evidence used by this plan", each cited post opening to its evidence.
  const pinned = page.locator("#step-social-evidence");
  await expect(pinned.getByRole("heading", { name: "Social evidence used by this plan" })).toBeVisible();
  await expect(pinned.getByText("Nobody shows the 4am shift · model interpretation · Evidence: c1p2")).toBeVisible();
  await pinned.getByText(/Kampong Crumb · instagram · reel/).click();
  await expect(pinned.getByText("Our 4am bake, start to finish")).toBeVisible();
  await expect(pinned.getByRole("link", { name: "Source post", exact: true })).toHaveAttribute("href", "https://www.instagram.com/p/AAA/");
});

test("Social research panel: Analyse patterns and hypotheses with AI makes a new snapshot and selects it", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  const panel = page.locator("div.rounded-card", { has: page.getByRole("heading", { name: "Social research" }) }).first();
  await panel.getByLabel("Research snapshot", { exact: true }).selectOption(RIVALS.landscape_id);
  await panel.getByRole("button", { name: "Analyse patterns and hypotheses with AI" }).click();
  await expect.poll(() => sent.some((b) => "analyse" in b)).toBe(true);
  await expect(panel.getByRole("list", { name: "Analysing patterns and hypotheses" })).toContainText("Study the posts"); // ADR-0067: its steps, live
  await expect(panel.getByLabel("Research snapshot", { exact: true })).toHaveValue(FRESH, { timeout: 15_000 });
  await expect(page.getByRole("checkbox", { name: /A fresh hypothesis from the same posts/ })).not.toBeChecked();
  await expectAccessible(page);
});

test("Social research panel: a fresh manual sample is saved to the campaign and read, zero counts kept, blanks left out", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  const panel = page.locator("div.rounded-card", { has: page.getByRole("heading", { name: "Social research" }) }).first();
  await panel.getByText("Add a fresh manual sample", { exact: true }).click();
  await panel.getByLabel("account", { exact: true }).fill("fictional_bakery");
  await panel.getByLabel("url", { exact: true }).fill("https://shop.example.com/p/1");
  await panel.getByRole("button", { name: "Add observation to sample" }).click();
  await expect(panel.getByText("Enter an account and its HTTPS platform post URL.")).toBeVisible();
  await panel.getByLabel("url", { exact: true }).fill("https://www.instagram.com/p/fresh/");
  await panel.getByLabel("pillar", { exact: true }).fill("behind the scenes");
  await panel.getByLabel("likes (leave missing blank)", { exact: true }).fill("0");
  await panel.getByLabel("followers (leave missing blank)", { exact: true }).fill("1200");
  await panel.getByRole("button", { name: "Add observation to sample" }).click();
  await expect(panel.getByText("1 unsaved post observations")).toBeVisible();
  await expectAccessible(page);
  await panel.getByRole("button", { name: "Save new research snapshot" }).click();
  await expect
    .poll(() => (sent.find((b) => "campaignCompetitors" in b) as { campaignCompetitors?: { competitors: { name: string; by_hand: { followers: Record<string, number>; posts: Record<string, unknown>[] } }[] } } | undefined)?.campaignCompetitors?.competitors[0])
    .toMatchObject({ name: "fictional_bakery", by_hand: { followers: { instagram: 1200 }, posts: [{ url: "https://www.instagram.com/p/fresh/", likes: 0, pillar: "behind the scenes", format: "image" }] } });
  const saved = sent.find((b) => "campaignCompetitors" in b) as { campaignCompetitors: { competitors: { by_hand: { posts: Record<string, unknown>[] } }[] } };
  expect(saved.campaignCompetitors.competitors[0]!.by_hand.posts[0]!.shares).toBeUndefined(); // blank stays unknown
  await expect.poll(() => sent.some((b) => "campaignRead" in b)).toBe(true);
  await expect(panel.getByLabel("Research snapshot", { exact: true })).toHaveValue(FRESH, { timeout: 15_000 });
  await expect(panel.getByText("0 unsaved post observations")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("a running plan shows the step, its progress, what it has written so far and every step", async ({ page }) => {
  const started = new Date(Date.now() - 75_000).toISOString();
  const running = plan("directing", {
    directions: null,
    cost_usd: 0.18,
    steps: [
      { step: "research.run", status: "succeeded", started_at: "2026-11-07T12:00:00Z", finished_at: "2026-11-07T12:00:40Z", done: 9, total: 9, note: "Read 12 sources", items: [], ai_calls: 2, cost_usd: 0.05 },
      {
        step: "direct.propose",
        status: "running",
        started_at: started,
        finished_at: null,
        done: 3,
        total: 6,
        note: "Writing one direction for each of 5 creative lenses",
        items: ["Layers up close (product hero)", "Neighbourhood mornings (community)", "proof: could not be written"],
        ai_calls: 3,
        cost_usd: 0.13,
        attempt: 1,
        log: [
          { title: "Ask google_ai_free gemini-flash", status: "failed", note: "No answer (google_ai_free: timed out after 2 attempts); asking the next model", started_at: started, finished_at: started },
          { title: "Ask openai gpt-mini", status: "running", note: "Waiting for the model's answer", started_at: started, finished_at: null },
        ],
      },
    ],
    research: { market_snapshot: "Crowded.", competitors: [], audience_language: [], trends: [], risks: [], angles: [], sources: [{ id: "S1", title: "t", url: "https://example.com", excerpt: "", query: "q", retrieved_at: "2026-11-07" }], dropped: 0, degraded: null },
  });
  await mockApi(page, { ...BASE, plan: running });
  await page.goto("/campaigns/view/?id=k1");
  const panel = page.getByRole("region", { name: "Writing creative directions" });
  await expect(panel.getByRole("heading", { name: "Writing creative directions" })).toBeVisible();
  const bar = panel.getByRole("progressbar");
  await expect(bar).toHaveAttribute("aria-valuenow", "3");
  await expect(bar).toHaveAttribute("aria-valuemax", "6");
  await expect(panel.getByText("3 of 6 done")).toBeVisible();
  await expect(panel.getByText(/3 AI calls · US\$0\.13/)).toBeVisible();
  await expect(panel.getByText(/1 min 1\d s/).first()).toBeVisible();
  await expect(panel.getByRole("list", { name: "Written so far" }).getByRole("listitem")).toHaveCount(3);
  await expect(panel.getByText("Neighbourhood mornings (community)")).toBeVisible();
  const steps = panel.getByRole("list", { name: "Plan steps" }).getByRole("listitem");
  await expect(steps.first()).toContainText("Research: Done");
  await expect(steps.first()).toContainText("1 source read · 40 s");
  await expect(steps.filter({ hasText: "Creative directions" })).toContainText("Creative directions: Working on it now");
  await expect(steps.filter({ hasText: "You pick a direction" })).toContainText("You pick a direction: Still to come");
  // ADR-0067: the running step's log: which model it asked, why it moved on, who it is waiting on.
  const log = panel.getByRole("list", { name: "Creative directions: log" });
  await expect(log.getByText("Ask openai gpt-mini")).toBeVisible();
  await expect(log.getByText(/timed out after 2 attempts\); asking the next model/)).toBeVisible();
  await expect(panel.getByText(/started 2 times \(the worker restarted it\)/)).toBeVisible();
  await expect(panel.getByRole("link", { name: /Look into this run/ }).first()).toHaveAttribute("href", "/settings/?run=r1#run-inspector");
  await expectAccessible(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("a stopped plan says where and why in the progress panel", async ({ page }) => {
  const failed = plan("failed", {
    directions: null,
    error: "Only 1 of 5 creative directions could be written; the plan needs two. emotional: no anthropic key is set.",
    steps: [{ step: "direct.propose", status: "failed", started_at: "2026-11-07T12:00:00Z", finished_at: "2026-11-07T12:01:00Z", done: 5, total: 6, note: "", items: [], ai_calls: 1, cost_usd: 0.02 }],
  });
  await mockApi(page, { ...BASE, plan: failed });
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByRole("heading", { name: "Stopped at creative directions" })).toBeVisible();
  await expect(page.getByText(/no anthropic key is set/)).toBeVisible();
  await expect(page.getByRole("list", { name: "Plan steps" }).getByRole("listitem").filter({ hasText: "Creative directions" })).toContainText("Creative directions: Stopped here");
  await expect(page.getByRole("button", { name: "Plan again" })).toBeVisible();
  await expectAccessible(page);
});

const RERUN = ["research", "directions", "strategy", "calendar", "posts", "captions"].map((key) => ({
  key,
  label: { research: "Research", directions: "Creative directions", strategy: "Strategy", calendar: "Calendar", posts: "Posts", captions: "Captions" }[key],
  step: key,
  allowed: key !== "research",
  reason: key === "research" ? "No plan yet." : "",
  estimate_usd: 0.9,
  only: key === "strategy" || key === "calendar",
}));

test("every step shows its output, and a step can be regenerated with instructions", async ({ page }) => {
  const atGate = plan("awaiting_gate_1", { ...GATE1, pick: { direction_index: 1, blend_with: 0, edits: "Less formal", own_ideas: "", picked_by: "Sam" }, rerun: RERUN });
  const sent = await mockApi(page, { ...BASE, plan: atGate, waiting_on: "Sam", waiting_stage: "internal" });
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByText("Waiting for Sam")).toBeVisible(); // ADR-0042: who holds the stage
  // ADR-0042: this campaign can show the client the plan too, unlike the client's default.
  const review = page.getByLabel("The client reviews");
  await expect(review).toHaveValue("");
  await expect(review.locator("option").first()).toHaveText("As for the client: finished posts (Gate 2)");
  await review.selectOption("gate_1_and_2");
  await expect.poll(() => sent.at(-1)).toEqual({ client_review: "gate_1_and_2" });
  await expect(review).toHaveValue("gate_1_and_2");
  // The directions after the pick, and the strategy, each have their own card.
  const dirs = page.getByRole("list", { name: "Creative directions" });
  await expect(dirs.getByRole("listitem").nth(1)).toContainText("Picked");
  await expect(dirs.getByRole("listitem").first()).toContainText("Blended in");
  await expect(page.getByRole("heading", { name: "Strategy", exact: true })).toBeVisible();
  await expect(page.getByText("Buy 3, the Kouign Amann is on us.")).toBeVisible();
  // Regenerate the calendar from its card, with instructions.
  await page.getByRole("button", { name: "Regenerate calendar" }).click();
  await expect(page.getByText(/The calendar, posts and captions are written again, up to Gate 1/)).toBeVisible();
  await page.getByLabel("What should change in the calendar? (optional)").fill("More posts about the morning queue");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Regenerate calendar" }).click();
  await expect(page.getByText(/Regenerated from calendar by ada@agency\.example \(Ada\)/)).toBeVisible();
  await expect(page.getByText("“More posts about the morning queue”")).toBeVisible();
  expect(sent.at(-1)).toEqual({ step: "calendar", instructions: "More posts about the morning queue", only: false });
  // ADR-0063: this step only, keeping the posts and captions (marked out of date).
  await page.getByRole("button", { name: "Regenerate calendar" }).click();
  await page.getByRole("checkbox", { name: /Only the calendar/ }).check();
  await expect(page.getByText(/Only this step runs again \(calendar\); the plan comes back to Gate 1 with the later steps kept and marked out of date/)).toBeVisible();
  await page.getByRole("button", { name: "Regenerate calendar" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ step: "calendar", instructions: "", only: true });
  // Research was not part of this plan, so it cannot be regenerated here.
  await expect(page.getByRole("button", { name: "Regenerate research" })).toHaveCount(0);
});

test("a stopped plan can be tried again from the step that failed", async ({ page }) => {
  const failed = plan("failed", {
    directions: null,
    error: "Only 1 of 5 creative directions could be written; the plan needs two.",
    rerun: RERUN,
    steps: [{ step: "direct.propose", status: "failed", started_at: "2026-11-07T12:00:00Z", finished_at: "2026-11-07T12:01:00Z", done: 5, total: 6, note: "", items: [], ai_calls: 1, cost_usd: 0.02 }],
  });
  const sent = await mockApi(page, { ...BASE, plan: failed });
  await page.goto("/campaigns/view/?id=k1");
  await page.getByLabel("Anything to change this time? (optional)").fill("Shorter big ideas");
  await page.getByRole("button", { name: "Try creative directions again" }).click();
  await expect(page.getByRole("heading", { name: "Your turn: check the posts at Gate 1" })).toBeVisible();
  expect(sent.at(-1)).toEqual({ step: "directions", instructions: "Shorter big ideas", only: false });
});

test("Gate 1, production, Gate 2 and the export package", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Plan the campaign" }).click();
  await page.getByRole("button", { name: "Confirm and write the directions" }).click();
  await page.getByRole("button", { name: "Use this direction" }).click();
  await expect(page.getByRole("heading", { name: "Your turn: check the posts at Gate 1" })).toBeVisible();
  await expect(page.getByText(/1 of 1 posts will be made/)).toBeVisible();
  await expect(page.getByText(/Regulated category: education/)).toBeVisible(); // ADR-0024
  // ADR-0063: rewrite one post's captions with instructions.
  await page.getByRole("button", { name: "Rewrite the captions" }).first().click();
  await page.getByLabel("What should change? (optional)").fill("Mention the 8am opening");
  await page.getByRole("button", { name: "Rewrite (a few cents)" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ captions: { instructions: "Mention the 8am opening" } });
  // ADR-0063: edit the strategy by hand; the later steps are marked, not redone.
  await page.getByRole("button", { name: "Edit the strategy" }).click();
  await page.getByLabel("Proposition").fill("Hand-laminated, every morning");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save the strategy" }).click();
  await expect.poll(() => (sent.at(-1) as { edit?: string; proposition?: string })).toMatchObject({ edit: "strategy", proposition: "Hand-laminated, every morning" });
  await expect(page.getByText("Hand-laminated, every morning")).toBeVisible();
  await expect(page.getByText(/were made before this edit and still follow the earlier version/)).toBeVisible();
  // Versions: compare the team's edit with Athena's, then restore Athena's as a new version.
  const strategy = page.locator("section").filter({ has: page.getByRole("heading", { name: "Strategy", exact: true }) });
  await strategy.getByRole("button", { name: "Versions" }).click();
  const versions = page.getByRole("list", { name: "Versions of the strategy" });
  await versions.getByLabel("Version 2").check();
  await versions.getByLabel("Version 1").check();
  await expect(page.getByRole("table", { name: /Differences between version/ }).getByRole("row", { name: /Proposition/ })).toContainText("Hand-laminated, every morning");
  await expectAccessible(page);
  await versions.getByRole("button", { name: "Restore version 1" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ restore: 1 });
  // ADR-0063: add a post to the calendar by hand.
  await page.getByRole("button", { name: "Edit the calendar" }).click();
  const before = await page.getByRole("list", { name: "Edit the calendar" }).getByRole("listitem").count();
  await page.getByRole("button", { name: "Add a post" }).click();
  await expect(page.getByRole("list", { name: "Edit the calendar" }).getByRole("listitem")).toHaveCount(before + 1);
  await page.getByRole("button", { name: "Save the calendar" }).click();
  await expect.poll(() => (sent.at(-1) as { edit?: string; slots?: { id: string }[] })).toMatchObject({ edit: "calendar" });
  expect(((sent.at(-1) as { slots: { id: string }[] }).slots ?? []).some((s) => s.id.startsWith("added-"))).toBe(true);
  // The client also posts in Malay (ADR-0041): every post is adapted in one go, with the price shown.
  await expect(page.getByText(/This campaign also goes out in Malay/)).toBeVisible();
  await page.getByRole("button", { name: "Adapt 1 post into Malay (up to US$0.06)" }).click();
  await expect(page.getByText("Every post is in Malay.")).toBeVisible();
  expect(sent.at(-1)).toEqual({ all: "ms" });
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByLabel("Frame 2 headline")).toHaveValue("Kouign Amann on us");
  // Other languages (ADR-0041): adapt into Chinese, back-checked, flagged until a native speaker reviews.
  await page.getByText(/^Other languages/).click();
  await page.getByLabel("Adapt into").selectOption("zh");
  await page.getByRole("button", { name: "Adapt the post" }).click();
  await expect(page.getByText("买三个送一个")).toBeVisible();
  await expect(page.getByText(/Back-checked against the English after one fix/)).toBeVisible();
  await expect(page.getByText(/Not yet reviewed by a native speaker/)).toBeVisible();
  expect(sent.at(-1)).toEqual({ language: "zh" });
  await expectAccessible(page);
  await page.getByRole("button", { name: "Approve Gate 1 and make the posts" }).click();

  await expect(page.getByRole("heading", { name: "Your turn: check the finished posts at Gate 2" })).toBeVisible();
  // ADR-0038: the carousel's frames were checked together; only what needs a look is shown.
  await expect(page.getByText("The button should appear once, on the last frame.")).toBeVisible();
  await expect(page.getByText("Every frame is ready.")).toHaveCount(0);
  await expect(page.getByRole("img", { name: "4:5, frame 2" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export the approved posts" })).toBeDisabled();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approved at Gate 2")).toBeVisible();
  // This client reviews Gate 2: the export waits for their decision, read from their email.
  await expect(page.getByRole("button", { name: "Export the approved posts" })).toBeDisabled();
  await expect(page.getByRole("heading", { name: "Client feedback" })).toBeVisible();
  await page.getByLabel("What the client said").fill("Love it! See you next week.");
  // ADR-0054: their marked-up PDF goes with it, and stays with the decisions.
  await page.getByLabel(/Attach their file/).setInputFiles({ name: "Client notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 notes") });
  await expect(page.getByRole("list", { name: "The client's files" }).getByText("Client notes.pdf")).toBeVisible();
  await expect(page.getByLabel("How it came in")).toHaveValue("document");
  await page.getByRole("button", { name: "Read the feedback with AI" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ text: "Love it! See you next week.", file_ids: ["fb1"] });
  await expect(page.getByText("“Love it”")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Record these decisions" }).click();
  await expect(page.getByText(/1 approved by the team and the client/)).toBeVisible();
  await page.getByRole("button", { name: "Export the approved posts" }).click();
  await expect(page.getByRole("link", { name: "Download the posts" })).toHaveAttribute("href", "/api/blob?key=x");
  expect(sent.at(-1)).toMatchObject({ channel: "document", file_ids: ["fb1"], items: [{ concept_id: "c-1", decision: "approve", quote: "Love it" }] });
  // Scheduler import files, one Buffer file per network (ADR-0043).
  await expect(page.getByRole("link", { name: "Metricool (all networks)" })).toHaveAttribute("href", "/api/campaigns/k1/schedule.csv?format=metricool");
  await expect(page.getByRole("link", { name: "Buffer, instagram" })).toHaveAttribute("href", "/api/campaigns/k1/schedule.csv?format=buffer&channel=instagram");

  // Change the approved post afterwards (ADR-0054): free, and it comes back for approval.
  await page.getByRole("button", { name: "Change this post" }).click();
  await page.getByLabel("Frame 1 headline", { exact: true }).last().fill("3 for $12, one on us");
  await page.getByLabel("Why it changes").fill("The client wants the price on the cover");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save the change" }).click();
  await expect(page.getByRole("button", { name: "Export the approved posts" })).toBeVisible();
  expect(sent.at(-1)).toMatchObject({ reason: "The client wants the price on the cover", frames: [{ headline: "3 for $12, one on us" }, { headline: "Kouign Amann on us" }] });
});

test("each plan step is a button: it opens what the step worked from and made, links to its card and can be regenerated", async ({ page }) => {
  const ran = (step: string, at: number) => ({ step, status: "succeeded", started_at: `2026-11-07T12:0${at}:00Z`, finished_at: `2026-11-07T12:0${at}:20Z`, done: 1, total: 1, note: "", items: [], ai_calls: 1, cost_usd: 0.02 });
  const steps = ["direct.propose", "strategy.write", "calendar.plan", "plan.concepts", "copy.humanise", "copy.write_posts"].map((s, i) => ran(s, i));
  const atGate = plan("awaiting_gate_1", { ...GATE1, steps, pick: { direction_index: 1, blend_with: 0, edits: "Less formal", own_ideas: "", picked_by: "Sam" }, rerun: RERUN });
  const sent = await mockApi(page, { ...BASE, plan: atGate });
  await page.goto("/campaigns/view/?id=k1");
  const panel = page.getByRole("region", { name: "Your turn: check the posts at Gate 1" });
  // Whose turn it is opens first, with a way to get there.
  await expect(panel.getByRole("group", { name: "Gate 1: you check the posts: details" })).toBeVisible();
  await expect(panel.getByRole("link", { name: "Go to it" }).first()).toBeVisible();
  // A finished step opens on click: what it worked from, what it made, its card, and Regenerate.
  await panel.getByRole("button", { name: /^Strategy\s?: Done/ }).click();
  const detail = panel.getByRole("group", { name: "Strategy: details" });
  await expect(detail.getByRole("list", { name: "What strategy worked from" })).toContainText("Your changes: “Less formal”");
  await expect(detail.getByRole("link", { name: "Show it" })).toHaveAttribute("href", "#step-strategy");
  await expect(page.locator("#step-strategy")).toBeVisible();
  await detail.getByRole("button", { name: "Regenerate strategy" }).click();
  await detail.getByLabel("What should change in the strategy? (optional)").fill("Lead with the queue");
  await expectAccessible(page);
  await detail.getByRole("button", { name: "Regenerate strategy" }).click();
  await expect(page.getByText("“Lead with the queue”")).toBeVisible();
  expect(sent.at(-1)).toEqual({ step: "strategy", instructions: "Lead with the queue", only: false });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("Gate 1 triage from the keyboard, and a rejection with its reasons (ADR-0016)", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/campaigns/view/?id=k1");
  await page.getByRole("button", { name: "Plan the campaign" }).click();
  await page.getByRole("button", { name: "Confirm and write the directions" }).click();
  await page.getByRole("button", { name: "Use this direction" }).click();
  const card = page.getByRole("listitem", { name: /Keys: A approve, X reject/ });
  await card.focus();
  await page.keyboard.press("x");
  const why = card.getByRole("group", { name: "Why? (optional)" });
  await expect(why).toBeVisible();
  await expectAccessible(page);
  await why.getByLabel("off-brand").check();
  await why.getByLabel("quality").check();
  await why.getByRole("button", { name: "Reject this post" }).click();
  await expect.poll(() => sent.at(-1)).toMatchObject({ action: "reject", reasons: ["off_brand", "quality"] });
  await expect(page.getByText("Rejected: off-brand, quality")).toBeVisible();
  await card.focus();
  await page.keyboard.press("a");
  await expect.poll(() => sent.at(-1)).toMatchObject({ action: "approve" });
  await expect(page.getByText("Rejected: off-brand, quality")).toHaveCount(0);
});

test("a campaign archived after a month of waiting says so and resumes where it was (ADR-0016)", async ({ page }) => {
  const sent = await mockApi(page, { ...BASE, plan: plan("archived", GATE1) });
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByText("Archived after waiting 30 days")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Resume the campaign" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ resume: true });
  await expect(page.getByText("Archived after waiting 30 days")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Your turn: check the posts at Gate 1" })).toBeVisible();
});

test("a revision round's posts can be split into a round of their own (ADR-0054)", async ({ page }) => {
  const round = { number: 1, concept_ids: ["c-1", "c-9"], outcome: "within", status: "open", within_allowance: true, opened_by: "Sam", opened_at: "2026-11-08T10:00:00Z", closed_at: null, feedback: [{ concept_id: "c-1", quote: "Brighter", files: [{ id: "fb1", filename: "Client notes.pdf" }] }] };
  const sent = await mockApi(page, { ...BASE, plan: plan("awaiting_gate_2", { ...GATE1, client_review: "none", round_allowance: 1, rounds: [round] }) });
  await page.goto("/campaigns/view/?id=k1");
  const rounds = page.getByRole("list", { name: "Revision rounds" });
  await expect(rounds.getByText("Client notes.pdf")).toBeVisible(); // the client's file stays with the round
  await rounds.getByRole("button", { name: "Split the round" }).click();
  const box = page.getByRole("group", { name: "Posts to move into round 2" });
  await box.getByLabel("c-9").check();
  await box.getByLabel(/beyond the included rounds/).selectOption("include");
  await expectAccessible(page);
  await box.getByRole("button", { name: "Move 1 to round 2" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ split: 1, concept_ids: ["c-9"], outcome: "include" });
  await expect(rounds.getByText("Round 2", { exact: true })).toBeVisible();
  await expect(page.getByRole("group", { name: "Posts to move into round 2" })).toHaveCount(0);
});

test("the client review link is explained while it is off, and made, copied and switched off when it is on (ADR-0042)", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => undefined);
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_2", { ...GATE1, client_review: "gate_2" }) });
  await page.goto("/campaigns/view/?id=k1");
  const panel = page.locator("#review-link");
  // Off: plain words with the steps and a button to the setting, never a form (ADR-0045, ADR-0070).
  await expect(panel.getByText(LINKS_OFF)).toBeVisible();
  await expect(panel.getByText("How to fix it")).toBeVisible();
  await expect(panel.getByRole("link", { name: "Open Client review links" })).toHaveAttribute("href", "/settings/#client-links-heading");
  await expect(panel.getByRole("button", { name: "Make a link" })).toHaveCount(0);
  await expectAccessible(page);

  // On: the same screen offers the form, and the link's status.
  let links: Record<string, unknown>[] = [];
  const sent: unknown[] = [];
  const link = (status: string) => ({ id: "l1", gate: 2, label: "Mei Lin", email: null, status, created_by: "ada@agency.example (Ada)", created_at: "2026-11-08T10:00:00Z", expires_at: "2026-11-15T10:00:00Z", revoked_at: status === "revoked" ? "2026-11-08T11:00:00Z" : null, last_viewed_at: null, views: 0, items: 2, decided: 0, url: status === "active" ? "/review/#t=abc.1.def" : null });
  await page.route("**/api/campaigns/k1/review-links", async (route) => {
    const req = route.request();
    const reply = (status: number, body: unknown) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (req.method() === "POST") {
      sent.push(req.postDataJSON());
      links = [link("active")];
      return reply(201, links[0]);
    }
    return reply(200, { enabled: true, can_create: true, note: "", gate: 2, links });
  });
  await page.route("**/api/review-links/l1/revoke", (route) => {
    links = [link("revoked")];
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(links[0]) });
  });
  await page.reload();
  await expect(panel.getByRole("button", { name: "Make a link" })).toBeDisabled(); // needs a name first
  await panel.getByLabel("Who is it for?").fill("Mei Lin");
  await panel.getByLabel("Works for").selectOption("3");
  await expectAccessible(page);
  await panel.getByRole("button", { name: "Make a link" }).click();
  const row = panel.getByRole("list", { name: "Review links" }).getByRole("listitem");
  await expect(row.getByText("Live")).toBeVisible();
  await expect(row.getByText("0 of 2 posts decided")).toBeVisible();
  expect(sent).toEqual([{ label: "Mei Lin", email: null, days: 3 }]);
  await row.getByRole("button", { name: "Copy the link" }).click();
  await expect(row.getByRole("button", { name: "Copied" })).toBeVisible();
  await row.getByRole("button", { name: "Switch it off" }).click();
  await row.getByRole("button", { name: "Switch it off now" }).click();
  await expect(row.getByText("Switched off")).toBeVisible();
  await expect(row.getByRole("button", { name: "Copy the link" })).toHaveCount(0);
  await expectAccessible(page);
});

test("a campaign post with finished frames offers a reel: price first, then live steps (ADR-0038)", async ({ page }) => {
  const item = (i: number) => ({ id: `c1-i${i}`, ratio: "4:5", frame_index: i, state: "ready", url: PNG, version: 1, language: "en", funding_source: "agency", videos: [], out_of_date: [], can_regenerate: false, qa_passed: true });
  const step = (name: string, status: string, note: string, cost: number) => ({ step: name, status, note, items: [], ai_calls: 0, cost_usd: cost, done: 0, total: 0, attempt: 0, log: [] });
  const shot = (index: number) => ({ index, source_item_id: `c1-i${index}`, clip_id: `v${index}`, state: "rendering", duration: 5, motion: index === 0 ? "A slow push in" : "Steam rises", error: null, can_retry: false });
  const reel = {
    id: "r9",
    concept_id: "c-1",
    state: "waiting",
    ratio: "4:5",
    transition: "fade",
    shots: [shot(0), shot(1)],
    steps: [step("shot.0", "running", "Higgsfield is making the clip: a few minutes, no need to wait here.", 0.75), step("shot.1", "running", "Higgsfield is making the clip: a few minutes, no need to wait here.", 0.75)],
    checks: [],
    error: null,
  };
  const approved = { ...GATE1.concepts[0], gate1: "approve", items: [item(0), item(1)], reels: [] as unknown[] };
  const campaign = (reels: unknown[]) => ({ ...BASE, plan: plan("awaiting_gate_2", { ...GATE1, client_review: "none", concepts: [{ ...approved, reels }] }) });
  let started = false;
  const sent: Record<string, unknown>[] = [];
  await mockApi(page, campaign([]));
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/reels") return route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" }));
    if (path === "/api/campaigns/k1" && started) return route.fulfill(json(200, campaign([reel])));
    if (path === "/api/campaigns/k1/concepts/c-1/reel/price") return route.fulfill(json(200, { label: "Kling 3.0 Standard", shots: [{ index: 0, duration: 5, usd: 0.75 }, { index: 1, duration: 5, usd: 0.75 }], total_usd: 1.5, priced_by: "Higgsfield" }));
    if (path === "/api/campaigns/k1/concepts/c-1/reel") {
      sent.push(route.request().postDataJSON() as Record<string, unknown>);
      started = true;
      return route.fulfill(json(202, reel));
    }
    return route.fallback();
  });
  await page.goto("/campaigns/view/?id=k1");
  const card = page.getByRole("listitem").filter({ has: page.getByText("27 layers, and one is free").first() }).first();
  await expect(card.getByRole("button", { name: "Make a reel from these frames" })).toBeVisible();
  await card.getByRole("button", { name: "Make a reel from these frames" }).click();
  await card.getByLabel("Shot 1: how should frame 1 move?").fill("A slow push in");
  await card.getByLabel("Shot 2: how should frame 2 move?").fill("Steam rises");
  await expect(card.getByText(/Higgsfield's price: US\$1\.50 for 2 shots/)).toBeVisible(); // priced before anything starts
  expect(sent).toEqual([]);
  await expectAccessible(page);
  await card.getByLabel(/End on the last frame held still/).check(); // ADR-0038: an end card, free
  await card.getByRole("button", { name: "Make the reel (US$1.50)" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toMatchObject({ purpose: "draft", transition: "fade", end_card: true, shots: [{ item_id: "c1-i0", motion: "A slow push in", duration: 5 }, { item_id: "c1-i1", motion: "Steam rises", duration: 5 }] });
  await expect(card.getByText(/Reel of 2 shots \(4:5, cross-fade\)/)).toBeVisible();
  await expect(card.getByText(/Higgsfield is making the clip/).first()).toBeVisible(); // live steps, as everywhere
  await expectAccessible(page);
});

test("a reel is not offered before Gate 1 approves the post", async ({ page }) => {
  const item = (i: number) => ({ id: `c1-i${i}`, ratio: "4:5", frame_index: i, state: "ready", url: PNG, version: 1, language: "en", funding_source: "agency", videos: [] });
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_1", { ...GATE1, concepts: [{ ...GATE1.concepts[0], items: [item(0), item(1)] }] }) });
  await page.route("**/api/reels", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ available: true, note: "", max_shots: 10, transition: "fade" }) }));
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByText("27 layers, and one is free").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Make a reel from these frames" })).toHaveCount(0);
});

test("a post suited to a reel is noted at Gate 1, where no reel can be made yet (ADR-0038)", async ({ page }) => {
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const NOTE = /Could be cut into a reel\. Make a reel appears at Gate 2, when the pictures are done\./;
  const first = GATE1.concepts[0]!;
  const other = { ...first, concept: { ...first.concept, hook: "One picture, one offer", format: "single_image", frames: first.concept.frames.slice(0, 1) }, reel_suggested: false };
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_1", { ...GATE1, concepts: [{ ...first, reel_suggested: true }, other] }) });
  await page.route("**/api/reels", (route) => route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" })));
  await page.goto("/campaigns/view/?id=k1");
  const card = page.getByRole("listitem").filter({ has: page.getByText("27 layers, and one is free").first() }).first();
  await expect(card.getByText(NOTE)).toBeVisible();
  await expect(page.getByText(NOTE)).toHaveCount(1); // the post with one picture has no note
  await expect(page.getByRole("button", { name: "Make a reel from these frames" })).toHaveCount(0);
  await expectAccessible(page);
});

test("at Gate 2 the reel action is highlighted for a post suited to a reel, and starts nothing by itself (ADR-0038)", async ({ page }) => {
  const item = (i: number) => ({ id: `c1-i${i}`, ratio: "9:16", frame_index: i, state: "ready", url: PNG, version: 1, language: "en", funding_source: "agency", videos: [], out_of_date: [], can_regenerate: false, qa_passed: true });
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const approved = { ...GATE1.concepts[0], gate1: "approve", items: [item(0), item(1)], reels: [] as unknown[], reel_suggested: true };
  const posted: string[] = [];
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_2", { ...GATE1, client_review: "none", concepts: [approved] }) });
  await page.route("**/api/reels", (route) => route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" })));
  page.on("request", (r) => {
    if (r.method() === "POST") posted.push(new URL(r.url()).pathname);
  });
  await page.goto("/campaigns/view/?id=k1");
  const card = page.getByRole("listitem").filter({ has: page.getByText("27 layers, and one is free").first() }).first();
  await expect(card.getByText("Suggested for this post")).toBeVisible();
  await expect(card.getByRole("button", { name: "Make a reel from these frames" })).toBeVisible();
  await expect(page.getByText(/Make a reel appears at Gate 2/)).toHaveCount(0);
  expect(posted.filter((p) => p.includes("reel"))).toEqual([]);
  await expectAccessible(page);
});

test("the planner's own reel proposal shows its reason at Gate 1 (ADR-0038)", async ({ page }) => {
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const WHY = "the four folding steps play as shots in order";
  const first = GATE1.concepts[0]!;
  const proposed = { ...first, concept: { ...first.concept, reel: true, reel_why: WHY }, reel_suggested: true, reel_source: "planner" };
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_1", { ...GATE1, concepts: [proposed] }) });
  await page.route("**/api/reels", (route) => route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" })));
  await page.goto("/campaigns/view/?id=k1");
  const note = page.getByTestId("reel-note");
  await expect(note).toContainText(`The plan suggests a reel: ${WHY}.`);
  await expect(note).toContainText("Make a reel appears at Gate 2");
  await expectAccessible(page);
});

test("at Gate 2 the planner's reason replaces the generic one (ADR-0038)", async ({ page }) => {
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const WHY = "the four folding steps play as shots in order";
  const first = GATE1.concepts[0]!;
  const item = (i: number) => ({ id: `c1-i${i}`, ratio: "9:16", frame_index: i, state: "ready", url: PNG, version: 1, language: "en", funding_source: "agency", videos: [], out_of_date: [], can_regenerate: false, qa_passed: true });
  const approved = { ...first, concept: { ...first.concept, reel: true, reel_why: WHY }, gate1: "approve", items: [item(0), item(1)], reels: [] as unknown[], reel_suggested: true, reel_source: "planner" };
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_2", { ...GATE1, client_review: "none", concepts: [approved] }) });
  await page.route("**/api/reels", (route) => route.fulfill(json(200, { available: true, note: "", max_shots: 10, transition: "fade" })));
  await page.goto("/campaigns/view/?id=k1");
  await expect(page.getByTestId("reel-suggested")).toContainText(`Suggested for this post: ${WHY}`);
  await expectAccessible(page);
});

/** Every control a thumb must hit in `scope` that is smaller than 44 px (ADR-0050). */
async function smallTargets(scope: Locator): Promise<string[]> {
  return scope.evaluate((root) =>
    [...root.querySelectorAll<HTMLElement>("button, select, textarea, summary, a[href], input")]
      .filter((el) => el.checkVisibility())
      .map((el) => {
        // A checkbox or radio is pressed through its label; a link inside a sentence is exempt (WCAG 2.5.8).
        const target = (el.matches("input[type=checkbox], input[type=radio]") && el.closest("label")) || el;
        const { width, height } = target.getBoundingClientRect();
        const inline = el.matches("a") && getComputedStyle(el).display === "inline";
        return inline || (width >= 44 && height >= 44) ? "" : `${el.tagName.toLowerCase()} "${(target.textContent || el.id).trim().slice(0, 40)}" ${Math.round(width)}x${Math.round(height)}`;
      })
      .filter(Boolean),
  );
}

/** Buttons in `scope` that run past the edge of the screen, where the page clips them without a scrollbar. */
async function cutOff(scope: Locator): Promise<string[]> {
  return scope.evaluate((root) =>
    [...root.querySelectorAll("button")].filter((b) => b.checkVisibility() && b.getBoundingClientRect().right > document.documentElement.clientWidth).map((b) => b.textContent ?? ""),
  );
}

test("the concepts review screen works with a thumb at iPhone width (ADR-0050)", async ({ page, isMobile }) => {
  test.skip(!isMobile, "touch targets and sideways scroll at 390 px");
  const first = GATE1.concepts[0]!;
  const long = {
    ...first,
    gate1: "approve",
    reel_suggested: true,
    changes_requested: 1,
    concept: { ...first.concept, hook: "Tiong-Bahru-neighbourhood-mornings: 27 layers, three Crombolonis and one Kouign Amann on the house" },
    copy: {
      ...first.copy,
      placements: ["instagram_feed", "instagram_story", "facebook_feed", "linkedin", "xiaohongshu"].map((placement) => ({
        ...first.copy.placements[0]!,
        placement,
        caption: "Order at https://www.tiongbahrubakery.example/crombolonis/december/buy-three-get-one-free?utm_source=instagram",
        hashtags: ["#tiongbahrubakerychristmascrombolonifestival2026singapore"],
      })),
    },
  };
  await mockApi(page, { ...BASE, plan: plan("awaiting_gate_1", { ...GATE1, concepts: [long], rerun: RERUN, languages_wanted: ["ms"], client_review: "gate_1_and_2", localise_usd: 0.06 }) });
  await page.route("**/api/campaigns/k1/funding**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        options: [
          { source: "agency", label: "The agency's account", available: true, note: "Metered in US dollars.", calls: 1, estimate_usd: 0.3, unit: "US$" },
          { source: "person_higgsfield", label: "My Higgsfield account", available: true, note: "", calls: 1, estimate_usd: null, unit: "Higgsfield credits" },
        ],
      }),
    }),
  );
  await page.goto("/campaigns/view/?id=k1");
  const posts = page.locator("#step-posts");
  const card = page.getByRole("listitem", { name: /Keys: A approve, X reject/ });
  await expect(card).toBeVisible();
  await page.getByRole("radio", { name: /My Higgsfield account/ }).check();

  const check = async () => {
    for (const area of [page.getByRole("group", { name: "Other languages" }), page.locator("#step-gate"), posts]) {
      expect(await smallTargets(area)).toEqual([]);
      expect(await cutOff(area)).toEqual([]);
    }
    // Nothing is cut off: the card holds its content, and only the strip of frames scrolls sideways.
    expect(await card.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    // A phone widens window.innerWidth to fit content that is too wide, so measure against the layout width.
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await expectAccessible(page);
  };
  await check();
  // The forms the card opens are part of the screen too.
  await card.getByRole("button", { name: "Rewrite the captions" }).click();
  await card.getByText("Other languages").click();
  for (const name of ["Edit", "Reject", "Ask for changes (1/3)"]) {
    await card.getByRole("button", { name, exact: true }).click();
    await check();
  }
});
