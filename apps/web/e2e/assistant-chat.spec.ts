import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);
const REPLY = [
  "We have **Tiong Bahru Bakery**. Their site is [tiongbahrubakery.com](https://tiongbahrubakery.com/).",
  "[Open the client](/clients/view/?id=c1) to see their brand library.",
  "",
  "- Brief: draft",
  "- Posts: none yet",
  "",
  "| Campaign | Status |",
  "| --- | --- |",
  "| CNY hampers | brief draft |",
  "",
  "<script>alert(1)</script>",
].join("\n");

type Msg = Record<string, unknown> & { id: string; role: string; text: string };

async function mockApi(page: Page, opts: { failFirst?: boolean; dropFirst?: boolean } = {}) {
  let messages: Msg[] = [];
  let dropNext = Boolean(opts.dropFirst);
  const sent: Record<string, unknown>[] = [];
  let failNext = Boolean(opts.failFirst);
  let n = 0;
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const at = () => new Date(Date.now() + n++ * 1000).toISOString();
  const media = (kind: string, filename: string, mime: string) => ({
    id: `f-${filename}`,
    filename,
    kind,
    mime,
    size: 2048,
    url: `/media/${filename}`,
    readable: kind === "image" || kind === "document",
  });
  await page.route("**/media/**", (r) => r.fulfill({ status: 200, contentType: "image/png", body: PNG }));
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/health") return route.fulfill(json(200, { ok: true }));
    if (path === "/api/assistant/thread") return route.fulfill(json(200, { id: "t1", client_id: null, messages }));
    if (path === "/api/assistant/attachments") {
      const body = req.postDataBuffer()?.toString("latin1") ?? "";
      const name = /filename="([^"]+)"/.exec(body)?.[1] ?? "file";
      const kind = name.endsWith(".png") ? "image" : name.endsWith(".mp3") ? "audio" : name.endsWith(".mp4") ? "video" : "document";
      return route.fulfill(json(201, media(kind, name, kind === "image" ? "image/png" : "application/pdf")));
    }
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as { message: string; file_ids: string[]; replace_from: string | null };
      sent.push(body);
      if (body.replace_from) messages = messages.slice(0, messages.findIndex((m) => m.id === body.replace_from));
      const files = body.file_ids.map((id) => {
        const name = id.replace(/^f-/, "");
        const kind = name.endsWith(".png") ? "image" : name.endsWith(".mp3") ? "audio" : name.endsWith(".mp4") ? "video" : "document";
        return media(kind, name, "application/octet-stream");
      });
      messages.push({ id: `u${n}`, role: "user", text: body.message, tools: [], proposal: null, attachments: files, cost_usd: 0, created_at: at() });
      if (failNext) {
        failNext = false;
        return route.fulfill(json(424, { detail: "The assistant could not answer: the model is down" }));
      }
      messages.push({
        id: `a${n}`,
        role: "assistant",
        text: body.replace_from ? `Edited: ${body.message}` : REPLY,
        tools: [
          { name: "list_clients", why: "Checking the client list", ok: true, summary: "ok" },
          { name: "list_campaigns", why: "Checking their campaigns", ok: true, summary: "ok" },
        ],
        proposal: null,
        attachments: [],
        cost_usd: 0.01,
        created_at: at(),
      });
      if (dropNext) {
        // The phone dropped the connection (Safari: "Load failed"); the server still finished the answer.
        dropNext = false;
        return route.abort("failed");
      }
      return route.fulfill(json(200, { id: "t1", client_id: null, messages }));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

