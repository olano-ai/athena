import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };

// The page asks for the current month and the API answers for the month it was asked; the mock
// does the same, so the test does not depend on today's date.
const MONTH = new Date().toISOString().slice(0, 7);

function view(budget: number | null, cap: number | null = null) {
  return {
    month: MONTH,
    total_usd: 0.47,
    all_usd: 0.52,
    cap_usd: cap,
    over_cap_alert: cap !== null && 0.52 / cap >= 0.8,
    agency: { spent_usd: 0.05, by_provider: [{ name: "google_ai", spent_usd: 0.05 }], by_kind: [{ name: "Image generation", spent_usd: 0.05 }] },
    budget_usd: budget,
    by_provider: [
      { name: "google_ai", spent_usd: 0.3 },
      { name: "anthropic", spent_usd: 0.17 },
    ],
    clients: [
      {
        id: "c1",
        name: "Tiong Bahru Bakery",
        spent_usd: 0.42,
        budget_usd: budget,
        soft_alert_pct: 80,
        over_soft_alert: budget !== null && 0.42 / budget >= 0.8,
        by_provider: [],
        by_step: [
          { name: "Image generation", spent_usd: 0.3 },
          { name: "Planning", spent_usd: 0.12 },
        ],
        campaigns: [{ id: "k1", name: "Crombolonis", spent_usd: 0.42, budget_usd: 0.51, estimate_usd: 0.43, rounds: 3, rounds_beyond: 1 }],
        rounds: 3,
        rounds_beyond: 1,
      },
    ],
  };
}

async function mockApi(page: Page) {
  let budget: number | null = null;
  let cap: number | null = null;
  const sent: unknown[] = [];
  const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill(json(200, ME));
    if (path === "/api/spend") return route.fulfill(json(200, view(budget, cap)));
    if (path === "/api/spend/agency-cap") {
      const body = req.postDataJSON() as { amount_usd: number | null };
      sent.push({ cap: body.amount_usd });
      cap = body.amount_usd;
      return route.fulfill(json(200, view(budget, cap)));
    }
    if (path === "/api/clients/c1/budget") {
      const body = req.postDataJSON() as { amount_usd: number | null };
      sent.push(body);
      budget = body.amount_usd;
      return route.fulfill(json(200, view(budget, cap)));
    }
    return route.fulfill(json(404, { detail: "not mocked" }));
  });
  return sent;
}

test("spend per client against budgets, and setting a budget", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/spend/");
  await expect(page.getByRole("heading", { name: `US$0.52 in ${MONTH}` })).toBeVisible();
  await expect(page.getByText("Clients US$0.47 · agency US$0.05.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tiong Bahru Bakery" })).toBeVisible();
  await expect(page.getByText("No budget set").first()).toBeVisible();
  await expect(page.getByText("Image generation", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("of US$0.43 estimated at Gate 1")).toBeVisible(); // ADR-0044: estimate against actual
  await expect(page.getByText("3 revision rounds, 1 beyond those included")).toBeVisible(); // ADR-0054
  await expect(page.getByText("3 rounds (1 extra)")).toBeVisible();
  const budgetBox = page.getByLabel("Monthly budget for Tiong Bahru Bakery");
  await budgetBox.fill("0.5");
  await budgetBox.press("Enter");
  await expect(page.getByText("Past 80% of the budget.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Report (CSV)" })).toHaveAttribute("href", /report\.csv\?month=/);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(sent[0]).toMatchObject({ amount_usd: 0.5 });
});

test("the agency's own spend shows, and its optional cap can be set and removed", async ({ page }) => {
  const sent = await mockApi(page);
  await page.goto("/spend/");
  await expect(page.getByRole("heading", { name: "The agency", exact: true }).first()).toBeVisible();
  await expect(page.getByText("on work for no client this month")).toBeVisible();
  const capBox = page.getByLabel("The agency's monthly cap on all spend");
  await capBox.fill("0.6");
  await capBox.press("Enter");
  await expect(page.getByText("Past 80% of the agency's cap.")).toBeVisible();
  await expect(page.getByText("of a US$0.60 cap")).toBeVisible();
  await capBox.fill("");
  await capBox.press("Enter");
  await expect(page.getByText("of a US$0.60 cap")).toHaveCount(0);
  expect(sent).toEqual([{ cap: 0.6 }, { cap: null }]);
});
