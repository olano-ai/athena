# Athena visual direction

The owner chose this direction on 2026-11-07, from reference screens of Higgsfield's creative tools. Athena keeps its own name, logo and wording; only the visual style follows those screens. The clickable prototype in `prototype/index.html` is the working example. These values are the starting point for `packages/tokens` (ADR-0049).

## Principles

- **Dark only.** A near-black page, slightly lighter panels and hairline light borders. No light theme is planned.
- **One neon accent.** Lime marks the primary action, the current selection, badges and key links. Everything else is grey.
- **Image first.** Work appears as large rounded tiles with a bold label underneath.
- **Settings are pills.** Format, ratio, language, media source and counts appear as dark rounded pills with an icon and a label, never as bare dropdowns.
- **Costs sit on the button.** A paid action shows its cost on the primary button after a ✦, for example "START PRODUCTION ✦ $10.02".

## Tokens

| Token | Value | Use |
|---|---|---|
| `bg` | `#0a0a0a` | page |
| `surface` | `#131313` | panels and cards |
| `raised` | `#1b1b1b` | pills, secondary buttons, hover |
| `sunken` | `#0f0f0f` | sidebar, inputs, control bars |
| `border` | white at 8 %, strong at 14 % | hairlines |
| `fg` / `muted` / `faint` | `#f4f4f5` / `#a1a1aa` / `#71717a` | text |
| `accent` | `#d4ff3f`, gradient `#e6ff6b` to `#c2ef2c` | primary action, selection, badges |
| `accent-soft` / `accent-line` | lime at 10 % / 38 % | tinted backgrounds and outlines |
| status | green `#4ade80`, amber `#fbbf24`, red `#f87171`, sky `#7dd3fc`, each with a 12 % tint | passed, warning, blocked, information only |

Radii: cards 18px, controls 12px, pills fully round.

## Type

- **Geist** for the interface.
- **Archivo**, condensed to 75 % width at weight 850 and uppercase, for page titles, the big numbers in stat tiles and primary buttons.
- **Geist Mono** for money, dates and counts.

## Components

- **Primary button:** lime gradient, black uppercase condensed label. The large size is used for the one main action on a screen.
- **Secondary button:** a dark raised pill with a light label. Ghost buttons are for minor actions such as Undo.
- **Selection:** a 3px lime ring on the chosen tile and a lime check circle, centred on the tile for a single choice, or at the corner for an approved item in a list.
- **Navigation:** a sidebar with a lime-outlined "+ New campaign" button, icon items, lime count badges, italic lime NEW badges and an account card at the bottom. On phones it becomes a slide-in drawer.
- **Announcement strip:** a lime-tinted bar at the top of the page for notices.

## Boundaries

- These are Athena's own interface tokens. Client brand colours and fonts live only in layout kits and the compositor (ADR-0040), never here.
- Contrast must meet WCAG 2.2 AA on the dark background (ADR-0049). Lime is used for text only on dark surfaces, never on white.
