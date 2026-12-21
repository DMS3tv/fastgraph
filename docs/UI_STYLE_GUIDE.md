# FastGraph UI Style Guide

## Purpose

Use this guide for all FastGraph interface work. Keep graph data, saved exports,
measurement behavior, and audio behavior separate from the interface style.

## Visual System

FastGraph uses a single cohesive precision-instrument design system in two
modes: **Light** (default) and **Dark**. Both modes prioritize scanability,
clear hierarchy, and WCAG AA contrast (>= 4.5:1) for UI copy and graph traces.

### Typography

| Role | Family | Size |
|---|---|---:|
| Caption | Inter (falls back to native platform sans) | 11 px |
| Body and controls | Inter (falls back to native platform sans) | 13 px |
| Section heading | Inter Semibold | 14 px |
| Screen heading | Inter Bold | 18 px |
| Technical / console | Inconsolata (falls back to native monospace) | 13 px |

### Geometry and Spacing

- `4 px` radius for checkboxes, swatches, and compact indicators.
- `6 px` radius for buttons, inputs, and tab controls.
- `8 px` radius for panels and graph viewport frames.
- Spacing scale: `4, 8, 12, 16, 24 px`.
- `1 px` hairline borders at rest; crisp accent focus ring on keyboard focus.

### Surface Hierarchy

1. `background`: Window chrome (`#F4F6F9` Light / `#111317` Dark).
2. `viewport`: Graph canvas (`#FFFFFF` Light / `#14171C` Dark).
3. `panel`: Sidebars, toolbars, and cards (`#FFFFFF` Light / `#181C22` Dark).
4. `raised`: Subtle grouped strips and secondary fills (`#F0F2F6` Light / `#1F242D` Dark).
5. `control`: Interactive buttons and fields (`#FFFFFF` Light / `#252B36` Dark).

### Buttons & Controls

- `primary` (`Measure`, `Export`): solid accent fill (`#1A5CFF` Light / `#4D8BFF` Dark) with crisp white text.
- `positive` (`Keep`, `Save`, `Upload`): soft green tint with high-contrast green border and text.
- `danger` (`Fail`, `Clear All`, `Remove`): soft red tint with high-contrast red border and text.
- `warning` (`Cancel`): soft amber tint when active; quiet neutral when disabled.
- `default` / `ghost`: clean bordered neutral controls with subtle 120 ms hover transitions and no glow halos.

### Layout Architecture

- **Top Navigation Bar:** Primary workspace switcher (`Measure | Curator`) on the left; live headphone/rig metadata badge, `Inputs`, `Bluetooth`, divider, and utility views (`Automation`, `Settings`) on the right.
- **Measure & Curator:** Both workspaces use a consistent **Left Sidebar + Right Graph Canvas** layout. Measure's left sidebar (`List` toggle) hosts Measurements, Groups, Notes, and Photos; Curator's left sidebar hosts Data layers, View, and Poster Text.

## Brand Mode

An optional external brand plugin (`dms/branding.py`) may override tokens,
trace colors, stylesheet extras, and Curator poster rendering when installed
via `FASTGRAPH_BRAND_PLUGIN`.
