# Layouts

The base layout library ([ADR-0040](../docs/adr/0040-layout-kits.md)): template families the compositor uses to place text and the logo over a plate ([ADR-0013](../docs/adr/0013-on-asset-text-compositing.md)). Text and logos are never generated into the image.

```
layouts/base/_shared.css          the system every family inherits: margins, type, eyebrow, button, logo rules, fades
layouts/base/<family>/family.yaml name, version, when to use it, ratios, slots with what each sits on
layouts/base/<family>/template.html  one responsive file; the body carries the ratio class r-1x1, r-4x5, r-9x16 or r-16x9
```

## The families

| Family | What it is | Use it for |
|---|---|---|
| `bottom-scrim` | Full photo, words low on the left over a long soft fade | food, places, people, moments: when the photo should do the talking |
| `brand-panel` | Photo on top, a panel in the brand colour below with the words, button and logo | offers, launches, anything the client should own visibly |
| `side-split` | Photo on one half, a calm column in the background colour with the headline in the brand colour | services, classes, explainers |
| `top-band` | Headline first, large and in the brand colour; the photo bleeds beneath | announcements, launches, statements |
| `framed` | The photo as a print with even margins, the headline as a gallery caption beneath | products, menus, carousels |
| `corner-card` | Full photo with a frosted card low in the frame | busy photos that need a quiet place for the text |
| `offer-sticker` | Full photo, a round sticker in the accent colour with the price or tag | promotions, prices, limited runs |
| `polaroid` | An instant print, tilted a touch, with the caption in its border (beside it in landscape) | community, behind the scenes, thank-yous |
| `marker` | Every headline line in its own strip of the brand colour over the photo | hooks, opinions, tips, short punchy lines |
| `cover` | Masthead logo at the top, centred headline at the bottom, like a magazine cover | hero moments, campaign openers, brands with a strong wordmark |
| `quote` | A large quote mark and the customer's words on the second brand colour, the photo set off to one side and running off the edges | reviews, testimonials, press lines, a word from the founder; real quotes only |

The newest family, `quote`, at 4:5, 9:16 and 1:1 with a short and a long headline (a fictional client; landscape is in [layout-quote-landscape.jpg](../docs/images/layout-quote-landscape.jpg)):

![The quote family at three ratios, with a short and a long headline](../docs/images/layout-quote.jpg)

Every family at 4:5, 9:16, 1:1 and 16:9, for a fictional client:

![Every template family at four ratios](../docs/images/layouts-families.jpg)

The planner reads each family's `description` to choose one per concept, so the description says what it looks like and when it suits.

## Design rules

These are what make the output look designed rather than generated. Keep to them in every family and in client kits.

- **One system.** `_shared.css` defines the parts: the outer margin (`--m`, 72 px at 1080 wide, 88 px for 16:9), the type (headline tight and heavy, subline quiet, a measured line length), the eyebrow (a small spaced label with an accent dot, never a coloured box), the button (an outlined pill in the text colour of its surface, with an arrow, never a loud block) and the logo rules. Families only place these parts.
- **Type does the work.** Hierarchy comes from size, weight and space, not from frames, borders or drop shadows on text. Headlines never break a word: a long word overflows and the fit loop shrinks the type instead. The headline carries `0.2em` of room under its last line, taken back by its margin, because tall serif fonts reach below a tight line and would otherwise be cut and shrunk; keep both when you restyle it ([before and after](../docs/images/layouts-tall-fonts.jpg)).
- **The photo is the hero.** Full bleed where it can be; panels and columns hug their text (within a minimum and a maximum) and give the photo the rest. No borders around photos. Fades are long and eased, never a hard band.
- **Brand colour as colour, not as paint.** Headlines take the brand colour on light surfaces where it passes contrast (`fg: primary` in the slot; the compositor falls back to the surface's text colour where it does not). Only `brand-panel` and `marker` use the brand colour as a surface.
- **The logo sits bare.** It gets a backing only where it would otherwise disappear: a dark logo over the photo or a fade, or a logo the same tone as the panel under it. The compositor measures the logo and the brand surfaces and sets the body classes `logo-dark` / `logo-light` and `primary-dark` / `secondary-dark` / `background-dark` (and `-light`); a family says what the logo sits on with `data-logo-on="photo|scrim|primary|secondary|background"`.
- **Stories keep clear** of the top 250 px and the bottom 340 px (`--safe-top`, `--safe-bottom`), where Instagram and Facebook draw their own controls.
- **Even margins, always.** Nothing sits closer than `--m` to an edge except full-bleed photos, panels and fades.

## The template contract

- Templates bind **brand tokens**, never literal colours or fonts: `--primary`, `--secondary`, `--accent`, `--background`, `--text`, `--on-primary`, `--on-secondary`, `--on-accent`, `--on-background`, `--font-heading`, `--font-body`, and per slot `--fg-headline`, `--fg-subline`, … (the colour the compositor chose for that slot). The compositor fills them from the client's BrandKit.
- `$plate` is the prepared photo (a data URI), `$logo` the logo element (empty when the client has none). Text slots are `$headline`, `$subline`, `$cta`, `$badge` and `$legal`, already HTML-escaped. `$headline_class` and the like are `empty` when the slot has no text, so CSS can hide them.
- An element with `data-slot` and `data-fit` shrinks from `data-max` to `data-min` pixels until it fits. The slot with the most of its own range left gives way first, so the headline and the subline come down together. If something still overflows, the slot is reported and QA fails the asset.
- Each slot in `family.yaml` names the surface it sits on (`bg: primary | secondary | background | accent | scrim`), may ask for a brand colour (`fg: primary`), and, for a translucent panel, gives its opacity (`alpha: 0.92`) so the contrast check assumes the worst photo behind it. A family with text on a fade declares `scrim: { colour, alpha }`: the depth the fade reaches where the text sits. The compositor picks text colours that pass WCAG contrast on it (4.5:1, or 3:1 for large headlines), and QA checks the result.

## Changing a family

Any change bumps the family's `version` (like prompts, [ADR-0011](../docs/adr/0011-prompt-registry-and-eval-gating.md)). `tests/test_production.py` renders every family at every ratio on a fixture photo, with short and long copy, and checks that the text fits and the contrast passes. Look at the renders before you merge: a pull request that changes a family shows a contact sheet of every ratio.
