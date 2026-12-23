---
name: Friday
description: An illustrated personal AI workspace with a live route from device to model.
colors:
  sky: "#87cfff"
  orange: "#ff5b13"
  mist: "#e2f4ff"
  mint: "#84e1bd"
  signage-black: "#0b1826"
  signage-black-deep: "#081523"
  ground-light: "#fafaf7"
  ground-light-secondary: "#eef3f7"
  ground-light-tertiary: "#e4edf4"
  surface-light: "#ffffff"
  rule-light: "#d4dee5"
  ink-light: "#0b1826"
  ink-light-secondary: "#455b6c"
  ink-light-tertiary: "#586f80"
  ground-dark: "#0e1c2b"
  ground-dark-secondary: "#16283a"
  ground-dark-tertiary: "#20364a"
  rule-dark: "#30465a"
  ink-dark: "#f3f8fd"
  ink-dark-secondary: "#c1d1df"
  ink-dark-tertiary: "#9db3c7"
  action-light: "#12579a"
  action-light-hover: "#0a3c75"
  action-dark: "#87cfff"
  action-dark-hover: "#bcdeff"
  fail-light: "#da1912"
  fail-dark: "#ff8277"
  line-local: "#13846b"
  line-cloud-light: "#ff5b13"
  line-cloud-dark: "#ff763c"
  line-tools-light: "#a88702"
  line-tools-dark: "#fccc0a"
  line-data: "#2877ac"
  line-none-light: "#8a8a85"
  line-none-dark: "#777777"
typography:
  page-title:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "clamp(32px, 4cqi, 44px)"
    fontWeight: 710
    lineHeight: "1.06"
    letterSpacing: "-0.048em"
  top-bar-title:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "20px"
    fontWeight: 700
    lineHeight: "28px"
    letterSpacing: "0"
  body:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: "22px"
    letterSpacing: "0"
  control:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: "20px"
  section-heading:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "13px"
    fontWeight: 700
    lineHeight: "18px"
    letterSpacing: "0.06em"
  label:
    fontFamily: "Archivo Variable, Archivo, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "12px"
    fontWeight: 700
    lineHeight: "16px"
    letterSpacing: "0.06em"
  figure:
    fontFamily: "JetBrains Mono Variable, JetBrains Mono, ui-monospace, Cascadia Mono, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: "18px"
    fontFeature: "tnum"
  code:
    fontFamily: "JetBrains Mono Variable, JetBrains Mono, ui-monospace, Cascadia Mono, Consolas, monospace"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: "20px"
    fontFeature: "tnum"
rounded:
  none: "0px"
  small: "6px"
  base: "10px"
  large: "14px"
  panel: "18px"
  full: "9999px"
spacing:
  rule-bar: "3px"
  line: "5px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  strip-width: "268px"
  system-panel-width: "320px"
  top-bar-height: "56px"
components:
  button:
    backgroundColor: "transparent"
    textColor: "{colors.ink-light}"
    typography: "{typography.control}"
    rounded: "{rounded.base}"
    padding: "0 14px"
    height: "36px"
  button-primary:
    backgroundColor: "{colors.action-light}"
    textColor: "{colors.surface-light}"
    rounded: "{rounded.base}"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.action-light-hover}"
  button-small:
    typography: "{typography.control}"
    padding: "0 10px"
    height: "28px"
  input:
    backgroundColor: "{colors.surface-light}"
    textColor: "{colors.ink-light}"
    typography: "{typography.control}"
    rounded: "{rounded.base}"
    padding: "6px 10px"
    height: "36px"
  strip-row:
    backgroundColor: "{colors.signage-black}"
    textColor: "#ffffff"
    typography: "{typography.body}"
    padding: "0 20px"
    height: "36px"
  strip-row-active:
    backgroundColor: "#203b54"
    textColor: "#ffffff"
  chip:
    textColor: "{colors.ink-light-secondary}"
    rounded: "{rounded.base}"
    padding: "0 8px"
    height: "22px"
  panel:
    backgroundColor: "{colors.surface-light}"
    rounded: "{rounded.base}"
  model-pill:
    textColor: "{colors.ink-light}"
    rounded: "{rounded.base}"
    padding: "0 12px"
    height: "36px"
