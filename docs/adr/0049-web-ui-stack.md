---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0004, ADR-0016, ADR-0018, ADR-0025, ADR-0033, ADR-0035, ADR-0040, ADR-0044, ADR-0045, ADR-0050]
---

# ADR-0049: Web UI stack — Next.js and React with shadcn/ui, TanStack Query and Table, a shared API client package, responsive by default

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended (visual direction, 2026-11-07).** The owner chose a dark-only interface with a lime accent, large rounded tiles, pill controls and costs shown on the primary button, described in [`design/README.md`](../../design/README.md). No light theme is planned. Athena's interface tokens stay separate from client brand tokens.

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** The web app is a static export with no Next.js server: no server components, route handlers or server rendering. The client link renders in the browser. Auth.js is not used.

## Context and problem statement

ADR-0018 chose a Next.js web app as a thin client of the core API, styled with Tailwind and "a component library such as shadcn/ui". That left the component kit, data fetching, tables, calendar, drag and drop, forms, tests and responsive behaviour undecided. On 2026-11-07 the product owner compared this plan with Vue 3, Vuetify and Pinia and chose **React with shadcn/ui**. The owner also wants an iPhone app later (ADR-0050), so the web app must not trap data access or domain logic where a native app cannot reuse it. Which libraries make up the web UI, and which rules keep it reusable?

## Decision drivers

- A modern look the agency owns and can restyle, not a vendor theme.
- Dense, keyboard-friendly screens: review boards, side-by-side comparison, cross-client tables and calendars (ADR-0016, ADR-0044).
- Accessibility by default; client reviewers see some screens.
- Types end to end from the Pydantic models (ADR-0004).
- Reuse of types, API client and data hooks by a future native app.
- A small team that will lean on AI coding tools, which are most reliable on mainstream React.

## Considered options

1. **React, Next.js and shadcn/ui** with TanStack Query and Table, a calendar library, dnd-kit, react-hook-form with the generated Zod schemas, Playwright.
2. **Vue 3, Nuxt, Vuetify and Pinia.**
3. **Vue 3, Nuxt, Nuxt UI or shadcn-vue, and Pinia.**
4. **React with MUI or Ant Design.**

## Decision outcome

**Chosen option 1**, the owner's choice, because it gives an ownable modern look on accessible primitives, the largest ecosystem, and a data layer a React Native app can share.

### Libraries

| Concern | Choice | Notes |
|---|---|---|
| Framework | Next.js App Router, React, TypeScript, pnpm | Thin client (ADR-0018) |
| Components | **shadcn/ui** on Radix, Tailwind | Copied into `apps/web/components/ui` and owned by us |
| Supporting UI | Lucide icons, sonner toasts, cmdk command palette, next-themes, shadcn charts on Recharts | Light and dark themes |
| Server data | **TanStack Query** over the generated API client | Hooks live in `packages/api-client` |
| Local UI state | React state and context | No global store unless a screen proves it needs one |
| Tables | **TanStack Table** in the shadcn data-table pattern | Server-side paging, sorting, filters |
| Calendar | **FullCalendar or Schedule-X**, chosen in the Phase 3 spike | Both have React adapters; check the licence of any premium view |
| Drag and drop | **dnd-kit** | Carousel frame order, calendar slots, triage lanes |
| Forms | **react-hook-form** with the generated **Zod** schemas | API validation errors mapped back to fields |
| Code editing | CodeMirror | Layout kit editor only (ADR-0040) |
| Tests | **Vitest** and Testing Library for components; **Playwright** end to end, with axe accessibility checks | ADR-0025 |

### Rules that keep the UI reusable and thin

- **One way to reach the API.** `packages/api-client` holds the generated OpenAPI client, the generated Zod schemas (ADR-0004) and TanStack Query hooks per resource. The web app calls the API only through it; a future native app uses the same package.
- **No domain logic in Next.js.** Route handlers and server components hold no business rules (ADR-0018). Server components are limited to the layout shell, the sign-in check and the first paint of the public client review link. App screens fetch on the client through the shared hooks.
- **Live updates** arrive by server-sent events (ADR-0018) and invalidate Query caches; nothing polls in a loop.
- **Two kinds of design tokens, never mixed.** Athena's own UI tokens (colours, radius, spacing, type scale) live in `packages/tokens` and feed Tailwind; the client's brand tokens live only in layout kits and the compositor (ADR-0040).
- **Role views are server-side.** Hidden fields are absent from API responses (ADR-0033); the UI never hides them only by CSS.

### Devices, language and accessibility

- **Desktop first** for the operations console, layout kit editor, strategy and calendar planning.
- **Works at iPhone width** for gate triage, the client review link, today's publishing list, notifications, the assistant panel and photo uploads to the media library. The **client review link is mobile first**, because clients open links on their phones.
- A web app manifest and icons ship in Phase 3, so staff can add Athena to the iPhone home screen. Notifications and the native app are ADR-0050.
- **English UI.** Content in other locales is previewed with script-capable fonts (ADR-0041); the interface itself is not translated.
- **WCAG 2.2 AA**: contrast, focus order, keyboard paths for every board action, visible focus.

### Consequences

- Good, because shadcn/ui gives an accessible, modern base the agency can restyle freely.
- Good, because the shared client package means a native app reuses types, validation and data hooks.
- Good, because the libraries are mainstream, which suits AI-assisted development and hiring.
- Bad, because shadcn/ui components are copied code we maintain, and upgrades are manual.
- Bad, because Next.js App Router conventions change often; limiting server components contains the churn.
- Neutral, a single-page app would have been simpler for a login-only tool; Next.js is kept for Auth.js (ADR-0045) and the public client link.

### Confirmation

- CI: `tsc --noEmit`, eslint, Vitest; generated client and Zod schemas not stale (ADR-0004).
- Lint: `apps/web` imports no database driver (ADR-0018) and makes no direct HTTP call to the API outside `packages/api-client`.
- Playwright runs the listed phone screens at an iPhone viewport as well as desktop; axe reports no serious or critical violations.

## Pros and cons of the options

### React, Next.js and shadcn/ui (chosen)

- Good, because ownable look, accessible primitives, biggest ecosystem, reusable data layer.
- Bad, because more assembly than an all-in-one kit.

### Vue 3, Vuetify and Pinia

- Good, because Vuetify is complete: server-side tables, date pickers and forms ready to use.
- Bad, because the Material look reads as a generic admin screen and is hard to restyle; Pinia does not replace a server-data layer; the native-app path is weaker.

### Vue 3 with Nuxt UI or shadcn-vue

- Good, because the same modern look on Reka UI, with Vue's gentler syntax.
- Bad, because a smaller ecosystem and less code sharing with a React Native app.

### React with MUI or Ant Design

- Good, because complete kits.
- Bad, because heavy, with a recognisable look that is hard to bend.

## Challenges to the brief

None. This completes ADR-0018's web choices.

## Revisit triggers

- Next.js changes force repeated rework of the shell or auth: consider a Vite single-page app with the same components.
- The native app (ADR-0050) needs most web screens: consider a universal codebase with react-native-web.
- Copied shadcn components drift so far from upstream that upgrades become costly.

## More information

- Library versions are pinned in the package manifest at Phase 0, at the current stable releases on that date. Facts about the libraries' capabilities were checked on 2026-11-07.
