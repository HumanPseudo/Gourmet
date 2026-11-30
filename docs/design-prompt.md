# Gourmet Design System — Strict Execution Prompt

## Reference & Intent
- **Visual reference**: https://www.jungsik.kr/ (Jungsik Seoul) — quiet luxury, editorial restraint, Korean fine-dining precision.
- **Product**: Gourmet, a restaurant POS and operations system (POS terminal, kitchen KDS, orders, floor, reservations, inventory, reports, customer menu).
- **Design goal**: Replace the current mixed Bootstrap-inline/POS-dark-card aesthetic with a cohesive, disciplined system that feels like a premium restaurant operation tool — calm, confident, legible, fast.

## Non-Negotiables
1. **Single design system**. All screens use the same tokens, typography, spacing, components, and color semantics. No ad-hoc hex colors in templates except token definitions.
2. **No generic SaaS look**. No purple gradients, no default Bootstrap blue/green/red as primary palette, no rounded-card-everything kit, no emoji-as-icon chrome in navigation, no decorative shadows on every card.
3. **Jungsik tone, POS function**. Borrow Jungsik's restraint: generous whitespace, hairline rules, editorial type, muted earth/ink palette, deliberate hierarchy. Adapt for operations: clear status, dense-but-readable data, fast scanning, strong focus states.
4. **Accessible & responsive**. WCAG AA contrast, visible focus, keyboard operable, respects `prefers-reduced-motion`, usable at mobile widths for customer/login/simple views and desktop for POS/KDS.
5. **No emojis in UI chrome**. Remove emoji from nav, headings, buttons, badges. Use text, small SVG/icons only where functionally needed, or typographic markers.
6. **No inline style attributes for design**. Migrate to semantic classes/components in `ui/main.css` (Tailwind v4 `@theme` + component classes). Inline styles allowed only for truly dynamic runtime values (e.g., floor plan coordinates).
7. **Preserve behavior**. Do not break HTMX attributes, Alpine/x-data hooks, form names, URLs, data attributes, JS selectors used by existing JS. Visual refactor only unless a bug is obvious.

## Design Tokens

### Color
Use a warm, restrained palette inspired by stone, ink, linen, and lacquer. Light mode default for admin/staff pages; POS terminal may use a deep "lacquer" dark variant but with same semantic tokens.

```css
@theme {
  /* Base */
  --color-ink: #1A1816;        /* primary text / dark surfaces */
  --color-ink-soft: #3D3835;
  --color-stone: #6B6560;      /* secondary text */
  --color-ash: #9A948D;        /* muted */
  --color-line: #E5E0DA;       /* hairline borders */
  --color-line-soft: #EDEAE5;
  --color-paper: #F7F5F2;      /* app background */
  --color-linen: #FBFAF8;      /* surface */
  --color-white: #FFFFFF;

  /* Accent - restrained, used sparingly */
  --color-brass: #8A6A43;      /* primary action/accent, inspired by warm metal */
  --color-brass-soft: #B08D63;
  --color-brass-wash: #F3EDE4;

  /* Semantic status - muted, not neon */
  --color-success: #4A6741;
  --color-success-wash: #EEF3EC;
  --color-warning: #8A6A2F;
  --color-warning-wash: #F7F1E3;
  --color-danger: #8B4A44;
  --color-danger-wash: #F6ECEB;
  --color-info: #4F5F6B;
  --color-info-wash: #EDF1F3;

  /* Dark/lacquer variant (POS/KDS optional surfaces) */
  --color-lacquer: #141210;
  --color-lacquer-surface: #1E1B18;
  --color-lacquer-raised: #262320;
  --color-lacquer-line: #332F2B;
  --color-lacquer-text: #F3EFEA;
  --color-lacquer-muted: #A8A098;
}
```

### Typography
- **Display/heading**: `"Cormorant Garamond", "Noto Serif KR", Georgia, serif` — editorial, refined. Use for page titles, key numbers where appropriate, brand mark.
- **Body/UI**: `"Noto Sans KR", "Helvetica Neue", Arial, sans-serif` — clean, legible, operational.
- **Mono/data**: `"IBM Plex Mono", ui-monospace, monospace` — only for IDs, codes, receipts/timestamps where useful.
- Type scale: 12/13/14/16/18/24/32/40. Body 14-16px, line-height 1.5-1.65. Headlines tight tracking, no all-caps labels except tiny micro-labels with letter-spacing.
- No bold-everything. Use weight and size deliberately.

### Spacing & Layout
- 4px base grid. Generous padding; let content breathe.
- Max content width for admin pages ~1200px; POS/KDS can be full-width.
- Hairline borders (`1px solid var(--color-line)`) over heavy boxes/shadows.
- Border radius: small and consistent — 2px for inputs/buttons, 4px for cards/panels. No 12px+ rounded SaaS cards everywhere.
- Shadows: almost none; use border and background contrast.

### Components
- **Nav**: quiet top bar, brand wordmark, text links, active state via underline or subtle brass indicator. No emoji.
- **Buttons**: primary (ink or brass), secondary (outline/hairline), ghost, danger. Small radius, clear hover/focus.
- **Cards/panels**: linen/white surface, hairline border, minimal radius, no drop shadow.
- **Tables**: clean rows, hairline separators, generous cell padding, muted header.
- **Status chips**: muted wash + text color, not saturated solid pills except where critical.
- **Forms**: hairline inputs, clear labels, visible focus ring in brass/ink.
- **Modals**: centered, restrained, scrim, clear close.

## Page-Specific Direction
- **Base shell**: elegant minimal header with "GOURMET" wordmark, calm nav, content container.
- **Login**: centered, quiet, editorial — feels like entering a refined restaurant system.
- **Dashboard/index**: calm overview, clear hierarchy, no loud colored blocks.
- **POS terminal**: dark lacquer variant acceptable for focus/speed, but must use same tokens/typography/components. Reduce visual noise; cart/bill/status clear.
- **Kitchen/KDS**: operational clarity, status color only where meaningful, strong typography for table/item/qty.
- **Orders/detail**: ledger-like clarity, clear totals, restrained status.
- **Floor/reservations/inventory/reports**: clean admin tables/cards, consistent with base shell.
- **Customer menu**: closest to Jungsik public feel — refined, appetizing, minimal, image-forward but calm.

## Implementation Order
1. Create token system + base components in `ui/main.css` (Tailwind v4 `@theme` + `@layer components`).
2. Refactor `base.html` shell, nav, messages, typography, container.
3. Refactor login, index, error pages.
4. Refactor admin/staff pages extending base (orders, dashboard, reports, inventory, reservations, floor, kitchen, to-serve).
5. Refactor POS terminal (standalone) to use shared tokens/components; keep its dark lacquer variant intentional.
6. Refactor customer-facing templates.
7. Replace emoji chrome with text/SVG markers; normalize status colors.
8. Verify templates render, HTMX/Alpine hooks intact, JS selectors intact.

## Verification
- `npm run tailwind-build` (or docker equivalent) succeeds.
- Grep for old Bootstrap palette hexes in templates should drastically reduce.
- Key IDs/classes used by JS remain: `#kitchen-board`, `#to-serve-board`, `#reason-modal`, `#mesero-modal-container`, `#cart-summary`, `#product-modal-container`, `.p-modal`, `[data-modal-open]`, `[data-modal-close]`, `.js-cancel-*`, `.split-item`, POS Alpine hooks/data attributes.
- Visual sanity check on main templates.