---

# Friday design guide

The landing page introduces Friday on a coastal train journey. The app brings that journey into the workspace through the route diagram, the sky-blue F, and the small orange stop beside the page title. The two screens serve different reading speeds.

## What carries across

- Use [brand.css](frontend/brand.css) for the shared palette, route mark and message shape. Keep the warm paper, navy ink and sky blue recognizable across both entry points.
- Use Archivo for headlines and prose. Use JetBrains Mono for route labels, keyboard shortcuts and technical values. The orange stop is a visual accent. Error states have their own color and a text explanation.
- Give the landing page room for the scenery. Its Chat preview uses the same message shapes and route vocabulary as the workspace. Only the live route in the workspace reports actual connection status.
- On an empty Chat, use the daylight panorama and companion in light mode and the evening scene in dark mode. Once a conversation starts, give that space back to messages. Keep the composer easy to reach.
- Keep the 56px app header focused on model selection and approvals. Show the full model ID, engine and response time in Chat’s system panel. When Friday is offline, link directly to connection settings.
- Start other pages with the shared page heading. Add a short explanation or action only when it helps the reader take the next step. Keep tables, lists and timelines compact. Use gentle corners on controls and larger curves on the illustrated panel.
- Keep the navigation dark in both themes. The current page uses an orange marker and the current conversation has a sky-blue bar. Keep New chat, search and the footer in reach. Let the navigation and history scroll together, with single-line titles and a collapsible Pinned section. On small screens, open menus vertically and close the drawer after navigation.
- Follow the device theme on a first visit. Respect saved overrides, keyboard focus, reduced motion and the user's choice of model.

## Checking changes

Check both Get started links, a direct Chat reload, a populated conversation, Today and Settings at phone and desktop widths. Check the greeting over both scenes. The artwork should leave the heading clear, even when the viewport is narrow.

<details>
<summary>Original route diagram design, kept for historical context</summary>

The notes below describe the earlier workspace. The current guide and [workspace stylesheet](frontend/src/index.css) supersede its color, shape, imagery and interaction rules.

## Overview

**Creative North Star: "The Route Diagram"**

The assistant is a network, and the interface draws it. A request leaves this device, passes an engine, optionally calls tools, and ends at a model. The design borrows the visual language of the 1972 New York subway diagram and Unimark wayfinding: a black signage strip, white grotesk type, circular letter bullets, 5px colored lines on straight and 45/90-degree angles, and open-circle stations. Nothing in the interface is decorative. A colored line always means a real engine family, and a station always stands for a real step the app recorded.

The app is an operating tool used all day, so density and legibility lead. Surfaces are flat, bordered and square-cornered (2px). Depth comes from 4px rule bars, never shadow. Dark is the default theme; light is a separate, fully tuned theme, not an inversion. Both are chosen by the `.dark` class, and the toggle cycles Light, Dark, System.

Confirmed rejections: no gradients, no emoji, no glass or blur, no glow, no shadows, no pill-shaped status badges, no rounded cards.

**Key Characteristics:**
- Black signage strip sidebar in both themes, 232px. Text-only rows; the current page gets a 4px white platform marker on the strip edge.
- The live route (This device, Friday server, engine, model) sits in the top bar on every page. It is the signature: when the server fails, the line breaks there and every later segment is dashed grey.
- Colour is reserved: line colours for engine families, one blue for action and selection, red for failure only. Everything else is neutral.
- Stations are open circles. A filled station means "current" (live or in progress).
- Figures (ids, latencies, token counts, costs) are set in JetBrains Mono with tabular numerals.
- Motion is single-axis, 120 to 200ms, ease-out. No bounce, no scale on hover.

## Colors

A signage palette: near-black and off-white grounds, four engine-family line colours, one action blue, one failure red.

