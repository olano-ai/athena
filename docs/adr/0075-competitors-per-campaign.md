---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0005, ADR-0031, ADR-0061, ADR-0063, ADR-0072]
---

# ADR-0075: Competitors live on the client and on a campaign; a campaign read covers both

> **Implementation:** ✅ Completed: each campaign keeps its own competitor list beside the client's, edited in the plan form's social research panel with posts entered by hand; a campaign read covers both lists and stays with its campaign; the client page shows only the client's reads (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Competitors are kept per client (ADR-0061, ADR-0072) and every campaign reads the same list. A client with many products competes with different businesses for each one: a bakery's croissant campaign faces other croissant shops, its hamper campaign faces gift companies. The content planner used to add competitors and their posts from the plan form (pull request 77 in the original repository). The owner asked that competitors can live in both places: on the client, for every campaign, and on a campaign, for that product. Where should a campaign's competitors live, what does a read cover, and who sees which read?

## Decision drivers

- Staff add competitors where they are working: the client page for the brand's usual rivals, the plan form for one product's.
- A campaign's research must not leak into another campaign, or crowd the client page.
- One way of reading and analysing for every list (ADR-0061, ADR-0068, ADR-0071), with the same pinned findings in plans (ADR-0031, ADR-0063).
- Artifacts stay immutable and versioned (ADR-0005).

## Considered options

1. **A list per campaign beside the client's; a campaign read covers both and is marked with its campaign.**
2. Only the client's list, with a "used for" tag per competitor naming campaigns.
3. A list per campaign that replaces the client's for that campaign.

## Decision outcome

**Chosen option 1.**

- **Lists.** The client's competitors stay in `CompetitorSet`. A campaign's own are a `CampaignCompetitorSet` (the same shape plus `campaign_id`), versioned per campaign. Both take links, notes and posts entered by hand (ADR-0072, ADR-0061).
- **Where staff edit them.** The client page's Competitors card edits the client's list. The plan form's social research panel has "This campaign's competitors and posts by hand", the same editor for the campaign's list (`GET/PUT /api/campaigns/{id}/competitors`).
- **Reads.** "Read these and the client's competitors" (`POST /api/campaigns/{id}/competitors/collect`) runs the usual competitors read over the client's list, then the campaign's, and writes a `CompetitorScope` naming the campaign into the run. A read without one is the client's. "Analyse patterns with AI" on a campaign read keeps its scope.
- **Who sees which read.** The client page shows only the client's reads. A campaign's panel lists the client's reads and its own (`GET .../competitors/reads?campaign_id=`). A plan may pin findings from the client's reads or its campaign's, never another campaign's; the default is the newest of those.

### Consequences

- Good, because product-specific research stays with the campaign that needs it and the client page stays about the brand.
- Good, because the brand's usual rivals still inform every campaign: a campaign read includes them.
- Bad, because the same competitor can sit on both lists and be read twice in a campaign read; staff can remove one.
- Bad, because a campaign's competitors are not offered to the client's next campaign; staff move one to the client page when it matters for every campaign.

### Confirmation

- Tests (`services/core/tests/test_competitor_evidence.py`): a campaign's list is kept apart from another campaign's of the same client; a campaign read covers the client's competitors then the campaign's; the client page and the client's reads list leave it out; the campaign's reads list includes it; analysing it again keeps its scope; another campaign of the same client cannot pin its findings.
- Playwright (`apps/web/e2e/plan.spec.ts`): adding a campaign competitor with a post by hand, saving and reading it from the panel, at desktop and iPhone widths, with axe.

## Pros and cons of the options

### Option 1, a list per campaign beside the client's

- Good, because each list lives where it is edited, and reads are scoped plainly.
- Bad, because two lists to keep tidy.

### Option 2, one list with "used for" tags

- Good, because one list.
- Bad, because the client page fills with every product's rivals, and every read covers them all.

### Option 3, a campaign list that replaces the client's

- Good, because the smallest read.
- Bad, because the brand's usual rivals drop out of product campaigns unless re-entered.

## Revisit triggers

- Staff often copy the same competitor between campaigns: add "move to the client" and "copy from another campaign".
- Campaign reads grow slow or costly with long client lists: let a campaign leave out some of the client's competitors.

## Challenges to the brief

None.
