---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0005, ADR-0013, ADR-0016, ADR-0023, ADR-0029, ADR-0031, ADR-0032, ADR-0035, ADR-0037, ADR-0042, ADR-0043, ADR-0045, ADR-0047]
---

# ADR-0054: Brief-first workflow, client feedback from any channel, flexible revision rounds, and two ways of working

> **Implementation:** ✅ Completed: brief intake with PDF, PowerPoint, Word and email attachments (five golden-set brief cases pass), client feedback from any channel with the client's own files kept on the decisions and the round, revision rounds per post or set with split and outcomes beyond the allowance, rounds counted on the Spend page, re-planning after approval as per-post Reopen at Gate 2 (no run-level plan_changed state: the rest of the campaign keeps moving), every action also an assistant tool, and Edit with AI with side-by-side compare (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The content planner described how the agency works today: a **campaign brief comes in from the client**, the team **plans the post content with AI**, the **client approves** it, the team **creates the assets**, there are **around two rounds of revisions**, then the assets are **published**. Briefs arrive as text, often with attachments (PDF, PowerPoint, Word, a forwarded email). Clients answer by email, in a PDF or PowerPoint, sometimes in a presentation; the share link for client review (ADR-0032) is welcome. Revisions may be per post or per set of posts, and plans can change after approval. The owner adds that everything a screen does should also be possible by **chatting with the AI assistant**, with files attached. The content planner also asked to **upload images and describe a change to an asset, as in a conversation with ChatGPT**.

Athena's design started a campaign from the client's website and goals, assumed client decisions arrive through review links, let "request changes" loop without counting, and treated an approved plan as settled. What should change?

## Decision drivers

- Match how the agency already works, so Athena removes steps instead of adding them.
- Accept client input in whatever form it arrives, without retyping.
- Make revision effort visible, because extra rounds cost the agency time and spend.
- Plans change; changes must not silently throw away paid work (ADR-0031).
- One source of truth: a screen and the assistant must produce the same artifacts.
- Client documents are untrusted input (ADR-0023).

## Considered options

1. **Brief-first campaigns with attachments; client feedback recorded from any channel; revision rounds as first-class, flexible records; re-planning after approval; every workflow action available both as a screen and as an assistant tool; a per-asset "Edit with AI" conversation.**
2. Keep the website-first flow and treat briefs, feedback and revisions as free-text comments.
3. Make the assistant the only interface for these new actions.

## Decision outcome

**Chosen option 1.**

### 1. A campaign starts from the client's brief

- **New campaign → From a client brief.** Staff paste the brief text and may attach files: PDF, PowerPoint (PPTX), Word (DOCX), a forwarded email (EML or pasted), images and video. Files go to the private media store (ADR-0051); text is extracted in the sandboxed worker (ADR-0023), with slide and page numbers kept.
- `brief.extract` (T2) turns the text into a **`BriefDraft`**: objective, audience, offer, key messages, mandatory items, dates, channels and formats, budget hints, and a list of **open questions**. Every field quotes where it came from (file, page or slide), like other extractions (ADR-0009). Staff review and confirm it as the `Brief` artifact; the brand library supplies brand rules (ADR-0030).
- Attachments are untrusted: they enter prompts as quoted data only, never instructions (ADR-0023), and images or videos in them can be added to the client's media library with the usual rights attestation (ADR-0037).
- **The brand library still comes first, once per client** (ADR-0030): when a client is added, Athena builds the BrandKit, CompanyProfile, product and service OfferingKits, audiences, competitors, claims and media library from the website, uploads and social handles, and staff confirm it. A campaign brief then points at library items. A brief for a client with no library yet starts that onboarding first. Research stays an optional input.

### 2. Client decisions are recorded from any channel

- **Share link** (ADR-0032) is the preferred channel: the client approves or comments per item. It needs named staff accounts first (ADR-0045), so **Google sign-in for staff moves forward** in the roadmap.
- **Record client feedback** covers everything else: staff paste the client's email or attach their marked-up PDF or PowerPoint, or note what was said in a presentation. `feedback.extract` (T2) proposes, per item, a decision (approve, request changes, reject) with the client's words quoted; staff confirm, edit or discard each one. Confirmed decisions become `GateDecision`s with `actor = client`, the `channel` (link, email, document, meeting) and the source file attached (ADR-0016, ADR-0042).

### 3. Revision rounds are counted, scoped and flexible

- A **`RevisionRound`** record groups the client's change requests: its **scope** is one post or a set of posts (chosen when the round opens; a set can be split later), with a number, the feedback items, the resulting asset versions, and opened and closed dates.
- Each campaign has a **round allowance**, by default **2**, set per client in its workspace settings and adjustable per campaign.
- When a request would open a round beyond the allowance, Athena **asks, it does not block**: staff choose an outcome that is recorded on the round: *include it* (goodwill), *note it as billable* (with the extra spend shown), *needs admin approval*, or *decline and reply*. The default outcome per client is a workspace setting. The operations console shows rounds used per campaign and per client (ADR-0044).
- Rounds count **client** revisions. Internal fixes (the QA loop, ADR-0014) and internal-stage edits (ADR-0042) do not use the allowance.