### Primary
- **Route Blue** (light `#0039a6`, hover `#002d85`; dark `#4f8cff`, hover `#72a3ff`): the only action colour. Primary buttons, selected tabs (4px bottom bar), focus outlines (2px, 2px offset), links, text selection, the caret, input focus borders, active toggle borders. Dark text on it in dark theme (`#0a0a0a`), white in light.

### Secondary: engine-family lines
These four colours identify where a thing runs. They appear on stations, route segments, line-map rails and letter bullets, and nowhere else.
- **Local Green** (`#00933c`, both themes): local engines (ollama, llama.cpp, vLLM and any engine not named as cloud). Also the "This device" station.
- **Cloud Orange** (light `#f95000`, dark `#ff6319`): cloud engines and providers (cloud, litellm, nim, openai, anthropic, gemini, google, groq, openrouter, atlascloud) and models matched by cloud id or prefix.
- **Tools Yellow** (light `#a88702`, dark `#fccc0a`): tool-call stations. The light value is darkened to hold 3:1 on the light ground.
- **Data Brown** (`#996633`, both themes): memory, connectors, data sources, Deep Research searches.
- **Unassigned Grey** (light `#8a8a85`, dark `#777777`): no engine known, and the dashed "unavailable" station.

### Tertiary
- **Failure Red** (light `#da1912`, dark `#f1554f`): errors, failed stations, the 4px fail rule bar on the offline banner, danger buttons, error toasts. Never used for emphasis.

### Neutral
- **Signage Black** (`#111111` light, `#000000` dark): the sidebar strip; also the user message block in light theme. Strip text is `#ffffff`, muted `#a3a3a3`, hover `#222222` (light) or `#1f1f1f` (dark), inner rule `#4a4a4a` or `#3a3a3a`.
- **Ground** (light `#fafaf7`, dark `#141414`): page background. Secondary `#f2f2ee` / `#1c1c1c`, tertiary `#e9e9e4` / `#242424` for hover fills, code blocks and skeletons.
- **Surface** (light `#ffffff`, dark `#1c1c1c`): panels, dialogs, popovers, the composer.
- **Rule** (light `#ddddd8`, dark `#2e2e2e`): 1px borders. Subtle rule `#e9e9e4` / `#242424`. Input border is stronger (`#77776f` light, `#6e6e69` dark) so fields hold 3:1.
- **Ink** (light `#111111`, dark `#f2f2ee`): body text. Secondary `#4d4d49` / `#b5b5b0`, tertiary `#66665f` / `#8f8f8a`.
- **User block** (light `#111111`, dark `#2e2e2e`): solid block behind user messages, white text.

### Named Rules
**The Family Rule.** A line colour names an engine family. Navigation, headings, buttons and decoration never take one, and a screen shows only the families present in its data.

**The One Blue Rule.** Action and selection share a single blue per theme. Success is not green; "ok" is a word in mono type.

**The Words Not Pills Rule.** Status is plain text (`StatusText`: default, muted, fail), never a coloured badge.

**The Two Themes Rule.** Each theme is checked on its own: text 4.5:1 or better, lines, stations and focus marks 3:1 or better. `prefers-contrast: more` darkens rules and secondary text further. `prefers-color-scheme: dark` applies the dark values unless `.light` is set.

## Typography

**Display and body font:** Archivo (variable with the width axis, self-hosted through `@fontsource-variable/archivo/wdth.css`, so it works offline in Tauri), fallbacks Segoe UI, system sans, Helvetica Neue, Arial. Display text is set expanded like station signage: wordmark 125%, page titles 115%, the chat greeting 118%. Body and controls stay at normal width.
**Figure and code font:** JetBrains Mono (variable, `@fontsource-variable/jetbrains-mono`), fallbacks ui-monospace, Cascadia Mono, Consolas. Always with tabular numerals.

**Character:** One neo-grotesk does all the speaking, in two weights that matter (400 and 700, with 500/600 for controls). Mono marks data: if a value could be copied, compared or timed, it is mono.

