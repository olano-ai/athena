---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0010, ADR-0023, ADR-0030, ADR-0059, ADR-0060, ADR-0061, ADR-0068, ADR-0071]
---

# ADR-0072: Any number of links per client and per competitor, on any platform, with the team's own notes

> **Implementation:** ✅ Completed: any number of links per client (migration 0033) and per competitor on any platform, platform inferred from the address; the team's notes on competitors, attributed and citable by the landscape; Instagram and Facebook read as ADR-0068, websites with their products as ADR-0071, and further websites and shops too, up to three sites per competitor (a marketplace shop such as Shopee or Lazada is read as its one page, never the whole marketplace); the client's own pages rated the same way as a benchmark. YouTube, TikTok, X, LinkedIn and Xiaohongshu are read from public logged-out pages only, one page at a time, and a login wall or empty page is kept with the notes without failing the run (tested against recorded shapes, not yet against live pages). Competitors per campaign as well: ADR-0075 (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

## Context and problem statement

A client has one website field, one Instagram field and one Facebook field, and a competitor is a name with one Instagram or Facebook handle. Real clients and competitors live in more places: Xiaohongshu for Chinese-speaking audiences in Singapore, TikTok, LinkedIn for business clients, YouTube, a second website or a marketplace shop. The team also knows things no page shows ("they run a giveaway every Friday", "their reels got much better since September"). The owner asked that the flow feel flexible, not limited to two networks, and that the team can add competitors and observations themselves as well as have Athena find them. How should sources be modelled so that adding a platform or a link never needs a schema change, and nothing blocks when a page cannot be read?

## Decision drivers

- Staff must be able to add any link they find useful, and their own notes, without waiting for code.
- Reading stays honest: a page that needs a login is recorded as unreadable, never guessed (ADR-0023, ADR-0061).
- The existing fields keep working; nothing already entered is lost.
- Discovery should work today with what we have (web search), and get better when DataForSEO is connected (ADR-0010).

## Considered options

1. **A list of links with a platform, an optional label and note, plus free-form observations**, for both clients and competitors; a reader per platform where one exists.
2. Add one fixed field per new platform (Xiaohongshu, TikTok, LinkedIn…).
3. Free text only: paste whatever into the notes.

## Decision outcome

**Chosen option 1.**

- **Links.** A client has `links: [{platform, url, label?, note?}]`, up to 20. A competitor has the same, up to 8, beside its name. `platform` is one of `website`, `instagram`, `facebook`, `tiktok`, `linkedin`, `xiaohongshu`, `youtube`, `shop`, `other`. The platform is inferred from the URL when it is known, and staff can change it. The client's existing website, Instagram and Facebook fields stay and are shown as the first links; a migration copies nothing, the API merges them.
- **Observations.** Each competitor has `observations: [{text, by, at, link?}]`: what the team noticed, in their words, with who and when. The landscape step (ADR-0061) reads them as the team's input, quoted and attributed, beside the analysed posts; a finding may cite an observation instead of a post.
- **Reading.** `social.collect` reads each link through the reader for its platform: Instagram and Facebook as ADR-0068 decides (Meta's Graph API first), and one website per competitor, with its products, in `competitor.sites` (ADR-0071; the first website link when none is set). TikTok, LinkedIn, Xiaohongshu, YouTube, shops and further websites are recorded as **"not read automatically yet"**, keeping the link and the team's notes; their readers come one at a time, each behind the same interface. Nothing fails because a platform has no reader.
- **Finding competitors.** Suggested competitors come from ADR-0071's search (web search, free first; DataForSEO once its key is set, ADR-0010), and the assistant (ADR-0073) offers that search in the chat. Found competitors are **suggestions** with the evidence; staff keep, edit or drop each one. Search results are untrusted input (ADR-0023).
- **Limits.** 10 competitors per client by default (ADR-0061), each with up to 8 links and 20 observations; configurable.

### Consequences

- Good, because a new platform is a new value and, later, a new reader, never a new column or form.
- Good, because the team's knowledge enters the analysis on equal footing with what Athena reads, and is attributed.
- Bad, because some links will sit unread for a while; the card says so plainly, so nobody waits for an analysis that is not coming.
- Bad, because inferring the platform from a URL can be wrong for unusual domains; staff can correct it.

### Confirmation

- Tests: a client with a Xiaohongshu and a LinkedIn link saves and shows them; `social.collect` with a TikTok link records "not read automatically yet" and still succeeds; the landscape prompt receives observations quoted with their author.
- Playwright: adding, editing and removing links and observations at desktop and iPhone widths, with axe.

## Pros and cons of the options

### Option 1, links and observations

- Good, because flexible and honest about what is read.
- Bad, because one more list to manage per competitor.

### Option 2, one field per platform

- Good, because simple forms.
- Bad, because every new platform is a migration and a release, which is exactly the rigidity the owner asked us to avoid.

### Option 3, free text only

- Good, because nothing to build.
- Bad, because nothing can be read automatically or cited.

## Revisit triggers

- A platform's public pages become readable through an official API (Meta business discovery, ADR-0061): add its reader.
- Staff regularly exceed the limits.

## Challenges to the brief

None. The brief asked for Instagram and Facebook first; this keeps them first and opens the rest.