async function openPanel(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  return page.getByRole("dialog", { name: "Assistant" });
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).include("#assistant-drawer").withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help} ${v.nodes.map((x) => x.target.join(" ") + " " + x.failureSummary).join(" | ")}`)).toEqual([]);
}

test("replies are formatted, timed and can be copied, retried and edited", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const sent = await mockApi(page);
  const drawer = await openPanel(page);
  const box = drawer.getByLabel("Ask the assistant");
  await box.fill("which clients do we have?");
  await box.press("Enter");

  // Markdown: bold, a web link that opens in a new tab, an in-app link that stays in this tab, a list and a table;
  // raw HTML stays text.
  await expect(drawer.locator("strong", { hasText: "Tiong Bahru Bakery" })).toBeVisible();
  await expect(drawer.getByRole("link", { name: "tiongbahrubakery.com" })).toHaveAttribute("target", "_blank");
  await expect(drawer.getByRole("link", { name: "Open the client" })).not.toHaveAttribute("target", /.+/);
  await expect(drawer.getByRole("listitem").filter({ hasText: "Brief: draft" })).toBeVisible();
  await expect(drawer.getByRole("cell", { name: "CNY hampers" })).toBeVisible();
  expect(await drawer.locator("script").count()).toBe(0);
  await expect(drawer.getByText("Looked at 2 things")).toBeVisible();
  await expect(drawer.locator("time").first()).toBeVisible();

  await drawer.getByRole("button", { name: "Copy" }).last().click();
  await expect(drawer.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("**Tiong Bahru Bakery**");

  await drawer.getByRole("button", { name: "Retry" }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1]).toMatchObject({ message: "which clients do we have?", replace_from: "u0" });

  await drawer.getByRole("button", { name: "Edit" }).click();
  const edit = drawer.getByLabel("Edit your message");
  await edit.fill("which clients are active?");
  await edit.press("Enter");
  await expect(drawer.getByText("Edited: which clients are active?")).toBeVisible();
  expect(sent[2]).toMatchObject({ message: "which clients are active?" });
  await expect(drawer.getByText("which clients do we have?")).toHaveCount(0);
  await expectAccessible(page);
});

test("a link to an Athena page in a reply opens in the same tab", async ({ page, context }) => {
  await mockApi(page);
  const drawer = await openPanel(page);
  const box = drawer.getByLabel("Ask the assistant");
  await box.fill("which clients do we have?");
  await box.press("Enter");
  await drawer.getByRole("link", { name: "Open the client" }).click();
  await expect(page).toHaveURL(/\/clients\/view\/\?id=c1$/);
  expect(context.pages()).toHaveLength(1);
});

test("a failed turn keeps the question with a Retry button", async ({ page }) => {
  const sent = await mockApi(page, { failFirst: true });
  const drawer = await openPanel(page);
  await drawer.getByLabel("Ask the assistant").fill("yoo are you alive");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("No answer.")).toBeVisible();
  await expect(drawer.getByRole("alert")).toContainText("the model is down");
  await drawer.getByRole("button", { name: "Retry" }).click();
  await expect(drawer.getByText("Edited: yoo are you alive")).toBeVisible(); // the mock's answer to a retry
  expect(sent[1]).toMatchObject({ message: "yoo are you alive", replace_from: "u0" });
  await expect(drawer.getByText("yoo are you alive", { exact: true })).toHaveCount(1); // not duplicated
  await expect(drawer.getByText("No answer.")).toHaveCount(0);
});

test("files attach, upload and show as pictures, players and links", async ({ page }) => {
  const sent = await mockApi(page);
  const drawer = await openPanel(page);
  await drawer.locator('input[type="file"]').setInputFiles([
    { name: "shop.png", mimeType: "image/png", buffer: PNG },
    { name: "voice.mp3", mimeType: "audio/mpeg", buffer: Buffer.from("ID3") },
    { name: "clip.mp4", mimeType: "video/mp4", buffer: Buffer.from("ftyp") },
    { name: "brief.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") },
  ]);
  const chips = drawer.getByLabel("Attached files");
  await expect(chips.getByRole("button", { name: /^Remove / })).toHaveCount(4);
  await chips.getByRole("button", { name: "Remove clip.mp4" }).click();
  await expect(chips.getByRole("button", { name: /^Remove / })).toHaveCount(3);
  await drawer.getByLabel("Ask the assistant").fill("What is in these?");
  await drawer.getByRole("button", { name: "Send" }).click();

  await expect(drawer.getByRole("img", { name: "shop.png" })).toBeVisible();
  await expect(drawer.locator('audio[aria-label="voice.mp3"]')).toHaveAttribute("controls", "");
  await expect(drawer.getByRole("link", { name: /brief\.pdf/ })).toHaveAttribute("href", "/media/brief.pdf");
  expect(sent[0]).toMatchObject({ file_ids: ["f-shop.png", "f-voice.mp3", "f-brief.pdf"] });
  await expect(drawer.getByLabel("Attached files")).toHaveCount(0); // the composer is empty again
  await expectAccessible(page);
});

test("speaking fills the message box as the words are recognised", async ({ page }) => {
  await page.addInitScript(() => {
    type Handler = ((e: unknown) => void) | null;
    class FakeRecognition {
      lang = "";
      continuous = false;
      interimResults = false;
      onresult: Handler = null;
      onerror: Handler = null;
      onend: (() => void) | null = null;
      start() {
        const say = (parts: [string, boolean][]) =>
          this.onresult?.({ resultIndex: 0, results: parts.map(([t, f]) => Object.assign([{ transcript: t }], { isFinal: f })) });
        setTimeout(() => say([["what is", false]]), 50);
        setTimeout(() => say([["what is pending", true]]), 400);
        setTimeout(() => say([["what is pending", true], [" for CNY", false]]), 700);
      }
      stop() {
        this.onend?.();
      }
      abort() {}
    }
    const w = window as unknown as { webkitSpeechRecognition: unknown; SpeechRecognition: unknown };
    w.SpeechRecognition = FakeRecognition;
    w.webkitSpeechRecognition = FakeRecognition;
  });
  const sent = await mockApi(page);
  const drawer = await openPanel(page);
  const box = drawer.getByLabel("Ask the assistant");
  await box.fill("Hi,");
  await drawer.getByRole("button", { name: "Speak your message" }).click();
  await expect(drawer.getByRole("button", { name: "Stop voice input" })).toHaveAttribute("aria-pressed", "true");
  await expect(box).toHaveValue("Hi, what is");
  await expect(box).toHaveValue("Hi, what is pending for CNY");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toMatchObject({ message: "Hi, what is pending for CNY" });
  await expect(drawer.getByRole("button", { name: "Speak your message" })).toBeVisible();
});

async function mockModes(page: Page) {
  const messages: Msg[] = [];
  const chats: Record<string, unknown>[] = [];
  const outcomes: Record<string, unknown>[] = [];
  const created: Record<string, unknown>[] = [];
  const studio: Record<string, unknown>[] = [];
  let postLooks = 0;
  const postSet = () => {
    const ready = postLooks >= 3;
    const step = (name: string, status: string, note = "") => ({ step: name, status, started_at: at(), finished_at: status === "running" ? null : at(), done: 0, total: 0, note, items: [], ai_calls: 0, cost_usd: 0 });
    return {
      id: "p9",
      client_id: "c9",
      state: ready ? "ready" : "producing",
      headline: "New croissant",
      family: "bottom-scrim",
      file_id: null,
      created_at: at(),
      items: [
        ready
          ? { id: "pi1", ratio: "4:5", state: "ready", url: "data:image/png;base64,iVBORw0KGgo=", steps: [step("spec.compile", "succeeded"), step("image.generate", "succeeded"), step("qa.check", "succeeded")] }
          : { id: "pi1", ratio: "4:5", state: "generating", steps: [step("spec.compile", "succeeded"), step("image.generate", "running", "Generating at 1080 x 1350")] },
      ],
    };
  };
  const studioMedia: Record<string, Record<string, unknown>> = {
    pic1: { id: "pic1", filename: "picture-1.png", kind: "image", mime: "image/png", size: 2048, url: "/media/picture-1.png", readable: true },
    vid1: { id: "vid1", filename: "video-1.mp4", kind: "video", mime: "video/mp4", size: 4096, url: "/media/video-1.mp4", readable: false },
  };
  let looks = 0;
  let builds = 0;
  let n = 0;
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  const at = () => new Date(Date.now() + n++ * 1000).toISOString();
  const proposal = (action: string, summary: string, args: Record<string, unknown>) => ({ action, summary, changes: [`**${summary}**`], args, cost_note: "No cost." });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/assistant/thread") return route.fulfill(json(200, { id: "t1", client_id: null, messages }));
    const job = (over: Record<string, unknown>) => ({
      id: "job1", kind: "image", status: "done", prompt: "p", model: "google_ai/gemini-3-pro-image", estimate_usd: 0.134, cost_usd: 0.134,
      client_id: null, campaign_id: null, attributed_to: "the agency", error: null, result: null, poll_seconds: null, created_at: at(), ...over,
    });
    if (path === "/api/studio/images") {
      studio.push(req.postDataJSON() as Record<string, unknown>);
      return route.fulfill(json(201, job({ result: studioMedia.pic1 })));
    }
    if (path === "/api/studio/videos") {
      studio.push(req.postDataJSON() as Record<string, unknown>);
      return route.fulfill(json(202, job({ id: "vjob", kind: "video", status: "running", model: "higgsfield/kling-3.0-std", estimate_usd: 0.5, cost_usd: 0, poll_seconds: 1 })));
    }
    if (path === "/api/studio/jobs/vjob") {
      looks += 1;
      const ready = looks >= 2;
      return route.fulfill(json(200, job({ id: "vjob", kind: "video", status: ready ? "done" : "running", model: "higgsfield/kling-3.0-std", cost_usd: ready ? 0.5 : 0, poll_seconds: 1, result: ready ? studioMedia.vid1 : null })));
    }
    if (path === "/api/clients/c9/brand-library/build") {
      builds += 1;
      return route.fulfill(json(202, { client_id: "c9", website_url: "https://www.gentlemonster.com/sg", build: null, draft: null, candidates: null, social: [], confirmed: null, version: null, confirmed_by: null, confirmed_at: null, logo_url: null }));
    }
    if (path === "/api/clients/c9/brand-library") {
      looks += 1;
      const ran = (name: string, status: string, note: string) => ({ step: name, status, started_at: at(), finished_at: status === "running" ? null : at(), done: 0, total: 0, note, items: [], ai_calls: 0, cost_usd: 0 });
      const ready = looks >= 3;
      const steps = [
        ran("ingest.crawl", "succeeded", "Read 6 pages"),
        ran("brand.measure", ready ? "succeeded" : "running", ready ? "4 colours, 2 fonts, 1 logo and 5 products found" : "Measuring colours, fonts and logos"),
        ...(ready ? [ran("social.analyse", "succeeded", "Instagram gentlemonster: read"), ran("brand.interpret", "succeeded", "Brand kit, company profile and 5 products written")] : []),
      ];
      const build = { run_id: "b1", state: ready ? "awaiting_review" : "measuring", error: null, crawler: "firecrawl", pages: [], skipped: [], cost_usd: ready ? 0.12 : 0.02, started_at: at(), updated_at: at(), steps };
      return route.fulfill(json(200, { client_id: "c9", website_url: "https://www.gentlemonster.com/sg", build, draft: null, candidates: null, social: [], confirmed: null, version: null, confirmed_by: null, confirmed_at: null, logo_url: null }));
    }
    if (path === "/api/layouts") return route.fulfill(json(200, []));
    if (path === "/api/clients/c9/posts" && req.method() === "POST") return route.fulfill(json(201, postSet()));
    if (path === "/api/posts/p9") {
      postLooks += 1;
      return route.fulfill(json(200, postSet()));
    }
    if (path === "/api/clients" && req.method() === "POST") {
      const body = req.postDataJSON() as Record<string, unknown>;
      created.push(body);
      return route.fulfill(json(201, { id: "c9", name: body.name, archived: false, created_at: at(), files: 0, ...body }));
    }
    const outcome = /^\/api\/assistant\/messages\/([^/]+)\/outcome$/.exec(path);
    if (outcome) {
      const body = req.postDataJSON() as Record<string, unknown>;
      outcomes.push({ id: outcome[1], ...body });
      const m = messages.find((x) => x.id === outcome[1])!;
      m.outcome = body;
      const ids = (body.media_ids as string[] | undefined) ?? [];
      m.outcome_media = ids.map((id) => studioMedia[id]).filter(Boolean);
      return route.fulfill(json(200, m));
    }
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as { message: string; autonomy: string; automatic: boolean };
      chats.push(body);
      messages.push({ id: `u${n}`, role: "user", text: body.message, tools: [], proposal: null, attachments: [], automatic: body.automatic, auto_apply: false, cost_usd: 0, created_at: at() });
      const auto = body.autonomy === "auto";
      let reply: Msg;
      if (body.automatic) {
        reply = { id: `a${n}`, role: "assistant", text: "Added **Gentle Monster** with its website and Instagram.", proposal: null, auto_apply: false };
      } else if (/video/i.test(body.message)) {
        reply = { id: `a${n}`, role: "assistant", text: "A short clip from that picture.", proposal: proposal("generate_video", "Make a 5 s video", { image_id: "pic1", prompt: "Steam rises", duration: 5 }), auto_apply: auto };
      } else if (/picture/i.test(body.message)) {
        reply = { id: `a${n}`, role: "assistant", text: "Here is a picture idea.", proposal: proposal("generate_image", "Make a croissant picture", { prompt: "A croissant", ratio: "4:5", reference_ids: ["att1"] }), auto_apply: auto };
      } else if (/post about/i.test(body.message)) {
        reply = { id: `a${n}`, role: "assistant", text: "One post, generated.", proposal: proposal("make_posts", "Make a post about the new croissant", { client_id: "c9", source: "generate", idea: "A croissant on a marble counter", headline: "New croissant", ratios: ["4:5"] }), auto_apply: false };
      } else if (/brand/i.test(body.message)) {
        reply = { id: `a${n}`, role: "assistant", text: "I can build it from the website.", proposal: proposal("build_brand_library", "Build Gentle Monster's brand library", { client_id: "c9" }), auto_apply: auto };
      } else if (/delete/i.test(body.message)) {
        reply = { id: `a${n}`, role: "assistant", text: "Here is the change.", proposal: proposal("delete_campaign", "Delete the old campaign", { campaign_id: "k1" }), auto_apply: false };
      } else if (body.autonomy === "plan") {
        reply = { id: `a${n}`, role: "assistant", text: "**Planned step:** Add Gentle Monster\n\nNothing was changed.", proposal: null, auto_apply: false };
      } else {
        const args = { name: "Gentle Monster", website_url: "https://www.gentlemonster.com/sg/en", instagram: "gentlemonster" };
        reply = { id: `a${n}`, role: "assistant", text: "I can add it.", proposal: proposal("create_client", "Add Gentle Monster", args), auto_apply: auto };
      }
      messages.push({ tools: [], attachments: [], automatic: false, cost_usd: 0, created_at: at(), ...reply });
      return route.fulfill(json(200, { id: "t1", client_id: null, messages }));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return { chats, outcomes, created, studio, builds: () => builds };
}

test("applying stays in the panel, links onwards, and the panel stays open on the next page", async ({ page }) => {
  const { outcomes, created } = await mockModes(page);
  const drawer = await openPanel(page);
  await drawer.getByLabel("Ask the assistant").fill("create a new client: Gentle Monster");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.locator("strong", { hasText: "Add Gentle Monster" })).toBeVisible(); // Markdown in the card
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText("Applied", { exact: true })).toBeVisible();
  expect(created[0]).toMatchObject({ name: "Gentle Monster", website_url: "https://www.gentlemonster.com/sg/en", instagram: "gentlemonster" });
  await expect.poll(() => outcomes.length).toBe(1);
  expect(outcomes[0]).toMatchObject({ status: "applied", href: "/clients/view/?id=c9", automatic: false });
  await expect(page).toHaveURL(/\/$/); // no jump to another page
  await drawer.getByRole("link", { name: /Open Gentle Monster/ }).click();
  await expect(page).toHaveURL(/\/clients\/view\/\?id=c9/);
  await expect(page.getByRole("dialog", { name: "Assistant" })).toBeVisible(); // still open after navigating
  await expect(page.getByRole("dialog", { name: "Assistant" }).getByText("Applied", { exact: true })).toBeVisible(); // outcome kept
});

test("Auto mode applies and carries on; risky changes still wait; Plan is sent as plan", async ({ page }) => {
  const { chats, outcomes, created } = await mockModes(page);
  const drawer = await openPanel(page);
  const modes = drawer.getByRole("radiogroup", { name: "How changes are made" });
  await expect(modes.getByRole("radio", { name: "Manual" })).toHaveAttribute("aria-checked", "true");
  await modes.getByRole("radio", { name: "Auto" }).click();
  await drawer.getByLabel("Ask the assistant").fill("create a new client: Gentle Monster");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Applied automatically")).toBeVisible();
  await expect(drawer.getByText("Auto mode carried on")).toBeVisible();
  await expect(drawer.getByText("with its website and Instagram")).toBeVisible();
  expect(created).toHaveLength(1);
  expect(chats[1]).toMatchObject({ automatic: true, autonomy: "auto" });
  expect(String(chats[1]!.message)).toContain("Added Gentle Monster (client id c9)");
  expect(outcomes[0]).toMatchObject({ status: "applied", automatic: true });

  await drawer.getByLabel("Ask the assistant").fill("delete the old campaign");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Auto mode always asks before this.")).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Apply" })).toBeVisible();
  expect(chats).toHaveLength(3); // no carry-on: it waits for the user

  await modes.getByRole("radio", { name: "Plan" }).click();
  await drawer.getByLabel("Ask the assistant").fill("add Gentle Monster");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByText("Nothing was changed.")).toBeVisible();
  expect(chats[3]).toMatchObject({ autonomy: "plan" });
  await expectAccessible(page);
});

test("pictures and videos made from the chat show in the card, the video once it is ready", async ({ page }) => {
  await page.route("**/media/**", (r) => r.fulfill({ status: 200, contentType: "image/png", body: PNG }));
  const { studio, outcomes } = await mockModes(page);
  const drawer = await openPanel(page);
  await drawer.getByLabel("Ask the assistant").fill("make a picture of a croissant");
  await drawer.getByRole("button", { name: "Send" }).click();
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByRole("img", { name: "picture-1.png" })).toBeVisible();
  await expect(drawer.getByText(/Made a picture for the agency/)).toBeVisible();
  expect(studio[0]).toMatchObject({ prompt: "A croissant", ratio: "4:5", reference_ids: ["att1"], client_id: null });

  await drawer.getByLabel("Ask the assistant").fill("now a video of it");
  await drawer.getByRole("button", { name: "Send" }).click();
  await drawer.getByRole("button", { name: "Apply" }).last().click();
  await expect(drawer.getByText(/Making the video/)).toBeVisible();
  await expect(drawer.locator('video[aria-label="video-1.mp4"]')).toBeVisible({ timeout: 10000 });
  expect(studio[1]).toMatchObject({ image_id: "pic1", prompt: "Steam rises", duration: 5 });
  expect(outcomes.at(-1)).toMatchObject({ status: "applied", media_ids: ["vid1"], job_id: null });
  await expectAccessible(page);
});

test("on a phone the message box is 16px (so Safari does not zoom), keeps Send on screen and draws no extra ring", async ({ page }) => {
  await mockApi(page);
  const drawer = await openPanel(page);
  const box = drawer.getByLabel("Ask the assistant");
  await box.click();
  const look = await box.evaluate((el) => {
    const s = getComputedStyle(el);
    return { font: s.fontSize, outline: s.outlineStyle };
  });
  expect(look.outline).toBe("none"); // the frame around it shows focus, softly
  const phone = (page.viewportSize()?.width ?? 1000) < 640;
  expect(look.font).toBe(phone ? "16px" : "14px");
  const send = await drawer.getByRole("button", { name: "Send", exact: true }).boundingBox();
  expect(send && send.x + send.width).toBeLessThanOrEqual(page.viewportSize()?.width ?? 0);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("a brand library build started from the chat shows its steps live in the card, one click from the library", async ({ page }) => {
  const { outcomes, builds } = await mockModes(page);
  const drawer = await openPanel(page);
  await drawer.getByLabel("Ask the assistant").fill("build the brand kit for Gentle Monster");
  await drawer.getByRole("button", { name: "Send" }).click();
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText("Applied", { exact: true })).toBeVisible();
  expect(builds()).toBe(1);
  // The card follows the build: each step with what it is doing, then what it did.
  const steps = drawer.getByRole("list", { name: "Brand library build" });
  await expect(steps.getByText(/Measure the brand: Working on it now/)).toBeVisible();
  await expect(steps.getByText("Measuring colours, fonts and logos")).toBeVisible();
  await expect(drawer.getByText("Built: ready for you to check")).toBeVisible({ timeout: 15_000 });
  await expect(steps.getByText(/You check and confirm: Waiting for you/)).toBeVisible();
  await expect(drawer.getByRole("link", { name: "Check the brand library" })).toHaveAttribute("href", "/clients/brand/?id=c9");
  await expect.poll(() => outcomes.length).toBe(1);
  expect(outcomes[0]).toMatchObject({ status: "applied", href: "/clients/brand/?id=c9" });
  await expectAccessible(page);
});

test("a message cut off by the phone does not show an error: the answer arrives once the server has it", async ({ page }) => {
  await mockApi(page, { dropFirst: true });
  const drawer = await openPanel(page);
  const box = drawer.getByLabel("Ask the assistant");
  await box.fill("how to get started with this client");
  await box.press("Enter");
  await expect(drawer.getByText(/The connection dropped while waiting/)).toBeVisible();
  await expect(drawer.getByText("Load failed")).toHaveCount(0);
  await expect(page.getByText("Athena is updating.")).toHaveCount(0); // the server answered /api/health
  await expect(drawer.locator("strong", { hasText: "Tiong Bahru Bakery" })).toBeVisible({ timeout: 15_000 });
  await expect(drawer.getByText(/The connection dropped while waiting/)).toHaveCount(0);
  await expectAccessible(page);
});

test("a post started from the chat shows its picture's steps live in the card, one click from the post (ADR-0067)", async ({ page }) => {
  await mockModes(page);
  const drawer = await openPanel(page);
  await drawer.getByLabel("Ask the assistant").fill("make a post about the new croissant");
  await drawer.getByRole("button", { name: "Send" }).click();
  await drawer.getByRole("button", { name: "Apply" }).click();
  await expect(drawer.getByText("Applied", { exact: true })).toBeVisible();
  const steps = drawer.getByRole("list", { name: "How the 4:5 picture is being made" });
  await expect(steps.getByText(/Generate the picture: Working on it now/)).toBeVisible();
  await expect(steps.getByText("Generating at 1080 x 1350")).toBeVisible();
  await expect(drawer.getByText("1 of 1 picture ready")).toBeVisible({ timeout: 15_000 });
  await expect(drawer.getByRole("link", { name: "Open the post", exact: true })).toHaveAttribute("href", "/posts/view/?id=p9");
  await expectAccessible(page);
});