### 4. Plans can change after approval

- An approved plan can be **reopened**: staff edit the calendar, concepts or captions, or the client's feedback asks for it. Each change is a new version (ADR-0005).
- Change propagation (ADR-0031) marks the posts and assets built on the old version **out of date**; nothing paid is regenerated until a person chooses "Regenerate selected" with the cost shown. Approved, unaffected posts stay approved.
- The run state machine gains `plan_changed` transitions from `producing` and `awaiting_gate_2` back to `planning`, scoped to the affected items, so the rest of the campaign keeps moving.

### 5. Two ways of working, one set of actions

- **Every workflow action exists both as a screen and as an assistant tool**, calling the same internal API (ADR-0035): create a campaign from a brief, attach files, record client feedback, open or close a revision round, reopen the plan, request an asset edit, approve, schedule.
- The assistant gains **attachments** in chat (the same file types as briefs, plus reference images and videos), read tools for clients, campaigns, statuses, rounds, spend and schedules, and the write tools above. ADR-0035's rules still hold: at most 8 tool calls per message, every write shown as a proposal card the user confirms, costs on the card, attachments as quoted data.
- A rule for later work: a new workflow action is not done until it has both its screen and its assistant tool, with one shared test of the API call underneath.

### 6. "Edit with AI" on an asset

- Each asset has an **Edit with AI** conversation: the user writes what to change and may attach images (a product shot, a reference style, a replacement photo).
- Athena turns each request into one of three typed changes and shows it as a proposal with its cost:
  1. **Text and layout** (headline, caption, logo position, colours from the brand kit): re-composited, no generation spend (ADR-0013, ADR-0040).
  2. **Replace the photo** with an uploaded image: the image becomes a supplied plate (ADR-0037), cropped and composited.
  3. **Edit the image**: an edit call on a generation provider with the uploaded references (ADR-0047), metered and budget-checked (ADR-0020, ADR-0044).
- Every result is a new asset version shown side by side with the previous one; the user keeps or discards it. An edit made in answer to client feedback is linked to the open revision round.

### Consequences

- Good, because the workflow mirrors how the agency already works: brief, plan, approval, assets, rounds, publish.
- Good, because client input in any format is captured once, with its source, instead of retyped.
- Good, because revision effort becomes visible per client, which supports pricing and conversations with clients.
- Good, because screens and the assistant stay consistent: one API, one set of artifacts.
- Bad, because document parsing (PDF, PPTX, DOCX, EML) adds a sandboxed parsing step and more untrusted input to defend.
- Bad, because every action needs two front ends (screen and assistant tool), which raises the cost of each feature.
- Bad, because client links now depend on moving named Google sign-in earlier.
- Neutral, because the website-first start remains for new clients without a brief.

### Confirmation

- Golden set gains brief cases: briefs with PDF, PPTX, DOCX and forwarded-email attachments, with labelled expected fields; `brief.extract` must quote a source for every filled field and list open questions instead of inventing answers.
- `feedback.extract` evals: client emails and marked-up documents mapped to per-item decisions; no decision is stored without staff confirmation.
- Tests: rounds beyond the allowance always ask for an outcome; internal fixes never use the allowance; a reopened plan marks exactly the dependent items out of date and starts no paid work.
- Assistant parity check: each workflow API action listed in a registry has a screen and an assistant tool; CI fails if one is missing.
- Prompt-injection cases in attachments (brief and feedback documents) are part of the assistant and extraction evals (ADR-0035).

## Pros and cons of the options

### Option 1 (chosen)

- Good, because it covers the real workflow end to end, with any input channel.
- Bad, because it is the most work: parsing, two front ends, round policies.

### Option 2: free-text comments

- Good, because it is quick to build.
- Bad, because client decisions, rounds and plan changes would be invisible to the console and impossible to count or price.

### Option 3: assistant only

- Good, because one interface is less to build.
- Bad, because many reviews are faster on a board than in a chat, and staff need to see the state of a campaign at a glance.

## Challenges to the brief

The original direction started every campaign from the client's website and research. This ADR makes the client's brief the usual starting point of a *campaign* (the brand library is still built first, once per client), keeps research as an input rather than the first step, and brings client links forward, which requires named Google sign-in earlier than ADR-0045 planned.

## Revisit triggers

- Most briefs arrive in a form the extraction handles poorly (for example, scanned PDFs or decks of images): add OCR or a different parser.
- Clients rarely use share links: invest more in feedback extraction from email and documents.
- Revision allowances are routinely exceeded: revisit the default allowance and the outcome options with the owner.
- The parity rule slows delivery more than it helps: relax it to "assistant tool within one release".

## More information

- Requirements from the content planner and the owner, 2026-11-07: brief formats (text plus PDF, PowerPoint, Word, forwarded email), client channels (email, PDF or PowerPoint, presentations, share links), rounds per post or per set with flexible outcomes, plans that change after approval, the assistant as a second way to do everything, and conversational asset editing with uploaded images.
