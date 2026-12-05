# UI style guide: Pane (liquid glass)

The binding visual rules for `apps/web` and `packages/ui`. Read this together with `docs/design.md`. **Where they differ, this file wins**: it replaces design.md's component-library choice with Pane.

Pane: https://pane.theui.company (MIT, source at github.com/denizisikzero/pane). Every docs page has a Markdown version: append `.md` to the URL (for example `https://pane.theui.company/docs/theming.md`). Read those instead of guessing an API.

## 1. The one-sentence rule

**Light theme only** (owner decision, 2026-11-28). The desk has no dark theme. Ignore the dark-mode values below, and screenshot light and reduced-transparency modes only.

**Glass is for chrome, solid is for content.** Toolbars, sidebars, pills, menus, sheets and floating controls are glass. Anything people read or edit at length (articles, the editor, tables, long lists) sits on a solid surface.

## 2. Setup (do once, in this order)

Requirements: React 19 and Tailwind CSS v4. Pane uses `ref` as a normal prop and Tailwind v4's CSS-first config.

1. If `apps/web` has no `components.json`, run `npx shadcn@latest init`.
2. Pin the registry in `components.json`:
   ```json
   { "registries": { "@pane": "https://pane.theui.company/r/{name}.json" } }
   ```
3. Apply the look chosen in the Pane playground (https://pane.theui.company/playground). The playground generates a command like `npx shadcn@latest add @pane/styles/<look>`. **Use the exact command the project owner gives you.** Don't invent a look name.
4. Add components with `npx shadcn@latest add @pane/<name>`. The first one also installs the `Pane` primitive, the glass engine (`lib/glass/`) and the `--pane-*` variables in `globals.css`.
5. Connect the shadcn MCP server so you can browse and read Pane components: `npx shadcn@latest mcp init --client claude`, restart, then check with `/mcp`.

**One component system.** Pane installs into `components/ui/` using shadcn's file names (button, dialog, and so on). For any component Pane provides, use Pane's version and never install the shadcn equivalent on top. Use plain shadcn/ui only for what Pane lacks (Table, Calendar, Skeleton, Breadcrumb, Resizable), and style those with the tokens below.

Pane components available: Pane, Text, Button, Card, Badge, Input, Switch, Tabs, Tooltip, Dialog, Sheet, Popover, Dropdown Menu, Select, Slider, Toggle Group, Sidebar, Sonner, Command, Navigation Menu, Alert, Avatar, Accordion, Checkbox, Radio Group, Textarea, Progress.

## 3. Tokens

Never hard-code a colour, radius, blur or shadow. Use shadcn's theme variables plus Pane's `--pane-*` variables. Set our overrides in `globals.css` after Pane's block.

**Accent.** Point Pane's accent at the theme, so each publication's accent colour (a user setting) flows everywhere:
```css
:root {
  --pane-accent: var(--primary);
  --pane-accent-foreground: var(--primary-foreground);
}
```
Default `--primary` is Apple system blue, `#007aff`. Set `--pane-accent-text` to `#0066cc` so accent text passes AA.

**Status colours** carry meaning only. Never use them for decoration.

| Meaning | Token | Fill | As text (`-text`, AA on white) |
| --- | --- | --- | --- |
| Verified / pass | `--status-verified` | `#34c759` | `#248a3d` |
| Needs review | `--status-review` | `#ff9500` | `#b25000` |
| Blocked / error | `--status-blocked` (also `--pane-destructive`) | `#ff3b30` | `#d70015` |
| Agent working | `--status-active` | `var(--primary)` | `--pane-accent-text` |

Fills are for dots and bars; any status-coloured text uses the `-text` variant.

**Glass weight.** Pane has three variants. Use them consistently:

| Variant | Use for |
| --- | --- |
| `thin` | Floating pills, status chips, small icon buttons over content |
| `regular` | Sidebar, toolbars, tabs, segmented controls, popovers, menus |
| `thick` | Bottom action bars, the command bar, pitch cards, anything holding several controls |
| Overlay (Dialog, Sheet) | Pane's overlay material, automatic |

Keep Pane's default blur, tint, rim and refraction values unless the owner approves a change. To tune one section, scope the CSS variables to that element or wrap it in `GlassConfigProvider`. Never edit `lib/glass/config.ts` globally.

**Type.** `font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", Inter, system-ui, sans-serif;`

| Role | Size / line height | Weight |
| --- | --- | --- |
| Large title (page) | 34 / 41 | 700 |
| Title | 22 / 28 | 700 |
| Headline (card title) | 17 / 22 | 600 |
| Body (UI) | 15 / 20 | 400 |
| Article body (reader + editor) | 18 / 29 | 400 |
| Footnote / meta | 13 / 18 | 400 |
| Caption | 12 / 16 | 500 |

Article text column: max width 680px.

**Space and shape.** 8-point grid (4 allowed inside controls). Leave `--pane-radius-scale` at 1. Solid content cards use 16px radius; solid page panels use 20px. Shadows only on floating elements; Pane handles glass shadows itself.

## 4. Glass needs something behind it

Liquid glass on a flat white page looks like nothing. The app shell has one backdrop layer: a very soft, low-contrast gradient field in neutral greys with a hint of the accent at 6 to 10% opacity, fixed behind the sidebar and toolbars. It must never sit behind article text. Content panels float on it as solid surfaces.

## 5. Rules for glass

- No glass on glass. Pane flattens nested glass to a tint anyway, so design for one layer.
- At most one `thick` surface per screen, plus the sidebar and toolbars. More reads as busy and costs GPU.
- Text on glass must pass WCAG AA in both themes, over the busiest backdrop it can sit on. Check with screenshots, not by eye.
- Never put long text, form-heavy layouts or tables on glass.
- Refraction is a bonus. Pane picks a quality tier per browser (`full` / `reduced` / `none`): Safari and Firefox get CSS glass without refraction unless inside a `GlassScene`, and reduced-transparency users get a flat tint. Every screen must look right at the `none` tier. Test it.
- Don't add a `GlassScene` (WebGPU lens) unless the owner asks. It only refracts its own source, not the page.

## 6. Motion

- Use Pane's built-in springs for press, hover and drag. Don't add competing animation libraries for controls.
- Page and sheet transitions: Motion (`motion.dev`) springs, 200 to 350ms feel, no bounce on data.
- Shared-element transition from a story card to the full story is the one signature animation. Keep the rest quiet.
- **Reduced motion:** Pane's docs don't promise reduced-motion handling, so we do it. When `prefers-reduced-motion` is set, replace springs and shared-element transitions with instant changes or a 150ms fade, using `GlassConfigProvider` and Motion's `useReducedMotion`.

## 7. Screen recipes

| Screen | Glass | Solid |
| --- | --- | --- |
| Shell | Pane `Sidebar` (regular), full height, flush left: Today, Packages, Published; a **Beats** group (colour dot + waiting count per beat, "Add a beat"); agent status block pinned at the bottom ("3 agents working · next sweep 2:00 PM"), and under it a Settings link (gear icon) in the sidebar footer (owner decision, 2026-11-28; ADR 0037). Floating "Research a topic…" bar (regular, ⌘K; §10) | Main content area, a white page (§10) |
| Today | The shell's glass only (§10) | The editorial front page in §10: masthead, then Needs you → Writing now → Up next, right rail Developing + Done today. No cards |
| Approval queue | Bottom action bar (thick): Approve (prominent accent), Edit, Send back, Reject (destructive tinted) | Draft list (left) and article reader (right); claim underlines in status colours |
| Story editor | Floating format toolbar (thin pill); inspector as Pane `Sheet` with `Tabs`: Sources, Claims, Media, Package, Publishing | Tiptap editing surface, article type scale |
| Assign | Pane `Command` (Cmd+K, thick) for "research this topic"; pitch result card (thick); angles as `Toggle Group` pills | — |
| Packages | Live-update timeline header (regular) | Lead story card plus connected sidebar cards |
| Settings | The shell's glass only; Pane `Input` and `Radio Group` for the controls | The editorial page of §10 (owner decision, 2026-11-28; ADR 0037): masthead, one ruled section per group (Model, Sources, Publishing), a hairline row per setting with its label, one line of help and its control, one Save per section. Replaces the earlier inset grouped lists |
| Agent activity | Status `Badge`s | `Accordion` rows per step with status dot, duration, `Progress` |
| Notifications | Pane `Sonner` toasts | — |

## 8. Prove it before building screens

Before any product screen, build `/styleguide` in `apps/web`: a kitchen-sink page showing every installed Pane component in all three variants, the token tables above as swatches, the type scale, the backdrop layer and one solid article panel. It must render in light and reduced-transparency modes (light only: see the top of this file).

Take Playwright screenshots of `/styleguide` in all three modes and stop for the owner's approval. Screens are built only after the style guide page is approved, and each screen PR includes light screenshots compared against this file.

Done and approved (2026-11-28). The page was then removed at the owner's request (2026-11-28): it showed demo data in the real app. This file and the screen screenshots are the reference now.

## 9. Don'ts

- Don't install a second component library or copy components from other glass kits.
- Don't hard-code colours, blur or radius, or use arbitrary Tailwind values for them.
- Don't put glass behind or under body text.
- Don't use status colours, gradients or glow for decoration.
- Don't use spinners for loading. Use skeletons.
- Don't ship a screen without empty, loading, error and populated states.

## 10. Editorial theme: the Today screen and desk lists

The desk's home screen looks like a newspaper front page in an Apple app: newspaper structure and serif headlines on a white page, glass only for the app chrome. Reference: `docs/design-refs/today.png` and `docs/design-refs/today-mockup.html` (all data fictional). Match it; where it and this section disagree, this section wins.

**Scope.** This section governs the Today screen and the beat-filtered views of it (the same page for one beat), and the desk's other editorial pages that §7 points here (Published, Add a beat, Settings). It extends §3; it does not replace it. Other screens keep their §7 recipes, with one change: the article reader and the story editor set the headline, dek and body in the serif family at the §3 sizes (Article body 18/29).

**Glass on Today.** The sidebar and the floating research bar only. The main content is a white page with no cards and no drop shadows. The research bar uses `regular` glass with the thick tint (`--pane-tint-thick`) so list text passing under it reads as blur, the page keeps 140px bottom padding so the last row scrolls clear of it, and it is hidden on any screen that has its own bottom action bar (§5: one thick surface).

**Tokens to add** to `globals.css`, after Pane's block, next to the §3 overrides:

| Token | Light value | Use |
| --- | --- | --- |
| `--font-masthead` | `var(--font-blackletter)` (UnifrakturMaguntia, OFL, self-hosted), then Old English Text MT | The Open Newsroom wordmark in the sidebar only, like a newspaper nameplate. Never for headlines or text |
| `--font-serif` | `ui-serif, "New York", var(--font-source-serif), Georgia, serif` | Every serif role below. Source Serif 4 (OFL) is self-hosted: its woff2 files and OFL licence are committed under `apps/web/src/fonts/` and loaded with `next/font/local` as `--font-source-serif`, so builds never fetch from Google. Without it the stack still falls back to `ui-serif` and Georgia |
| `--rule-strong` | `var(--foreground)` | Masthead double rule, section rules |
| `--rule-hairline` | `rgba(0, 0, 0, 0.12)` | Row dividers |
| `--beat-1` … `--beat-5` | `#af52de`, `#5856d6`, `#30b0c7`, `#a2845e`, `#8e8e93` | Beat identity dots. Chosen to stay clear of the four status hues |

**Type.**

| Role | Family | Size / line height | Weight | Notes |
| --- | --- | --- | --- | --- |
| Masthead ("Today's lineup") | serif | 52 / 56 | 700 | letter-spacing −0.02em |
| Lead story headline | serif | 34 / 40 | 700 | letter-spacing −0.015em |
| Story title in a main-column row | serif | 19 / 25 | 600 | |
| Story title in the right rail | serif | 17 / 23 | 600 | |
| Package title in the rail | serif | 22 / 28 | 700 | |
| Dek (summary under the lead headline) | serif | 18 / 27 | 400 | secondary text colour |
| Section label ("NEEDS YOU") | sans | 12 / 16 | 700 | uppercase, letter-spacing 0.1em |
| Kicker ("CITY HALL · BREAKING") | sans | 11 / 14 | 600 | uppercase, letter-spacing 0.06em, secondary colour |
| Meta, counts, stage text | sans | 12–13 | 400 | secondary colour |

The serif is for headlines, titles and article text only. Controls, labels, kickers and meta stay in the §3 sans stack.

**Structure.**
- Masthead: kicker (date · beat or "All beats"), serif title, the daily-count bar on the right, closed by a 3px double rule in `--rule-strong`.
- Each section opens with a 2px `--rule-strong` rule, then the section label and a count in secondary text.
- Rows are separated by 0.5px `--rule-hairline` lines. No other borders.
- Content max width 1080px with 40px side padding; a 12-column grid with a 40px gutter; main column spans 8, right rail spans 4.

**Sections, in this order.** An empty section shows one quiet line ("Nothing needs you right now."); it never disappears, except where the note on data below says to hide it.

| Section | Holds (spec statuses) | Label colour | Row shows | Actions |
| --- | --- | --- | --- | --- |
| Needs you | `queued` stories, blocked ones included; then what needs the owner that isn't a story (`GET /api/desk/needs`: a database whose structure changed, or a correction or follow-up the nightly re-check suggests for a published story, ADR 0072; or a follow-up lead memory found, ADR 0079) | `--status-review-text` | The first story as the lead (kicker, serif headline, dek); the rest as rows with a one-line reason; a non-story need after the stories as a row: orange-dot kicker ("Database · since …" or "Published story · since …"; a lead names its beat first: "City Hall · Changed · since …" or "City Hall · Answered · since …"), serif title ("Schema changed: hall", "Correction suggested: <headline>"; a lead's what we said, or its open question), a one-line detail (a lead's "Now: …" or "Answered: …", plain text) | Review opens the story. Approve appears only on a story with no failing or doubtful check; otherwise the row offers Review only. A non-story need offers Review only, to where it's settled; a lead also offers Done and Dismiss on the row (dismissing an answer reopens its question), and one with no story to open has no Review |
| Writing now | `planned` (shown "Researching"), `researched` ("Drafting"), `drafted` and `verified` ("Checking"; `verified` is the brief step before `queued`) | primary text | Kicker, serif title, the stage word on the right | None |
| Up next | Pitches | primary text | Kicker with where it came from, serif title, one line of angle or sourcing | Write it, Skip; rows can be reordered |
| Rail: Developing | Open packages | primary text | Package title, then a vertical timeline of its stories with role and status | The whole item opens the package |
| Rail: Done today | Today's `approved` stories (blue dot, "Approved · not yet published") and `published` stories (green dot, time · channels) | `--status-verified-text` | Status line, serif title | The whole item opens the story |

**Data comes first.** Build a section only from what the desk API serves (ADR 0031). Today that is the queue (`queued`), published stories, approve/reject, the beats list and the needs that aren't stories (`/api/desk/needs`: schema changes, the re-check's suggestions and memory's leads). Until the API serves them, **hide** Writing now, Up next, Developing and "Add a beat", and never show invented progress numbers (searches, posts, claims checked). Adding the data is a schema and API change first (`packages/schema`), in its own PR.

**Trust rules on this screen.**
- Approving from Today follows the queue's rules: a story with any failing or doubtful check can't be approved here; Review opens it, where the override confirmation (`despite_problems`) lives.
- A blocked story's action opens it on the failed check so a person can choose the stored evidence or reject it. Nothing on this screen writes, rewrites or "fixes" a quote.

**Status.** The dot in the kicker carries status (orange needs review, red blocked, green published). Stage and reason are short plain words in secondary or status-tinted text. No badges on top of a dot.

**Daily count bar.** It shows the engine's own count from `max_stories_per_day` (spec): today's (UTC) queued, approved and published stories, blocked ones included, against the cap. Segments: green published, blue approved and not yet published, orange waiting, red blocked, grey remaining, with a key under it and "4 of 10 today" above. On "All beats", sum each beat's count and cap. It is not a writing-progress bar.

**Sidebar beats.** "Beat" is the UI name for a section (desk) in the spec. Each beat shows a colour dot from `--beat-1` to `--beat-5`, assigned by the beat's position in the beats list (wrapping after five), its name, and a count of its `queued` stories. Selecting a beat shows this page filtered to it.

**Copy.** Labels, not sentences: "Needs you", "Writing now", "Up next", "Review", "Write it". No explanatory legends beyond the count bar's key.

