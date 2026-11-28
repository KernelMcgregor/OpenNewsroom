# Design references

Visual targets for `apps/web`. They are pictures and throwaway markup, not code to copy into the app: rebuild them with Pane components and the tokens in `docs/ui-style-guide.md`. The rules live in the style guide (§10, Editorial theme); these files show what those rules look like together.

| File | What it is |
| --- | --- |
| `today.png` | The desk's home screen ("Today") at 1440px wide: glass beats sidebar, newspaper masthead, Needs you / Writing now / Up next, right rail with Developing and Done today, floating research bar. |
| `today-mockup.html` | The same screen as one static HTML file. Open it in a browser to inspect exact sizes, spacing and colours. |

Notes:
- All names, stories and numbers are fictional (the city-hall example beat).
- The PNG was rendered without the web fonts, so its serif is a fallback. Use the serif stack in §10 (`ui-serif`, then Source Serif 4).
- The mockup's glass is plain CSS blur. In the app, the sidebar and research bar are Pane components.
- The HTML file makes no network requests; its serif is whatever `ui-serif` or Georgia resolves to on your machine.
- It shows the full target, including Writing now, Up next and Developing with sample progress text. §10 says to hide those sections until the desk API serves their data, and never to show invented numbers.
