# DESIGN.md — Agency Editorial Workbench Design System

**Mode:** `Operate` (precision, restraint, high-density scanability, daylight-first editorial clarity)  
**Target Surfaces:** `projects/market-intelligence/gui/index.html` (Local Live Server + Static GitHub Pages) and future agency operational dashboards.

---

## 1. Physical Use Scene & Visual World
- **Scene:** A three-person agency team (Founder/Engineer, Graphic Designer, Junior Video Designer) reviewing Banha client dossiers on laptops and phones in daylight offices or cafés, and presenting clean visual proof sheets directly to clients.
- **World:** *Architectural Editorial Workbench* — warm alabaster drafting surface (`#F6F5F0`), crisp white sheets (`#FFFFFF`), cool-stone navigation rail (`#ECEAE3`), deep charcoal ink (`#14171F`), and disciplined Cobalt Ink (`#1D4ED8`) reserved strictly for primary actions, active selections, and focus rings.
- **Explicit Refusals:** No generic dark-mode/neon SaaS chrome, no gradient cards or gradient text, no nested card-in-card boxes, no decorative progress rings, no one-sided accent borders, and zero Unicode emoji standing in for UI icons.

---

## 2. Color Tokens (WCAG AA/AAA Verified)

| Token | Hex | Role |
| :--- | :--- | :--- |
| `--bg` | `#F6F5F0` | Primary workspace canvas (Warm Alabaster) |
| `--surface` | `#FFFFFF` | Primary document/sheet surface |
| `--surface-rail` | `#ECEAE3` | Secondary neutral layer for sidebar rail & toolbars |
| `--surface-subtle` | `#F1EFE9` | Hover states, table headers, quiet containers |
| `--border` | `#DDD9CE` | Hairline structural dividers |
| `--border-strong` | `#C5C0B2` | Interactive control outlines & active dividers |
| `--ink` | `#14171F` | Primary text (`15.8:1` on `#FFFFFF`) |
| `--ink-secondary` | `#474E5D` | Body prose, metadata (`7.8:1` on `#FFFFFF`) |
| `--ink-muted` | `#646B7A` | Captions, timestamps, placeholders (`5.1:1` on `#FFFFFF`) |
| `--accent` | `#1D4ED8` | Primary actions, active tab underline, selection, focus ring |
| `--accent-hover` | `#1E40AF` | Primary action hover |
| `--accent-tint` | `#EFF4FF` | Active item tint & subtle callout wash |
| `--crit` / `--crit-bg` | `#B91C1C` / `#FEF2F2` | Critical gap (`GAP_CRITICAL`) |
| `--mod` / `--mod-bg` | `#9A3412` / `#FFF7ED` | Moderate gap (`GAP_MODERATE`) |
| `--pass` / `--pass-bg` | `#0F766E` / `#F0FDFA` | Verified pass (`PASS`) |
| `--unk` / `--unk-bg` | `#475569` / `#F1F5F9` | Unobserved (`UNKNOWN_NEEDS_CAPTURE`) |

---

## 3. Typography & Rhythm
- **Single Workhorse Family:** `IBM Plex Sans Arabic` (`400`, `500`, `600`, `700`) with `system-ui` fallback.
- **Fixed `rem` Scale (Tight `1.15–1.2` Operate Ratio):**
  - Page Masthead / Business Name: `1.5rem` (`700`, line-height `1.28`, tracking `-0.015em`)
  - Section Heading: `1.05rem` (`700`)
  - Body / Evidence Prose: `0.9rem` (`400`, line-height `1.65`, max-measure `72ch`)
  - Controls / Table Cells: `0.84rem` (`500–600`)
  - Metadata / Pills / Captions: `0.75rem` (`600`)
- **Numerals & BiDi:** `font-variant-numeric: tabular-nums` globally; phone numbers, IDs, URLs, and percentages isolated in `dir="ltr"`.
- **Spacing Rhythm:** Base unit `4px` (`0.25rem`). Headings always carry more space above (`1.5rem–2rem`) than below (`0.5rem–0.75rem`).

---

## 4. Iconography, Components & Motion
- **Iconography:** 100% authored inline SVG icons (`viewBox="0 0 24 24"`, `stroke-width="1.75"`, `stroke-linecap="round"`, `stroke-linejoin="round"`). Zero emoji icons.
- **Readiness Visualization:** Proportional horizontal segmented meter (`PASS` / `MODERATE` / `CRITICAL` / `UNKNOWN`) with exact numeric legend instead of decorative circular gauges.
- **Overlays:** Native `<dialog closedby="any">` lightbox with `overscroll-behavior: contain` and pointer fallback; keyboard `ArrowRight`/`ArrowLeft` navigation and `Esc` dismissal.
- **Motion:** Functional state transitions only (`150–200ms ease-out`); zero page-load choreography; respects `@media (prefers-reduced-motion: reduce)`.
- **Browser Surfaces:** Custom themed `::selection`, `caret-color`, `:focus-visible`, `text-underline-offset`, and clean neutral scrollbars.
