# Open Newsroom: Design Direction

The UI should feel like a calm, Apple-style editor's desk: soft rounded surfaces, pill controls, generous spacing, and motion that explains what the agents are doing. This brief is written for the agents that will build the frontend.

## Design principles

1. **Calm by default.** The newsroom works in the background. The UI shows only what needs a decision: stories to approve, pitches to pick, corrections to confirm.
2. **Content first.** Article text is the hero. Chrome recedes: translucent bars, quiet borders, no heavy panels.
3. **Agents are visible but quiet.** Agent work shows as small live status pills and an expandable activity trace, never a wall of logs.
4. **Every claim is inspectable.** Hovering or tapping a sentence reveals its sources and verification verdict.
5. **Fluid, purposeful motion.** Spring animations for opening, sheets that slide up, and shared-element transitions from a card to the full story. Motion always respects reduced-motion settings.

## Visual language

| Element | Direction |
| --- | --- |
| Typography | System font stack (SF Pro on Apple devices, Inter as fallback) for the interface; a serif for headlines and article text (`docs/ui-style-guide.md` §10). Large, bold titles; generous line height (1.5 to 1.6) |
| Corners | 12 to 16px on cards, 20 to 28px on sheets and modals, fully rounded pills for buttons, tabs and status chips |
| Surfaces | Light theme only (owner, 2026-11-28; `docs/ui-style-guide.md`). Frosted translucent toolbars and sidebars (backdrop blur), solid cards on top |
| Colour | Mostly neutral greys. One accent colour per publication (user-configurable). Status colours: green verified, amber needs review, red blocked |
| Spacing | 8-point grid; wide margins around article text (max width about 680px) |
| Icons | SF Symbols style: Lucide icons at a light stroke weight |
| Depth | Soft, large-radius shadows only on floating elements (sheets, popovers, the command bar) |
| Motion | Spring-based (Framer Motion / Motion). Short durations, no bounces on data |

## Key screens

**1. Today (home).** An editorial front page: a serif masthead, then Needs you, Writing now and Up next, with a right rail for developing packages and today's published stories, beside a glass sidebar of beats. Superseded in detail by `docs/ui-style-guide.md` §10 and `docs/design-refs/today.png`.

**2. Approval queue.** Split view: list of drafts on the left, the article on the right in reading layout. Verification shows as quiet underlines on claims (green, amber, red). A bottom action bar holds Approve, Edit, Send back and Reject.

**3. Story editor.** A distraction-free writing surface (see Editors below). A right-hand inspector slides in with tabs as pills: Sources, Claims, Media, Package, Publishing.

**4. Assign ("research this topic").** A Spotlight-style command bar (Cmd+K) where you type a topic. Results come back as a pitch card: findings, suggested angles as selectable pills, and source strength. Pick an angle to start writing.

**5. Packages.** A lead story card at the top with sidebars as smaller connected cards beneath it, plus a live timeline of updates for developing stories.

**6. Sections and settings.** Sidebar list of desks (Sports, Politics, Local) like Apple Mail mailboxes. Each desk's settings use grouped, rounded settings lists like iOS Settings: quota, approval mode, editorial line, sources.

**7. Agent activity.** A collapsible trace for each story: Scout, Desk, Research, Write, Verify, each step a row with a status dot and duration, expandable to see searches and sources.

## Editors

The story editor is the most important component. Recommended: **Tiptap** (core is MIT and free; the paid cloud is optional and not needed).

| Editor | Licence | Why consider it | Watch out for |
| --- | --- | --- | --- |
| [Tiptap](https://tiptap.dev/product/editor) | MIT core | Headless (we own the look), ProseMirror-based, great extension model for claim marks, embeds and AI actions | Collaboration and AI cloud extensions are paid; build our own |
| [Novel](https://novel.sh) | Apache-2.0 | Notion-style editor on Tiptap with AI autocomplete built in | Opinionated look; fewer releases |
| [Lexical](https://lexical.dev) | MIT | Fast, React-first, community-run with Meta engineers | More custom work for menus and UI |
| [BlockNote](https://www.blocknotejs.org) | MPL-2.0 core | Block-based Notion feel out of the box | AI and export packages are GPL-3.0 or paid; avoid those |
| [Plate](https://platejs.org) | MIT | Native shadcn/ui integration | Built on Slate, heavier |

**Editor features we need:** markdown in and out (the story's row is the source of truth, and markdown its format: ADR 0033), custom marks for verified claims, slash commands, embed nodes (X, YouTube via oEmbed), image nodes with caption and credit, inline AI rewrite of a selection with tone controls, and track-changes style diffs when an agent revises.

## Component libraries (all free)

| Library | Use it for | Licence |
| --- | --- | --- |
| [shadcn/ui](https://ui.shadcn.com) | Base components we own and restyle (buttons, sheets, dialogs, tabs) | MIT |
| [Radix UI](https://www.radix-ui.com) | Accessible primitives under shadcn | MIT |
| [AI Elements (Vercel)](https://ai-sdk.dev/elements) | Agent UI: message, reasoning, tool call, sources, inline citation | Apache-2.0 |
| [prompt-kit](https://www.prompt-kit.com) | Prompt input, streaming output, loaders | MIT |
| [assistant-ui](https://www.assistant-ui.com) | Chat primitives, inline citations, tool fallbacks | MIT |
| [TUFFUI](https://tuffui.com) | Agent approvals, traces, tone pad for AI rewrites | MIT |
| [Kokonut UI](https://kokonutui.com) | Polished cards, inputs and AI chat pieces | MIT |
| [Motion](https://motion.dev) | Spring animations and shared-element transitions | MIT |
| [Lucide](https://lucide.dev) | Icons | ISC |

**Rule for builders:** install components with the shadcn CLI so the code lives in our repo, then restyle to this brief. Don't add a second component system.

## Visual references

- Apple Human Interface Guidelines (free): layout, materials, typography and motion.
- Apple News and Mail on macOS for the sidebar + list + reader layout.
- iOS Settings for grouped rounded settings lists.
- Linear and Arc for calm, keyboard-first productivity tools with pill controls.

## Instructions for build agents

- Use design tokens (CSS variables) for every colour, radius, shadow and spacing value; no hard-coded values.
- Light theme only (owner, 2026-11-28).
- Accessibility is required: keyboard navigation everywhere, visible focus rings, WCAG AA contrast, reduced-motion support.
- Every screen must handle empty, loading (skeletons, not spinners) and error states.
- Prefer one strong accent per screen; status colours only carry meaning.
- Check each screen against this brief with screenshots before calling it done.
