---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0006, ADR-0013, ADR-0014, ADR-0015, ADR-0024, ADR-0029, ADR-0036, ADR-0039, ADR-0040]
---

# ADR-0041: Multilingual copy — en-SG first, with Chinese, Malay and Tamil as per-placement locales

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Everything in the pipeline is English-first: one copy per field, en-SG lint packs, Latin-script templates. Singapore campaigns around Chinese New Year, Hari Raya and Deepavali, heartland F&B and services, and clients serving specific communities routinely need Chinese, Malay or Tamil copy, often alongside English in the same post. How does Athena produce copy and on-asset text in several languages without inventing claims or breaking layouts?

## Decision drivers

- Claims must survive translation: a translated caption may not add or lose a fact (ADR-0024).
- Native quality matters more than coverage; a bad Tamil caption is worse than none.
- Layouts must handle CJK and Tamil scripts: line breaking, fonts, longer or shorter strings.
- Keep the number of LLM calls fixed per locale (ADR-0003).

## Considered options

1. **Source locale plus adaptation.** Copy is written and humanised in the source locale (en-SG by default); a `copy.localise` step adapts it per target locale with a glossary and carried claim ids; a back-check and the claims check validate it; compositor renders per-locale layers with script-aware fonts.
2. **Write natively in every locale** from the concept (one full copy pipeline per language).
3. **Machine translation API** of the final English copy.

## Decision outcome

**Chosen option 1**, because it keeps one creative source of truth, carries claims by id rather than by re-detection, and bounds the work to one adaptation call per locale.

### Locales

- `ChannelProfile.locales: list[Locale]` (default `[en-SG]`) and `Concept.locales` (defaults from the channel; a festive slot in the MomentsCalendar may suggest additional locales). Supported at launch: `en-SG`; added in Phase 3b: `zh-SG` (Simplified Chinese), `ms-SG`, `ta-SG`. Other English variants (`en-GB`, `en-AU`) by config.
- `PostCopy` and on-asset `TextLayer`s exist **per locale**; the layer manifest records the locale. Bilingual posts are two layer sets on one plate or one caption with both languages, as the template family (ADR-0040) and placement allow.

### Steps

- `copy.localise` (T1, one call per target locale per concept): input is the humanised source copy, the BrandKit glossary (brand name and product names kept as is, approved transliterations), tone descriptors, the ClaimsRegister facts used (by id, with their source wording), and the placement limits. Output is adapted copy per field with the same `claims_used` ids. The instruction is to adapt, not translate word for word, and to add nothing.
- **Back-check** (T2): the adapted copy is rendered back into the source locale and compared to the original for added or missing facts, numbers and offers; mismatches trigger one repair call. The claims check (ADR-0024) then runs on the localised copy against the register.
- Lint packs per locale in `config/copylint/<locale>.yaml`: character limits per placement by script, banned phrases, punctuation rules (full-width in Chinese), spelling variants. The humanisation rewrite (ADR-0015) runs only for locales that have a reviewed pack; others get lint and claims check only.
- Native-speaker review: each new locale pack and glossary is reviewed by a native speaker before it is active; eval cases per locale are human-rated.

### Compositing (amends ADR-0013)

- Script-aware font tokens: when the brand font lacks a script, the compositor substitutes a paired open-licence font (for example Noto Sans SC, Noto Sans Tamil) recorded as `substitute_for` in the BrandKit, with per-script size adjustments defined in the template family.
- Line breaking per script (CJK rules, Tamil cluster awareness) and per-locale fit checks: a localised headline that overflows picks the template's next smaller scale or the shorter alternative.
- In-image text (`text_mode = in_image`) stays **English only** until OCR accuracy for the other scripts is evaluated; the critic skips OCR for non-Latin locales and the planner does not propose in-image text for them.

### Consequences

- Good, because festive and community campaigns are possible with the same gates and claims safety.
- Good, because claims travel by id, so the claims check does not depend on detecting facts in a language it reads less well.
- Bad, because native review is a recurring human cost per locale, and adaptation quality for Tamil in particular will need iteration.
- Bad, because per-locale layers and captions multiply artifacts and review surface; Gate 1 shows locales as tabs.
- Neutral, one T1 and one T2 call per locale per concept (around US$0.03–0.08).

### Confirmation

- Eval suite `copy_localise` per locale: native-speaker rating ≥ 4/5 on ≥ 80 % of golden-set cases; zero added or missing claims after the back-check.
- Snapshot tests: every base template family renders fixture copy in all four scripts within safe areas.
- Tests: a locale without a reviewed lint pack cannot be enabled on a ChannelProfile.

## Pros and cons of the options

### Source plus adaptation (chosen)

- Good, because one creative source, bounded calls, claims by id.
- Bad, because adaptations inherit the English structure and may read less idiomatic than native-first copy.

### Native-first per locale

- Good, because the most idiomatic copy.
- Bad, because N parallel creative pipelines, divergent messages across languages, and N times the claims-check surface.

### Machine translation API

- Good, because cheap and simple.
- Bad, because literal, off-brand, blind to claims, and another processor of client content.

## Challenges to the brief

The brief says "English-first; any English-first market". This ADR keeps English first but adds Singapore's other official languages as placement locales, because the agency's clients need them for festive and community content.

## Revisit triggers

- Native-speaker ratings below 3.5/5 for a locale after two iterations: switch that locale to native-first drafting with a bilingual reviewer.
- OCR accuracy for zh/ta in-image text ≥ 98 % on the eval set: lift the English-only rule for in-image text.
