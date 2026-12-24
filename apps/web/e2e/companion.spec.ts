import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = {
  username: "ada@agency.example",
  display_name: "Ada Admin",
  role: "admin",
  working_as: "Ada",
};
const CLIENT = {
  id: "c1",
  name: "Kampong Crumb",
  website_url: null,
  instagram: null,
  facebook: null,
  notes: null,
  round_allowance: 2,
  round_outcome: "billable",
  client_review: "gate_2",
  auto_gate1: false,
  auto_gate1_hours: 24,
  auto_gate2: false,
  auto_regenerate: false,
  languages: [],
  links: [],
  archived: false,
  created_by: "ada@agency.example (Ada)",
  created_at: "2026-11-08T08:00:00Z",
  files: 0,
};
const FIND = {
  key: "competitors.find",
  kind: "next",
  title: "Find the competitors",
  detail:
    "I can search for them; you keep the ones that matter and add your own notes.",
  message:
    "Find Kampong Crumb's main competitors in Singapore and suggest them to me.",
  href: "/clients/view/?id=c1#competitors",
};
const LINKS = {
  ...FIND,
  key: "client.links",
  title: "Add Kampong Crumb's website and social pages",
  message:
    "Help me find Kampong Crumb's website and social pages, and add them.",
};

async function mockApi(page: Page) {
  let steps = [LINKS, FIND];
  const sent: Record<string, unknown>[] = [];
  const messages: Record<string, unknown>[] = [];
  let n = 0;
  const json = (status: number, body?: unknown) => ({
    status,
    contentType: "application/json",
    body: body === undefined ? "" : JSON.stringify(body),
  });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/health") return route.fulfill(json(200, { ok: true }));
    if (path === "/api/clients/c1") return route.fulfill(json(200, CLIENT));
    if (path === "/api/suggestions") return route.fulfill(json(200, steps));
    if (path === "/api/suggestions/dismiss") {
      const body = req.postDataJSON() as { key: string; mode: string };
      sent.push({ dismiss: body });
      steps = steps.filter((s) => s.key !== body.key);
      return route.fulfill({ status: 204 });
    }
    if (path === "/api/assistant/thread")
      return route.fulfill(json(200, { id: "t1", client_id: "c1", messages }));
    if (path === "/api/assistant/chat") {
      const body = req.postDataJSON() as {
        message: string;
        context: { client_id: string | null };
      };
      sent.push({ chat: body.message, client: body.context.client_id });
      n += 1;
      messages.push({
        id: `u${n}`,
        role: "user",
        text: body.message,
        tools: [],
        proposal: null,
        attachments: [],
        cost_usd: 0,
        created_at: new Date().toISOString(),
      });
      messages.push({
        id: `a${n}`,
        role: "assistant",
        text:
          n === 1
            ? "I found **Tiong Bahru Bakery** and **Bakery Brera**. Shall I add them?"
            : "Adding them now.",
        tools: [
          {
            name: "web_search",
            why: "Searching for bakeries in Singapore",
            ok: true,
            summary: "ok",
          },
        ],
        proposal: null,
        attachments: [],
        cost_usd: 0.01,
        choices:
          n === 1
            ? [
                { label: "Add both", message: "Add both as competitors." },
                {
                  label: "I'll add my own",
                  message: "I will add the competitors myself.",
                },
              ]
            : [],
        created_at: new Date().toISOString(),
      });
      return route.fulfill(json(200, { id: "t1", client_id: "c1", messages }));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

test("the companion suggests the next step; Yes hands it to the assistant, whose replies offer choices", async ({
  page,
}) => {
  const sent = await mockApi(page);
  await page.goto("/clients/view/?id=c1");
  const card = page.getByRole("complementary", {
    name: "Assistant suggestion",
  });
  await expect(
    card.getByText("Add Kampong Crumb's website and social pages"),
  ).toBeVisible();
  const results = await new AxeBuilder({ page })
    .include('[aria-label="Assistant suggestion"]')
    .withTags(["wcag2a", "wcag2aa", "wcag22aa"])
    .analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  // "Don't ask again" turns that kind of step off; the next one shows.
  await card.getByRole("button", { name: "Don't ask again" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      dismiss: { key: "client.links", client_id: "c1", mode: "never" },
    });
  await expect(card.getByText("Find the competitors")).toBeVisible();
  // "Yes, help me" opens the assistant with the step's message, sent with the client on screen.
  await card.getByRole("button", { name: "Yes, help me" }).click();
  const drawer = page.getByRole("dialog", { name: "Assistant" });
  await expect(drawer.getByText("Bakery Brera")).toBeVisible();
  expect(sent.find((s) => "chat" in s)).toEqual({
    chat: FIND.message,
    client: "c1",
  });
  await expect(card).toHaveCount(0); // the companion steps aside while the assistant is open
  // The reply's choices are buttons; one click sends its message.
  await drawer
    .getByRole("group", { name: "Suggested replies" })
    .getByRole("button", { name: "Add both" })
    .click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({ chat: "Add both as competitors.", client: "c1" });
  await expect(drawer.getByText("Adding them now.")).toBeVisible();
  await expect(
    drawer.getByRole("group", { name: "Suggested replies" }),
  ).toHaveCount(0); // only on the latest reply
});

test("Not now hides the suggestion, and nothing pops up while typing", async ({
  page,
}) => {
  const sent = await mockApi(page);
  await page.goto("/clients/view/?id=c1");
  const card = page.getByRole("complementary", {
    name: "Assistant suggestion",
  });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Not now" }).first().click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      dismiss: { key: "client.links", client_id: "c1", mode: "later" },
    });
  await expect(card.getByText("Find the competitors")).toBeVisible();
  await page.getByLabel("Client name").focus();
  await expect(card).toHaveCount(0);
});

test("a link to a section opens that section, even though the page loads its data first", async ({ page }) => {
  await mockApi(page);
  await page.goto("/clients/view/?id=c1#competitors");
  const heading = page.getByRole("heading", { name: "Competitors" });
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport();
  // The companion's "Open it" goes to the section the step is about.
  await page.goto("/clients/view/?id=c1");
  const card = page.getByRole("complementary", { name: "Assistant suggestion" });
  await card.getByRole("button", { name: "Don't ask again" }).click();
  await expect(card.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/clients/view/?id=c1#competitors");
});
