---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0016, ADR-0017, ADR-0018, ADR-0023, ADR-0026, ADR-0028, ADR-0029, ADR-0034, ADR-0036, ADR-0044]
---

# ADR-0043: Scheduling and publishing — ScheduledPost built now, publishers phased from export files to the Meta Graph API

> **Implementation:** ⛔ Blocked: schedule, manual export, scheduler CSV, and Meta Graph "Publish now" and "Schedule" for pictures, sent at their time by the worker (waits on Meta app review); video and reels through Graph: Instagram Reels and video stories, and Facebook video, behind the same Publish and Schedule buttons, with ratio and length checked first (Meta's limits are in `config/publishers/meta_graph.yaml`, to confirm against Meta's pages before the first pilot post). Metricool's file carries a video post's link in its media column, and Buffer's file leaves video posts out (its bulk upload has no video column) and lists them in a note beside it; neither import has been confirmed against the tool's own help. Hootsuite's file (one per network) carries text and times only and leaves stories out, with a note beside it listing the pictures and videos to add by hand. Waits on the owner and Meta: Meta app review and a live account, to confirm Meta's video limits and switch on Facebook video placements (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

> **Vendor note (checked 2026-11-07).** Meta Business Suite has no CSV bulk upload; it schedules one post at a time. `scheduler_csv` therefore writes files for Buffer (one per network) and Metricool, with their formats in `services/core/config/publishers/scheduler_csv.yaml`, and Meta stays covered by the per-post folders and, later, `meta_graph`. The decision is unchanged. Hootsuite was added on 2026-12-26 from its help page "Bulk schedule your posts".

## Context and problem statement

ADR-0018 left channel publishing to Phase 6 and ADR-0036 reserved a `ScheduledPost` artifact. Until then staff download a ZIP and a CSV and schedule every post by hand in Meta Business Suite or a scheduler, which undoes much of the time an always-on month saves (ADR-0029). The agency also needs one view of what is due to go out, per client and across clients. How does a Gate 2 approval become a scheduled, published post, and how early?

## Decision drivers

- The last mile is where the agency spends its hours; it should be inside Athena.
- Nothing is published without a person pressing Publish or Schedule (ADR-0034's rule for anything leaving the agency).
- Client channel credentials are high-value secrets (ADR-0028's rules).
- Platform APIs and scheduler import formats change; adapters must be swappable (ADR-0017).
- Publishing results feed the later performance loop (ADR-0026).

## Considered options

1. **Build `ScheduledPost` now and phase the publishers**: `manual_export` first, `scheduler_csv` imports next, direct `meta_graph` publishing in Phase 4.
2. **Direct platform publishing only**, built in Phase 6 as planned.
3. **Deep integration with one third-party scheduler** (for example Buffer, Later, Metricool) as the only publisher.

## Decision outcome

**Chosen option 1**, because the artifact and the schedule view deliver value immediately with files, and direct publishing arrives once the agency has run months through the tool.

### ScheduledPost

- `ScheduledPost { workspace_id, campaign_id, slot_id, channel, account_ref, locale, asset_set_id, post_copy_id, scheduled_at, state, publisher, external_ref, result }`. States: `planned` (slot exists, content not ready) → `ready` (Gate 2 approved, PostCopy pinned) → `scheduled` (handed to a publisher with a time) → `published | failed | cancelled`. Transitions are orchestrator events (ADR-0002); the artifact is versioned like all others.
- The ContentCalendar (ADR-0029) fills its slots with ScheduledPosts as Gate 2 approves them. A change to the asset or caption after scheduling creates a new version and, if already handed to a publisher, marks the post `needs_republish` for a person to confirm.

### Publisher interface (ADR-0017)

`Publisher` with `validate(post)`, `schedule(post, at)`, `publish_now(post)`, `cancel(post)`, `status(post)`. Adapters:

| Adapter | Phase | What it does |
|---|---|---|
| `manual_export` | 3 | per-post ZIP (assets in all ratios, caption per locale, alt text), plus CSV and ICS for the month (ADR-0029). State moves to `scheduled` when a person marks it "scheduled elsewhere", and to `published` on a manual tick or a pasted post URL |
| `scheduler_csv` | 3b | import files in the formats of Meta Business Suite bulk upload and common schedulers (Buffer, Later, Metricool), one file per client per month; same manual state updates |
| `meta_graph` | 4 | publish or schedule to a client's **Facebook Page** and **Instagram professional account** through the Graph API with a Page access token the agency connects per client workspace; supports single image, carousel, reel (video) and story where the API allows; polls container status; stores the published post id |
| later (`linkedin`, `tiktok`, `google_business`) | new ADR each | |

- Connections per client workspace: the agency connects the client's Page or account (or the client does through a signed link) with the minimum publishing scopes. Tokens are stored under ADR-0028's rules (envelope encryption, never logged, never in LLM context), shown with status, expiry and a Reconnect action; expiring tokens raise a task in the operations console (ADR-0044).
- **A person always presses Publish or Schedule.** Bulk scheduling of a month is one confirmation listing every post, time and account. Auto mode (ADR-0034) may pre-fill times, never publish.
- `external_ref` is written to `asset_external_ref` (ADR-0026) so performance ingestion can join later.

### Schedule view

- Per client and across clients: a calendar of ScheduledPosts by state, a "publishing today" list, failures with retry, and token health. Part of the operations console (ADR-0044).

### Consequences

- Good, because the month's output is visible and actionable in one place from Phase 3, and direct publishing follows without a model change.
- Good, because publishing is hard-gated by a person, which matches ADR-0034.
- Bad, because `meta_graph` means an app review with Meta for the publishing permissions, a token-refresh regime, and API changes to track; the adapter boundary limits the blast radius.
- Bad, because manual state updates in the file-based adapters depend on staff discipline; the console nags for posts past their time without a state change.
- Neutral, stories and reels have format rules per platform that `validate(post)` must encode and keep current.

### Confirmation

- Tests: no `publish_now` or `schedule` call without a confirmation record naming the user; a post whose asset or caption changed after scheduling is `needs_republish`, never silently updated.
- Integration tests with recorded Graph API responses: container creation, status polling, failures, token expiry (ADR-0025).
- Metric: share of posts published through Athena vs marked manually; time from Gate 2 approval to scheduled.

## Pros and cons of the options

### Phased publishers on one artifact (chosen)

- Good, because value now, direct publishing later, one model throughout.
- Bad, because three adapters over time.

### Direct publishing only in Phase 6

- Good, because no interim work.
- Bad, because months of hand scheduling, and no schedule view meanwhile.

### One third-party scheduler

- Good, because the scheduler handles every platform's quirks.
- Bad, because a per-seat subscription per client, another processor of client content, and the agency's workflow bound to that vendor's roadmap.

## Challenges to the brief

The brief placed publishing "later". This ADR brings the schedule view and file-based publishing into Phase 3 and direct Meta publishing into Phase 4, because the agency's time saving depends on the last mile.

## Revisit triggers

- Meta app review rejected or publishing scopes withdrawn: promote `scheduler_csv` and evaluate a scheduler partnership.
- Clients on LinkedIn or TikTok exceed 30 % of slots: write the adapter ADR.
- Performance ingestion starts (ADR-0026): extend the Graph connection with read scopes.

## More information

- Vendor facts (checked 2026-11-07 via secondary sources, verify before building): the Meta Graph API publishes to Instagram professional accounts through media containers (image, carousel, reels, stories) and to Facebook Pages through Page photo and video endpoints, with scheduled publishing on Pages and content publishing permissions subject to app review. Scheduler bulk-import CSV formats vary by vendor and version.
