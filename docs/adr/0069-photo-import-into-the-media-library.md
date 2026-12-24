---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0009, ADR-0023, ADR-0024, ADR-0030, ADR-0037, ADR-0068]
---

# ADR-0069: Photo import: the media library suggests photos from the client's website and connected accounts, and staff pick them and confirm the rights

> **Implementation:** ✅ Completed: suggestions from the website crawl and the connected Instagram and Facebook, import after a rights confirmation (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The planner proposes the client's own photos before generating anything (ADR-0037), but the media library starts empty: photos arrive only when staff upload them one by one. The brand-library crawl already visits the client's website and keeps each page's images (Open Graph image, product images, images in the page). The client's connected Instagram and Facebook accounts hold the photos the client has already posted (ADR-0068). Products are already imported from the website automatically. How should photos reach the media library without staff downloading and re-uploading them?

## Decision drivers

- Fill the media library from what the client already has, so the planner can use real photos.
- Only use photos the client owns or licensed. A photo on the client's website may be stock or a partner's, so a person confirms the rights (ADR-0037).
- People shown in photos need consent before AI edits them (ADR-0024).
- Untrusted URLs are fetched safely (ADR-0023): the SSRF-guarded fetcher, size limits, and re-encoding.

## Considered options

1. **Suggest, then pick and confirm**: Athena lists candidate photos from the website and the connected accounts; staff tick the ones to keep and confirm the rights; only those are imported.
2. **Import everything automatically**, and let staff delete what they don't want.
3. **Leave it to manual upload.**

## Decision outcome

**Chosen option 1**, because it fills the library in a few clicks while a person still confirms the rights for every photo.

- **Suggestions** (`GET /api/clients/{id}/media/suggestions`) come from artifacts already stored, so listing costs nothing:
  - **Website:** the latest `CrawlSnapshot`. That means each page's Open Graph image, product images, and images in the page's content. Logos, icons, favicons, sprites, SVGs and `data:` URLs are skipped.
  - **Instagram and Facebook:** the recent post photos in the latest `SocialProfile` artifacts read through the client's connection (ADR-0068).
  - Each suggestion shows its source, the page or post it came from, and its caption. Photos already imported are marked, matched by source URL.
- **Import** (`POST /api/clients/{id}/media/import`) takes the ticked URLs and one rights confirmation for the batch, which is recorded on every photo. Each URL must be one of the current suggestions. For each photo, Athena:
  - fetches it through the SSRF-guarded fetcher;
  - rejects files that are not images, and images under 600 px on the long side;
  - re-encodes it like an upload, which strips metadata;
  - stores it as a media `Upload` with its `source_url` and a tag (`from website`, `from instagram`, `from facebook`).

  "Shows people" can be set at import and changed later, and consent stays off until a person records it (ADR-0024). Each result says imported, already in the library, or why it was skipped.
- **Costs.** Import costs no paid call: it reads stored artifacts and downloads the files. An audit event records who imported what.
- **Videos are not imported yet.** Reels and clips stay manual uploads.

### Consequences

- Good, because a new client's media library can hold dozens of real photos minutes after the brand library is built.
- Good, because every imported photo carries where it came from and who confirmed the rights.
- Bad, because Instagram's media URLs expire after a while; if an import fails for that reason, staff read the profile again.
- Bad, because website suggestions include images the client may not own; the rights confirmation is a person's judgement, not a check.
- Neutral, suggestions are only as good as the last crawl and the last social read.

### Confirmation

- Tests cover suggestions from a crawl snapshot and a social profile, the skipping of logos and icons, the refusal without a rights confirmation, the refusal of a URL that is not a suggestion, the skipping of small images, and repeat imports that change nothing.
- Each imported upload has `source_url`, `rights_attested` and an audit event.

## Pros and cons of the options

### Suggest, then pick and confirm

- Good, because rights are confirmed by a person and the library holds only chosen photos.
- Bad, because it needs a few clicks per client.

### Import everything automatically

- Good, because it needs no clicks.
- Bad, because it imports stock, partner and low-quality images, and nobody confirms the rights.

### Manual upload only

- Good, because nothing new is needed.
- Bad, because staff download and re-upload what Athena has already seen.

## Revisit triggers

- Staff import most suggestions unchanged: consider a "select all from Instagram" default.
- Clients ask for their reels and clips: extend the import to videos.
- A rights complaint about an imported photo: tighten what is suggested from the website.
