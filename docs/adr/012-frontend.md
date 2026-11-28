# ADR-012: React + TypeScript + Vite, design tokens in CSS, hand-built SVG charts

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated to Claude; visual design reviewed separately)
Guide ref: D12

## Context

The dashboard must show live readings, predictions and history for a handful of motors, in light
and dark mode, with professional, high-contrast design (owner's brief: clean, not "AI slop").
The visual design was agreed as a mockup first
(https://claude.ai/artifact/EzzGkwhZteq2xc9gDv3uC3). Data volume is small: 3–20 motors, 5 metrics,
about 180 points per chart.

Concepts:
- **Vite** is the dev server and bundler: instant reloads while developing, small optimised files for production.
- **TanStack Query** fetches and caches API data, re-fetching on an interval and keeping the last
  result on screen while it reloads (no flicker).
- **Design tokens** are named colours, spacings and fonts (`--surface`, `--text-muted`) defined once
  per theme; every component uses the names, so light/dark is one switch.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | React + TS + Vite, Tailwind v4 + shadcn/ui, ECharts, TanStack Query, Storybook, Playwright | Rich components and charts; visual regression tests | Many dependencies; ECharts alone is about 1 MB; generic component look needs effort to make distinctive |
| **Balanced (chosen)** | **React 19.3 + TypeScript 6.0 + Vite 8**, **TanStack Query 5**, design tokens as **CSS custom properties**, three **hand-built SVG chart components** (line with bands + crosshair, sparkline, health ring), Vitest + Testing Library | Small (a few runtime dependencies); the charts follow the agreed design and the chart rules exactly (2px lines, hairline grid, crosshair tooltip, table view); accessible by construction | We write and test the chart code ourselves (about 300 lines) |
| Simplest | Keep the vanilla HTML page from M0 | Zero tooling | No components, no tests, hard to grow into chat, tickets, vision |

All chosen packages are MIT or Apache-2.0.

## Decision

- `frontend/`: React 19.3, TypeScript 6.0 (strict; TypeScript 7 is not yet supported by typescript-eslint, checked 2026-11-29), Vite 8, TanStack Query 5; Vitest 5 + Testing Library
  for components; ESLint 10 with typescript-eslint and the React hooks rules.
- Theme: light and dark token sets in `src/styles/tokens.css`; the theme follows the operating system and
  can be overridden by a toggle (remembered in localStorage). Colours carry status only, always with a text label.
- Charts: hand-built SVG components. Lines 2px, hairline solid gridlines, crosshair plus tooltip on hover
  and keyboard, a "table" toggle so no value is hover-only.
- Data: polls `/api/v1/overview` every 2 s; history per selected motor every 10 s. Live push (SSE) is a later option.
- Serving: built to static files and served by **nginx-unprivileged** in its own container on
  127.0.0.1:8080, proxying `/api` to the API gateway. The old M0 page in the gateway is removed.

## When to revisit

- Many more chart types or large data volumes: adopt ECharts for those views (about two days per view).
- A design system arrives from the company: map its tokens onto ours (the token names stay).

## Consequences

- Good: small, fast, fully owned look; meets the accessibility rules; easy to extend with chat (M3) and tickets (M4).
- Bad: chart edge cases (gaps, time zones, resizing) are ours to handle and test.

## References

- React 19.3.1, Vite 8.4.0, TypeScript 6.0.3, TanStack Query 5.108.4 (npm registry, checked 2026-11-29)
- Vite 8 announcement: https://vite.dev/blog/announcing-vite8
- Chart rules: the dataviz guidance used for this project (mark specs, interaction, anti-patterns)
