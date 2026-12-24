"use client";

/**
 * Which provenance view this browser asks for (ADR-0033): "staff" hides models, renderers and raw
 * prompts; "advanced" shows them. The server decides what each role may see; this only narrows or
 * asks within that. Kept per viewer in localStorage, so it can be missing: then the role's default.
 */
const KEY = "athena.view";

export type ViewMode = "staff" | "advanced";

export function readViewMode(): ViewMode | null {
  try {
    const v = window.localStorage.getItem(KEY);
    return v === "staff" || v === "advanced" ? v : null;
  } catch {
    return null;
  }
}

export function writeViewMode(v: ViewMode) {
  try {
    window.localStorage.setItem(KEY, v);
  } catch {
    // private mode or blocked storage: the role's default applies
  }
}

/** fetch that adds the X-Athena-View header when this viewer chose a view. */
export const viewFetch: typeof fetch = (input, init) => {
  const mode = typeof window === "undefined" ? null : readViewMode();
  if (!mode) return fetch(input, init);
  if (input instanceof Request) {
    const req = new Request(input, init);
    req.headers.set("X-Athena-View", mode);
    return fetch(req);
  }
  const headers = new Headers(init?.headers);
  headers.set("X-Athena-View", mode);
  return fetch(input, { ...init, headers });
};
