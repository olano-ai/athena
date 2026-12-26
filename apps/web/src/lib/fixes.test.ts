import { describe, expect, it } from "vitest";

import { fixFor } from "./fixes";

const GENERIC = fixFor("Something nobody has written a fix for.");

describe("a client website Athena cannot read", () => {
  // The messages services/core sends: steps/brand_library.py and api/routes_brand.py.
  it.each([
    "This client has no website address. Add it on the client page.",
    "Add the client's website on the client page first.",
    "The website could not be fetched: the site did not answer (timed out)",
    "The website answered 404.",
    "The website answered 503.",
    "Firecrawl could not read any page of the site. https://example.com/: Firecrawl refused the request",
  ])("says how to correct the address: %s", (message) => {
    const fix = fixFor(message, { clientId: "c1" });
    expect(fix).not.toEqual(GENERIC);
    expect(fix.steps[0]).toContain("Website field");
    expect(fix.action).toEqual({ label: "Check the website address", href: "/clients/view/?id=c1#p-web" });
  });

  it("goes to the client list when no client is open", () => {
    expect(fixFor("The website answered 404.").action?.href).toBe("/clients/");
  });

  it("leaves the messages around it to their own fixes", () => {
    expect(fixFor("Firecrawl rejected the key.").action?.label).toBe("Open Providers and keys");
    expect(fixFor("The provider timed out.").steps[0]).toContain("Wait a minute");
    expect(fixFor("Build the brand library first.").action?.label).toBe("Open the brand library");
  });
});
