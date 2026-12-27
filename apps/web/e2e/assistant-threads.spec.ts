import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };

type Msg = { id: string; role: string; text: string; tools: never[]; proposal: null; attachments: never[]; cost_usd: number; input_tokens?: number | null; created_at: string };
type T = { id: string; title: string | null; messages: Msg[]; deleted?: boolean; updated: number };

/** A server with several conversations: list, open, start, rename, delete and chat in one (ADR-0066). */
async function mockApi(page: Page) {
  let n = 0;
  const at = () => new Date(Date.UTC(2026, 10, 8, 4, 0, n++)).toISOString();
  const msg = (role: string, text: string, input_tokens: number | null = null): Msg => ({ id: `m${n}`, role, text, tools: [], proposal: null, attachments: [], cost_usd: 0.01, input_tokens, created_at: at() });
  const threads: T[] = [
    { id: "t1", title: null, messages: [msg("user", "Ideas for the CNY hamper post"), msg("assistant", "Three ideas…", 14_200)], updated: 2 },
    { id: "t2", title: "Gentle Monster research", messages: [msg("user", "What are their shops?"), msg("assistant", "Five in Singapore.", 9_800)], updated: 1 },
  ];
  const sent: Record<string, unknown>[] = [];
  const live = () => threads.filter((t) => !t.deleted).sort((a, b) => b.updated - a.updated);
  const title = (t: T) => t.title ?? t.messages.find((m) => m.role === "user")?.text ?? "New chat";
  const view = (t: T) => {
    const last = [...t.messages].reverse().find((m) => m.role === "assistant" && m.input_tokens)?.input_tokens ?? null;
    return { id: t.id, client_id: null, title: title(t), messages: t.messages, context: { last_input_tokens: last, history_messages: 16, messages: t.messages.length, remembered: Math.min(16, t.messages.length) } };
  };
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/assistant/thread") {
      const want = url.searchParams.get("thread_id");
      const t = want ? live().find((x) => x.id === want) : live()[0];
      return t ? route.fulfill(json(200, view(t))) : route.fulfill(json(404, { detail: "No such conversation." }));
    }
    if (path === "/api/assistant/threads" && req.method() === "GET")
      return route.fulfill(
        json(
          200,
          live().map((t) => ({ id: t.id, title: title(t), messages: t.messages.length, preview: t.messages.at(-1)?.text ?? "", updated_at: "2026-11-08T04:00:00Z", created_at: "2026-11-08T04:00:00Z" })),
        ),
      );
    if (path === "/api/assistant/threads" && req.method() === "POST") {
      const t: T = { id: `t${threads.length + 1}`, title: null, messages: [], updated: 10 + n };
      threads.push(t);
      return route.fulfill(json(201, view(t)));
    }
    const one = /^\/api\/assistant\/threads\/(.+)$/.exec(path);
    if (one) {
      const t = threads.find((x) => x.id === one[1]);
      if (!t) return route.fulfill(json(404, { detail: "No such conversation." }));
      if (req.method() === "PATCH") {
        t.title = (req.postDataJSON() as { title: string }).title;
        return route.fulfill(json(200, { id: t.id, title: t.title, messages: t.messages.length, preview: "", updated_at: "2026-11-08T04:00:00Z", created_at: "2026-11-08T04:00:00Z" }));
      }
      t.deleted = true;
      return route.fulfill({ status: 204, body: "" });
    }
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as { message: string; thread_id: string | null };
      sent.push(body);
      const t = threads.find((x) => x.id === body.thread_id) ?? live()[0];
      if (!t) return route.fulfill(json(404, { detail: "No such conversation." }));
      t.messages.push(msg("user", body.message), msg("assistant", `Answer to: ${body.message}`, 21_500));
      t.updated = 100 + n;
      return route.fulfill(json(200, view(t)));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return { sent, threads };
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("conversations: start a new one, go back to an earlier one, rename, delete, and see the context used", async ({ page }) => {
  const { sent, threads } = await mockApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Assistant" }).filter({ visible: true }).first().click();
  const panel = page.getByRole("dialog", { name: "Assistant" });
  // The latest conversation opens, with its name and the context its last answer used.
  await expect(panel.getByText("Three ideas…")).toBeVisible();
  await expect(panel.getByText("Ideas for the CNY hamper post", { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("14k tokens")).toBeVisible();

  // A new chat starts empty; the next message goes to it.
  await panel.getByRole("button", { name: "New chat" }).click();
  await expect(panel.getByText("Three ideas…")).toHaveCount(0);
  await panel.getByRole("textbox", { name: "Ask the assistant" }).fill("Draft a Deepavali post");
  await panel.getByRole("button", { name: "Send", exact: true }).click();
  await expect(panel.getByText("Answer to: Draft a Deepavali post")).toBeVisible();
  expect(sent.at(-1)).toMatchObject({ thread_id: "t3" });
  await expect(panel.getByText("22k tokens")).toBeVisible();

  // The list: every conversation; open an earlier one and carry on there.
  await panel.getByRole("button", { name: "Conversations" }).click();
  const list = panel.getByRole("list", { name: "Your conversations" });
  await expect(list.getByRole("listitem")).toHaveCount(3);
  await expectAccessible(page);
  await list.getByRole("button", { name: /^Gentle Monster research/ }).click();
  await expect(panel.getByText("Five in Singapore.")).toBeVisible();
  await panel.getByRole("textbox", { name: "Ask the assistant" }).fill("And their opening hours?");
  await panel.getByRole("button", { name: "Send", exact: true }).click();
  await expect(panel.getByText("Answer to: And their opening hours?")).toBeVisible();
  expect(sent.at(-1)).toMatchObject({ thread_id: "t2" });

  // Rename from the bar above the messages.
  await panel.getByRole("button", { name: /^Gentle Monster research\s?: rename/ }).click();
  await panel.getByRole("textbox", { name: "Name of this conversation" }).fill("GM shops and hours");
  await panel.getByRole("button", { name: "Save the name" }).click();
  await expect(panel.getByText("GM shops and hours")).toBeVisible();
  expect(threads.find((t) => t.id === "t2")?.title).toBe("GM shops and hours");

  // Delete the open one from the list: it asks first, then the latest left opens.
  await panel.getByRole("button", { name: "Conversations" }).click();
  await list.getByRole("button", { name: "Delete GM shops and hours" }).click();
  await list.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(list.getByRole("listitem")).toHaveCount(2);
  expect(threads.find((t) => t.id === "t2")?.deleted).toBe(true);
  await panel.getByRole("button", { name: "Back to the conversation" }).click();
  await expect(panel.getByText("Answer to: Draft a Deepavali post")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