### Hierarchy
- **Page title** (700, 28px, 34px line, 115% width): `PageHeader` title. One per page; the top bar never repeats it.
- **Top-bar title** (700, 20px, 28px line): conversation or page name in the 64px top bar.
- **Body** (400, 15px, 22px line): default text and chat messages. Prose in replies uses 24px line height; replies cap at 720px.
- **Control** (500, 14px, 20px line): buttons, inputs, tabs (tabs use 600).
- **Section heading** (700, 12px, 16px line, 0.06em, uppercase, secondary ink): `SectionHeading`, under a 1px rule.
- **Label** (700, 12px, 16px line, 0.06em, uppercase): table headers, strip group labels.
- **Figure** (mono 400, 12px, 18px line): route popover figures, line-map status, `StatusText`, page meta lines (13px).
- **Code** (mono, 13px, 20px line): code blocks and inline code (0.85em).

### Named Rules
**The Mono Means Data Rule.** Ids, model names, latencies, token counts and costs are mono with tabular numerals. Labels and sentences are never mono.

**The Uppercase Is For Rules Rule.** Uppercase with tracking appears only on section headings, labels and table headers, each sitting under or over a rule.

## Layout

A three-column shell inside a full-height, non-scrolling root: strip, centre column, optional System panel.

- **Strip:** 232px, collapsible to 0 (a small black toggle remains), fixed overlay with a scrim below `md`. Sections: wordmark row (60px) over a 4px white rule; two nav groups of four 36px rows; a 1px inner rule; the conversation list with search and "New chat".
- **Top bar:** 64px, 1px bottom rule, `pl-5 md:pl-8`. The conversation title (Chat only), then the live route ending in the model button (opens the picker, `⌘K`); "Configure endpoint" when the server is offline. At right: Quick Capture, approval bell, System panel toggle (Chat only).
- **Offline:** no banner. The live route shows the failed Friday station and dashed segments after it; pages that depend on the server show one empty state instead of failing panels.
- **System panel:** 320px, right of Chat only. Sections Network, Device (with the server's agent name), This session, each under a `SectionHeading`.
- **Chat column:** messages max 720px, composer at the bottom.
- **Page content widths:** one shared left edge; 1200px for Today, Overview, Agents, Logs and Settings; 960px for Data Sources and Walkthrough; prose lines cap near 65ch.
- **Rhythm:** 8px base. 16px between a heading and its content, 24px between sections, 20px strip padding.

Responsive: the strip becomes an overlay drawer below `md`; Quick Capture hides below `xl`; the device and engine labels in the live route hide below `sm` (stations stay); the model id truncates at min(280px, 22vw).

## Elevation & Depth

There are no shadows. Every shadow token resolves to `0 0 #0000`. Depth is expressed three ways: a 4px rule bar on top of a raised object (dialogs, popovers, route figures, toasts), a 1px border, and a tonal step between ground, secondary and surface. Hover raises a border from rule to input-border or fills with the tertiary ground. Overlays use a flat `rgb(0 0 0 / 0.6)` scrim with no blur.

### Named Rules
**The Rule Bar Rule.** "Raised" means a 4px bar on the top edge, in ink colour, or fail red for errors. It never means a shadow, glow or blur.

## Shapes

Rectangles with 2px corners (0 where a block meets an edge, such as code blocks inside a wrapper). Circles exist only as stations (open circle, 3px stroke from 12px up, 2px below) and letter bullets (20px filled circle with a 0.55em bold letter). Lines are 5px strokes (`--line` rail, `.tn-seg` segment). A route segment takes the colour of the station it leads into. A line-map rail is split into top and bottom halves, each taking its own station's colour.

Station states: **open** (stroked, ground-filled), **current** (filled), **unavailable** (dashed grey stroke), **failed** (red stroke).

## Components

### Buttons (`tn-btn`)
- **Shape:** 2px corners, 2px border, 36px high (28px small), 14px type, 14px side padding.
- **Default:** transparent with an input-border stroke. Hover moves the stroke to full ink.
- **Primary:** action blue fill and border, on-action text. Hover darkens (light) or lightens (dark).
- **Ghost:** no border, hover fills tertiary ground. **Danger:** fail-red stroke and text, 12% red fill on hover. **Invert:** ink fill, ground text.
- **Icon button** (`tn-icon-btn`): 32px, secondary ink, tertiary-ground fill on hover, expanded or pressed.
- **Disabled:** 45% opacity (35% for icon buttons), `not-allowed`.

### Inputs (`tn-input`, `tn-textarea`, `tn-select`)
2px input-border stroke, input-bg fill, 36px high, 14px type. Focus turns the border action blue (the global 2px outline is suppressed on these fields because the border carries focus). Disabled uses disabled-bg and tertiary ink. The composer (`tn-composer`) is a 2px bordered surface that turns blue on `:focus-within`; toggles such as Deep Research take a blue border and 10-12% blue fill when pressed.

### Tabs (`tn-tabs`)
Row with a 1px bottom rule and 24px gaps. Tabs are 14px/600 secondary ink; selected is full ink with a 4px action-blue bottom bar.

### Navigation (signage strip)
Wordmark "Friday" (800, 22px, 125% width). Two labelled groups, Work (Chat, Today, Agents, Data Sources) and System (Overview, Logs, Settings); Walkthrough sits in the strip footer. Three tiers of ink: group labels are 11px/700 uppercase with 0.12em tracking in `--strip-faint` (#8a8a8a, 5.5:1) and a hairline running to the strip edge, so they read as dividers; rows are 34px, 15px/500 in `--strip-item` (#d4d4d4); the current page is white, 700, on a lifted `--strip-current` fill with a 4px white bar on the strip edge (`aria-current="page"`). Groups are 28px apart. No letter bullets: a bullet names a line, and pages are not lines. Focus outline is white and inset. Conversations are rows with a transparent 4px top border that turns white when active; row actions use `tn-reveal` (hidden until hover or focus, always shown on touch).

### Model pill
36px, 2px ink border, 2px corners: a 12px `Station` in the model's line colour, the model id in mono, the engine name in secondary ink, and a `Kbd` hint for Command-K. Station state reflects the app: failed (backend offline), unavailable (no model or loading), current (streaming), open otherwise. It opens the model picker.

### Route strip (signature component)
`RouteStrip` renders an ordered list of stations joined by 5px segments. Stations come only from recorded data: This device, engine, each tool call, search traces for Deep Research, and the model with its latency. Each station is a focusable button with a full spoken summary as its `aria-label`; hovering or focusing it reveals a figures popover (`tn-route-pop`: 4px ink rule bar, 1px border, mono definition list). The last station of a streaming reply is filled and the list is `aria-busy`. Segments draw left to right in 160ms with a 60ms stagger; with reduced motion they appear complete. Labels are 12px, truncated at 200px; tool and model labels are mono.

### Line map
`LineMap` is the vertical form: stations on a 5px rail with a label at the left and a mono right-aligned status (for example `running`, `ok · 0.6s`, an error code in red). Used for engines in the System panel and for providers and engines in Settings.

### Page chrome
- **PageHeader:** title (28px/700, expanded), optional mono meta line for data, optional one-sentence description in body type, actions at the right. No bottom rule.
- **Page frame** (`tn-page`, `tn-page-inner`): every page starts at the same left edge (20px, 40px from md). Measure by content: 1200px wide data, 960px forms (`data-measure="form"`), 800px reading.
- **Empty state** (`tn-empty`): the unfinished route (device, server, dashed rest), one sentence on what fills the page, one action. Never a box of mono placeholder text.
- **SectionHeading:** a 1px rule over a 12px uppercase label in secondary ink, with optional actions right-aligned in normal case. The 4px bar is kept for raised objects only.
- **Tables** (`tn-table`): 14px, 2px ink rule under uppercase 12px headers, 1px rules between rows, no zebra, no side padding on the first column.
- **Chips** (`tn-chip`): 22px high, 1px border, 12px secondary text. **Kbd:** 18px, 1px border, mono 11px.
- **Panels** (`tn-panel`): surface fill, 1px border, 2px corners. The legacy `studio-card`, `hw-panel` and `hud-panel` aliases render the same flat panel.
- **Dialogs** (`tn-dialog`): surface, 1px border, 4px ink top bar. **Toasts:** same 4px top bar; red for errors; no shadow.

### Messages
User turns are solid blocks (`--user-block-bg`, white text, max 560px or 90%). Assistant replies open with their route strip, then prose, with code in a hairline-bordered mono block. Citations from Deep Research are small mono blue chips that fill blue on hover.

### Motion
- **Duration and easing:** 120ms ease-out for colour, border and background changes; 160ms for the station fill and the destination arrow (a 3px translate on x); 200ms for strip width; 400ms opacity bump for synced data. No bounce, no scale on hover, no layout shift on state change.
- **Reduced motion:** all animation and transition durations collapse to 0.01ms and route segments render complete.

## Page Patterns

All eight pages sit in the same shell and reuse the same primitives.

- **Chat:** messages, route strip per reply, composer with Deep Research, Mic and Send (primary blue, bottom right). Empty chat sits just above the composer: expanded greeting, four starter prompts that fill the composer (nothing sends until Send), a quiet "Go to" line. System panel at the right.
- **Today:** the capture bar leads (60px, 17px input). Under it the date line: the next 14 days on one 5px ink rail, each open dated item a station on its day, today filled, overdue items gathered at a red stop before today. Tracked items (sorted soonest first, due date in a mono column) beside a 320px column of Learned rules, Reminders and Planned.
- **Agents:** each agent is a line; scheduled and past runs are stations (`Station` and `RouteStrip`); `PageHeader`, section headings and a tabbed detail view.
- **Data Sources:** connectors as stations on the data line with sync status text, in tabs, 880px column.
- **Overview:** cost as lines: one rail per route (this device in green, each cloud model in orange), length proportional to its price, figures in mono. Energy beside it, Traces below. Offline or no traffic shows one empty state.
- **Logs:** `PageHeader` and a full-height log table whose header row is always visible; the empty state is a row in it.
- **Settings:** a sticky section index at the left (from lg) marks the section in view with a 4px ink bar; `#connection`-style hashes land on their section. `LineMap` lists for engines and providers.
- **Walkthrough (Get Started):** 960px column of numbered section headings and tables, using the same rules and bullets.
- **Setup flows, model picker, command palette:** dialogs with a 4px top bar; the model picker groups models by line (Installed on green, Cloud on orange), each model a station with service state; the keyboard-selected row gets a 2px blue inset outline.

## Do's and Don'ts

### Do:
- **Do** colour only by engine family: local `#00933c`, cloud orange, tools yellow, data `#996633`; read colours through `var(--line-*)`, not literals.
- **Do** build route strips from real telemetry and tool-call data only. No invented stations.
- **Do** show status as mono words: `running`, `ok · 0.6s`, an error code in `var(--fail)`.
- **Do** raise objects with a 4px rule bar on top and a 1px border.
- **Do** keep corners at 2px, and use circles only for stations and bullets.
- **Do** use `PageHeader`, `SectionHeading`, `LineMap`, `RouteStrip`, `Station`, `LineBullet`, `StatusText` and `Kbd` from `components/transit` before writing new markup.
- **Do** give every focusable thing the 2px action-blue outline with 2px offset (white and inset inside the strip).
- **Do** set ids, model names and numbers in mono with tabular numerals.
- **Do** verify both themes separately for contrast.

### Don't:
- **Don't** use gradients, emoji, glass, blur, glow or box shadows.
- **Don't** put a line colour on navigation, headings or decoration, or show a family the data does not contain.
- **Don't** make coloured status pills or badges. Use `StatusText`.
- **Don't** round cards, buttons or inputs beyond 2px.
- **Don't** use red for anything but failure.
- **Don't** scale on hover, bounce, or animate layout. Restyle in place.
- **Don't** invert the light theme to make the dark one, or the reverse.
- **Don't** add a second blue or a green "success" colour.

</details>
