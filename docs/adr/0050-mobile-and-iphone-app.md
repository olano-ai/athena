---
status: Proposed
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0016, ADR-0018, ADR-0032, ADR-0037, ADR-0043, ADR-0044, ADR-0045, ADR-0049]
---

# ADR-0050: Mobile — responsive web and an installable web app now, a native iPhone app with Expo later, sharing the API client, hooks and tokens

> **Implementation:** ⏸ Postponed by the owner (2026-11-08): the responsive web app is used for now (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The product owner wants Athena to work on phones as well as in the browser, possibly as an iPhone app later. Staff will triage gates, check what is publishing today and upload client photos away from a desk; clients already open review links on their phones. The architecture is API-first (ADR-0018), the web app is React with shadcn/ui (ADR-0049), sessions are server-side (ADR-0045), and notifications are email only (ADR-0016). How do we support phones now, and what path leads to an iPhone app without rework?

## Decision drivers

- Phone use is narrow: decide, check, upload, chat. Heavy editing stays on desktop.
- Little extra work now; no rewrite later.
- Reuse types, validation and data access across web and native (ADR-0049).
- Notifications are what make a phone app worth having.
- Athena is internal (ADR-0032): staff install it, clients never need to.

## Considered options

1. **Responsive web and an installable web app now; a native Expo (React Native) app later**, sharing `packages/api-client`, `packages/schemas-ts` and `packages/tokens`.
2. **Wrap the web app with Capacitor** and ship it to the App Store.
3. **One universal codebase**: Expo with react-native-web for both web and iOS.
4. **A native Swift app** later.

## Decision outcome

**Proposed option 1**, because phones get value in Phase 3 for almost no extra work, and the native app later reuses everything below the screens.

### Phone scope

| On the phone | Desktop only |
|---|---|
| Gate triage: approve, reject, comment, swipe through cards | Operations console editing and bulk actions |
| Client review link (mobile first, ADR-0049) | Layout kit editor (ADR-0040) |
| Today's publishing list and Publish or Schedule confirmations (ADR-0043) | Strategy, calendar and concept editing |
| Notifications: gate waiting, month ready, publishing today, budget alerts | Budget editing (phones view budgets only) |
| Assistant panel (ADR-0035) | Settings and connections |
| Camera-roll and camera uploads to the media library, with the rights attestation (ADR-0037) | |

### Stage 1, Phase 3: responsive web and an installable web app

- The phone screens above work at iPhone width (ADR-0049).
- Web app manifest, icons and a service worker, so staff add Athena to the home screen.
- **Web push** to the installed web app for the four notification types. On iPhone this needs iOS 16.4 or later, works only after the app is added to the home screen, and asks permission after a tap. Email stays as the fallback.

### Stage 2, when phone use justifies it: a native iPhone app

- `apps/mobile`: **Expo** with Expo Router. Components from **React Native Reusables**, the shadcn/ui-style kit for React Native on NativeWind, styled from `packages/tokens` so web and app look alike.
- Shares `packages/api-client` (generated client, Zod schemas, TanStack Query hooks) with the web app. Screens are written again for touch; data access and types are not.
- Native push through Apple's service via Expo notifications; camera and photo library uploads; the session token kept in the iOS Keychain.
- **Distribution** for staff through Apple's **Custom Apps** route with the agency's own Apple Developer Program account, never a personal Apple ID, and TestFlight for pilots. No public App Store listing while Athena is internal.
- Trigger to start stage 2: more than 30 % of gate decisions made on phones for two months, or staff asking for it.

### Sign-in on the native app (would amend ADR-0045)

- The API gains a native sign-in endpoint. The app runs Google sign-in with PKCE and sends the Google ID token. The API verifies it against the allow-list and issues an opaque token in the same session table, with the same roles. Web keeps Auth.js and cookies.
- The native app ships only after named accounts replace the shared development account (ADR-0045).

### Rules that apply from now, even before stage 2

- All data access goes through `packages/api-client` (ADR-0049); no logic sits in Next.js.
- The API accepts a bearer session token as well as the cookie, so native clients need no new auth model.
- Notification triggers are API events (ADR-0018 run events), so web push and native push send the same messages.
- The API serves phone-sized image renditions (thumbnail and preview) with signed URLs, so boards load quickly over mobile data.

### Consequences

- Good, because phones are useful from Phase 3, and clients' review links work well on their phones.
- Good, because a native app later reuses the API, types, validation, data hooks and design tokens.
- Bad, because the phone screens are eventually built twice: once in React for the web, once in React Native.
- Bad, because web push on iPhone needs the home-screen install, which some staff will skip.
- Bad, because the native app adds an Apple Developer account, a build pipeline and Apple review for every release.
- Neutral, nothing in stage 1 is wasted if stage 2 never happens.

### Confirmation

- Playwright phone-viewport suites for every screen in the phone column (ADR-0049).
- Installability check for the web app manifest and service worker in CI.
- API tests: bearer-token sessions have the same permissions as cookie sessions.
- Metric: share of gate decisions and uploads made from phones, by device class, shown in the operations console.

## Pros and cons of the options

### Responsive web now, Expo later (proposed)

- Good, because cheapest now, with a clean native path.
- Bad, because two sets of screens eventually.

### Capacitor wrapper

- Good, because one codebase in the App Store quickly.
- Bad, because a web app in a native shell feels like one, and desktop-dense screens make poor phone screens.

### Universal Expo with react-native-web

- Good, because one set of screens for web and iPhone.
- Bad, because the dense desktop review board and console fit React Native for Web poorly, and shadcn/ui would be given up on the web.

### Native Swift

- Good, because the best iPhone experience.
- Bad, because no code sharing with the TypeScript stack, and a second language for a small team.

## Challenges to the brief

The brief describes a web app only. This ADR adds a phone path because the owner asked for one.

## Revisit triggers

- The stage 2 trigger above.
- react-native-web becomes good enough for dense desktop screens: reconsider the universal option.
- Apple changes how web push works for home-screen web apps.

## More information

- Facts checked 2026-11-07 via secondary sources; verify before building:
  - React Native Reusables is the community port of shadcn/ui for React Native, built on NativeWind with Radix-style primitives; a few components were still missing at that date.
  - Web push on iPhone needs iOS 16.4 or later, a home-screen install, a manifest, and a user gesture before the permission prompt.
  - For internal staff apps, Apple recommends Custom Apps through Apple Business Manager, recently reported as renamed Apple Business, with TestFlight for pilots.
