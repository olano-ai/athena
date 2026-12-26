import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ME = { username: "ada@agency.example", display_name: "Ada Admin", role: "admin", working_as: "Ada" };
const PASSWORD = "a long enough passphrase";

/** A fake API with the same contract as the core service's auth routes (ADR-0080). */
async function mockApi(page: Page, opts: { lockedOut?: boolean; google?: boolean; setupNeeded?: boolean } = {}) {
  let me: typeof ME | null = null;
  let setupNeeded = Boolean(opts.setupNeeded);
  const used = new Set<string>();
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const json = (status: number, body?: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: body === undefined ? "" : JSON.stringify(body) });
    if (path === "/api/auth/me") return me ? json(200, me) : json(401, { detail: "Not signed in." });
    if (path === "/api/auth/methods") return json(200, { password: true, google: Boolean(opts.google), setup_needed: setupNeeded });
    if (path === "/api/auth/login") {
      if (opts.lockedOut) return json(429, { detail: "locked" });
      const body = req.postDataJSON() as { username: string; password: string };
      if (body.username.toLowerCase() !== ME.username || body.password !== PASSWORD) return json(401, { detail: "no" });
      me = { ...ME };
      return json(200, me);
    }
    if (path === "/api/auth/setup") {
      if (!setupNeeded) return json(409, { detail: "Athena is already set up. Sign in instead." });
      const body = req.postDataJSON() as { email: string; display_name: string };
      setupNeeded = false;
      me = { username: body.email.toLowerCase(), display_name: body.display_name, role: "admin", working_as: body.display_name.split(" ")[0] ?? body.display_name };
      return json(200, me);
    }
    if (path === "/api/auth/link") {
      const token = url.searchParams.get("token") ?? "";
      if (token !== "good-token-1234567890" || used.has(token)) return json(404, { detail: "This link has expired or was already used. Ask an admin for a new one." });
      return json(200, { email: "pat@agency.example", display_name: "Pat Lee", purpose: "invite" });
    }
    if (path === "/api/auth/password") {
      const body = req.postDataJSON() as { token: string; password: string };
      used.add(body.token);
      me = { username: "pat@agency.example", display_name: "Pat Lee", role: "producer", working_as: "Pat" };
      return json(200, me);
    }
    if (path === "/api/auth/logout") {
      me = null;
      return route.fulfill({ status: 204 });
    }
    return json(404, { detail: "not mocked" });
  });
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

test("signed-out visitors land on sign-in, which is accessible", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page).toHaveURL(/\/sign-in\/$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(/Use your email and password/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign in with Google" })).toHaveCount(0);
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
});

test("a wrong password shows a readable error", async ({ page }) => {
  await mockApi(page);
  await page.goto("/sign-in/");
  await page.getByLabel("Email").fill(ME.username);
  await page.getByLabel("Password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("#sign-in-error")).toHaveText("That email and password do not match.");
});

test("a lockout says how long to wait", async ({ page }) => {
  await mockApi(page, { lockedOut: true });
  await page.goto("/sign-in/");
  await page.getByLabel("Email").fill(ME.username);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("#sign-in-error")).toContainText("15 minutes");
});

test("signing in goes straight to the home screen, greeting the person", async ({ page }) => {
  await mockApi(page);
  await page.goto("/sign-in/");
  await page.getByLabel("Email").fill(ME.username);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/Hello, Ada/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch person" })).toHaveCount(0);
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);

  // On a phone the sidebar is a drawer behind the menu button.
  const menu = page.getByRole("button", { name: "Open the menu" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("button", { name: "Sign out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/sign-in\/$/);
});

test("Google sign-in shows when it is set up, and explains a refusal", async ({ page }) => {
  await mockApi(page, { google: true });
  await page.goto("/sign-in/?error=google_not_allowed");
  const google = page.getByRole("link", { name: "Sign in with Google" });
  await expect(google).toHaveAttribute("href", "/api/auth/google/start");
  await expect(page.getByRole("alert").filter({ hasText: "not on this Athena team" })).toBeVisible();
  await expect(page.getByText("Or use your email and password.")).toBeVisible();
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
});

test("a fresh install shows the setup screen, which makes the first admin", async ({ page }) => {
  await mockApi(page, { setupNeeded: true });
  await page.goto("/sign-in/");
  await expect(page.getByRole("heading", { name: "Set up Athena" })).toBeVisible();
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
  await page.getByLabel("Your name").fill("Grace Hopper");
  await page.getByLabel("Email").fill("grace@agency.example");
  await page.getByLabel("Password", { exact: true }).fill("short");
  await expect(page.getByText("Use at least 10 characters.")).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Type it again").fill(PASSWORD + "x");
  await expect(page.getByText("The two passwords do not match.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create the admin account" })).toBeDisabled();
  await page.getByLabel("Type it again").fill(PASSWORD);
  await page.getByRole("button", { name: "Create the admin account" }).click();
  await expect(page.getByText(/Hello, Grace/)).toBeVisible();
});

test("an invite link lets the person choose a password and sign in, once", async ({ page }) => {
  await mockApi(page);
  await page.goto("/set-password/?token=good-token-1234567890");
  await expect(page.getByRole("heading", { name: "Welcome to Athena" })).toBeVisible();
  await expect(page.getByText("pat@agency.example")).toBeVisible();
  await expectAccessible(page);
  await expectNoSidewaysScroll(page);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Type it again").fill(PASSWORD);
  await page.getByRole("button", { name: "Save and sign in" }).click();
  await expect(page.getByText(/Hello, Pat/)).toBeVisible();
});

test("a used or expired link says what to do", async ({ page }) => {
  await mockApi(page);
  await page.goto("/set-password/?token=old-token-1234567890");
  await expect(page.getByRole("alert").filter({ hasText: "expired or was already used" })).toBeVisible();
  await expect(page.getByRole("link", { name: "sign in" })).toHaveAttribute("href", "/sign-in/");
  await expectAccessible(page);
});

test("while the server is updating, a calm message shows and the page recovers by itself", async ({ page }) => {
  let up = false;
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!up) return route.fulfill({ status: 503, contentType: "text/html", body: "<p>no_healthy_upstream</p>" });
    if (path === "/api/health") return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"ok","database":"ok"}' });
    if (path === "/api/auth/me") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ME) });
    return route.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"not mocked"}' });
  });
  await page.goto("/");
  await expect(page.getByText("Athena is updating.")).toBeVisible();
  await expect(page.getByText(/reconnects by itself/)).toBeVisible();
  await expectAccessible(page);
  up = true;
  await expect(page.getByText(/Hello, Ada/)).toBeVisible({ timeout: 15_000 });
});
