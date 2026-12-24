---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0008, ADR-0012, ADR-0013, ADR-0020, ADR-0028, ADR-0044, ADR-0047, ADR-0056]
---

# ADR-0058: Spend is attributed to the agency, a client or a campaign; the agency's own cap is optional; pictures and videos can be made outside a post

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0064](0064-video-prices-from-higgsfield.md) (2026-11-08).** Video prices are no longer placeholders in config: Higgsfield's estimate endpoint prices each exact request before it is sent, the budget checks use that price, and it is the cost recorded when the clip completes. `get_generation` lists video lengths; the assistant's `price_video` asks Higgsfield.

## Context and problem statement

ADR-0044 built spend tracking around clients: every spend-heavy step passes the client-month and campaign budget checks, and the Spend page lists clients only. Spend with no client (the assistant off a client page, research for the agency) was metered but not shown. The owner's model is different. The agency (the owner and the content planner) pays for everything with its own keys, so budgets are optional; what matters is knowing what was spent for the agency itself, for a client, and for a client's campaign, with an optional cap the agency sets on itself. The owner also asked for image and video generation from the chat, without having to tie it to a client's post. How is spend attributed and limited, and where do free-standing pictures and videos fit?

## Decision drivers

- One person's own money: track everything, block nothing unless a limit was chosen.
- Attribution must be explicit and default to the agency, never guessed.
- Posts stay brand-safe: client deliverables still go through PromptSpec and compositing (ADR-0012, ADR-0013).
- Every call is metered (ADR-0020); nothing changes funding silently (ADR-0028).

## Considered options

1. **Attribution on every usage row (no client = the agency; a client; a client and campaign), an optional agency monthly cap stored in Settings over all spend, and a studio for pictures and videos outside a post, attributed the same way.**
2. Keep client-only tracking and require a client for any generation.
3. Make budgets mandatory for every client and the agency.

## Decision outcome

**Chosen option 1.**

- **Attribution.**
  - `usage_event.workspace_id` (none = the agency's own) and a new `campaign_id` record whom each call was for.
  - Studio work defaults to the agency. Staff, or the assistant when the user says so, can attribute it to a client or one of that client's campaigns. A campaign from another client is refused.
  - Campaign totals count the campaign's run plus spend attributed to the campaign outside it.
- **Limits are optional.**
  - Client-month and campaign budgets work as before (ADR-0044), only where set.
  - The **agency cap** is a monthly limit on everything spent on the agency's keys (clients and agency together). It is optional and set or removed by admins on the Spend page (`app_setting`, audited).
  - Every existing budget check also checks the cap, and a refusal names the limit that was hit (client, campaign or agency cap). Nothing is spent on a refusal.
- **Studio (`/api/studio`).**
  - Pictures: a staff prompt, rendered by a pure `render_studio` for the image route's models (Settings, Models), in order, with up to 5 reference pictures (attachments, generated pictures or a client's image files). No brand injection and no template: studio pictures are drafts, mood boards and reference material, not client deliverables. If the prompt does not ask for words, the model is told to leave text and logos out.
  - Videos: image-to-video on Higgsfield from one of the user's pictures. The server submits; the panel checks the job, and each check asks Higgsfield once. The clip is stored and metered when it is ready.
  - Results are kept as the user's assistant attachments and shown in the chat. Each job is a `studio_job` row, and every call is metered with its attribution.
- **Assistant.**
  - `generate_image` and `generate_video` proposals; `make_posts` takes the client's product photos as `reference_file_ids`, so generated post pictures copy the real product.
  - `get_generation` gives studio prices, video prices per second and the agency cap.
  - In Auto mode (ADR-0056) these apply without a click, so the cap, if set, is the brake.

### Consequences

- Good, because the owner sees every dollar by agency, client and campaign, and nothing stops unless a limit was chosen.
- Good, because quick pictures and clips no longer need a fake client or post.
- Bad, because studio pictures are not brand-checked or composited. They must not be published as client posts without going through a post.
- Bad, because Higgsfield's per-second prices in `config/video_generation.yaml` are still placeholders (not yet checked against the console), so video estimates and recorded costs are approximate until someone checks them.
- Bad, because a picture request waits for the image model (10 to 60 seconds) inside the request.

### Confirmation

- Tests:
  - agency, client and campaign attribution on usage rows;
  - the Spend view with agency and campaign totals;
  - the cap refusing studio and client work with its own message, and removing it;
  - a picture with a reference reaching the model;
  - a video submitted, checked and collected with its cost;
  - the new assistant actions and reference photos.
- E2E:
  - the agency card and cap on the Spend page;
  - a picture and a video made from the chat showing in the card.

## Pros and cons of the options

### Option 2: client-only

- Good, because nothing changes.
- Bad, because the agency's own work is invisible, and every quick test needs a client.

### Option 3: mandatory budgets

- Good, because spend can never run away.
- Bad, because it adds work and stops work the owner wants to keep, for money that is the owner's own.

## Challenges to the brief

This amends ADR-0044 and CLAUDE.md rule 8: budget checks still run before spend-heavy work, but client and campaign budgets are optional, the agency's own cap is added, and work with no client is tracked as the agency's. Posts remain the only route to client deliverables (ADR-0012, ADR-0013).

## Revisit triggers

- Named accounts arrive (ADR-0045): attribute spend to the person too.
- A client pays for generation through a client-connected account (ADR-0028): show that spend apart from the agency's.
- Higgsfield prices are checked: update the config and note the date.
