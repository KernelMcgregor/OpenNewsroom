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
:root, .dark {
  --pane-accent: var(--primary);
  --pane-accent-foreground: var(--primary-foreground);
}
```
Default `--primary` is Apple system blue: `#007aff` in light mode, `#0a84ff` in dark. Set `--pane-accent-text` to match.

**Status colours** carry meaning only. Never use them for decoration.

| Meaning | Token | Light | Dark |
| --- | --- | --- | --- |
| Verified / pass | `--status-verified` | `#34c759` | `#30d158` |
| Needs review | `--status-review` | `#ff9500` | `#ff9f0a` |
| Blocked / error | `--status-blocked` (also `--pane-destructive`) | `#ff3b30` | `#ff453a` |
| Agent working | `--status-active` | `var(--primary)` | `var(--primary)` |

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

In dark mode, use near-black (`#0b0b0f`) with the same soft field.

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
| Shell | Pane `Sidebar` (regular) with section desks; top toolbar (regular); floating live-status pill (`Badge` on thin): "3 agents researching · next sweep 14:00" | Main content area |
| Today | Section filter as `Tabs` / `Toggle Group` pills | Story pitch cards (solid, 16px radius) with section badge, sourcing meter, Approve / Skip pill `Button`s |
| Approval queue | Bottom action bar (thick): Approve (prominent accent), Edit, Send back, Reject (destructive tinted) | Draft list (left) and article reader (right); claim underlines in status colours |
| Story editor | Floating format toolbar (thin pill); inspector as Pane `Sheet` with `Tabs`: Sources, Claims, Media, Package, Publishing | Tiptap editing surface, article type scale |
| Assign | Pane `Command` (Cmd+K, thick) for "research this topic"; pitch result card (thick); angles as `Toggle Group` pills | — |
| Packages | Live-update timeline header (regular) | Lead story card plus connected sidebar cards |
| Settings | Section header toolbar | iOS-style inset grouped lists (solid rows, 12px radius groups) using Pane `Switch`, `Select`, `Slider`, `Input` |
| Agent activity | Status `Badge`s | `Accordion` rows per step with status dot, duration, `Progress` |
| Notifications | Pane `Sonner` toasts | — |

## 8. Prove it before building screens

Before any product screen, build `/styleguide` in `apps/web`: a kitchen-sink page showing every installed Pane component in all three variants, the token tables above as swatches, the type scale, the backdrop layer and one solid article panel. It must render in light and reduced-transparency modes (light only: see the top of this file).

Take Playwright screenshots of `/styleguide` in all three modes and stop for the owner's approval. Screens are built only after the style guide page is approved, and each screen PR includes light screenshots compared against this file.

## 9. Don'ts

- Don't install a second component library or copy components from other glass kits.
- Don't hard-code colours, blur or radius, or use arbitrary Tailwind values for them.
- Don't put glass behind or under body text.
- Don't use status colours, gradients or glow for decoration.
- Don't use spinners for loading. Use skeletons.
- Don't ship a screen without empty, loading, error and populated states.
