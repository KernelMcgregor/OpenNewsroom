<div align="center" id="top">

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/wordmark-dark.svg">
    <img src="docs/images/wordmark-light.svg" alt="Open Newsroom" width="520">
  </picture>
</h1>

**A newsroom that remembers and fact-checks itself.**

Open-source, self-hosted AI agents that cover any beat: they find the news, research it, write it and check it.

[![CI](https://github.com/KernelMcgregor/OpenNewsroom/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/KernelMcgregor/OpenNewsroom/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Next.js](https://img.shields.io/badge/Next.js-black.svg?logo=nextdotjs&logoColor=white)](https://nextjs.org/)
[![GitHub stars](https://img.shields.io/github/stars/KernelMcgregor/OpenNewsroom?style=social)](https://github.com/KernelMcgregor/OpenNewsroom/stargazers)

[Why](#why-open-newsroom) · [Features](#features) · [How it works](#how-it-works) · [Getting started](#getting-started) · [Using the desk](#using-the-desk) · [Docs](#documentation)

</div>

![A story on the desk: each checked sentence is underlined by verdict, with its claims and sources beside it and Approve and Reject below](docs/images/desk-story.png)

Open Newsroom runs a full newsroom on your own machine. Pick a beat, such as a sports league, a city council or an industry. On a schedule, its agents watch X, news feeds and the web, decide what is worth covering, research it, and write the story. A separate verifier then checks the claims and quotes before the story reaches your desk. Approve it, and it goes to your site, X or any webhook.

## Why Open Newsroom?

Plenty of tools can turn a prompt into an article. The hard part is an article you can publish.

- **Models make things up.** They invent quotes and get numbers wrong. Open Newsroom checks claims and quotes against stored sources and your own data.
- **Models go out of date.** Records, titles and scores change. Open Newsroom reads them from your data, not from what a model remembers.
- **Agents forget.** Most start from zero every time and cover the same story twice. Open Newsroom remembers its past coverage and writes the follow-up.
- **More isn't better.** Open Newsroom aims for a few well-sourced stories a day, not a flood of rewrites.

## Features

- **Always-on coverage.** Agents sweep your sources on a schedule, with a fast lane for breaking news and quiet hours when you want them.
- **Claim checking.** Each claim gets a verdict and a link to what supports it. A story that fails goes back to the writer, and is blocked if it still fails.
- **Exact quotes.** Every quote in an agent's story must match a stored source word for word.
- **Your database as a source.** Connect SQLite or Postgres, read-only. Agents research from it and check claims against it, and you can see each query and its rows.
- **Newsroom memory.** Stories, research, sources and facts are kept with their dates and can be searched. You get a lead when new evidence changes something you published.
- **Any topic.** Describe a beat in your own words and answer a few questions. Beats can be exported and shared as a folder.
- **Your voice and angle.** Start from a preset voice or build one from your own writing samples, and set an editorial line for each beat.
- **A real editor's desk.** Review, approve and reject stories in the browser, or take the research and write the story yourself.
- **Hands-off when you want it.** Let stories that pass every check publish on their own, one beat at a time.
- **Spending limits.** Set daily caps on stories, X reads, web searches and model costs.

## How it works

Each story moves through a line of agents, and the verifier works separately from the writer.

```mermaid
flowchart LR
    S["<b>Scout</b><br/>X, feeds, web"] --> D["<b>Desk editor</b><br/>picks the story"]
    D --> R["<b>Research</b><br/>sources, outline"]
    R --> W["<b>Writer</b><br/>draft and edit"]
    W --> V{"<b>Verifier</b><br/>claims and quotes"}
    V -- "fix" --> W
    V --> Q["<b>You</b><br/>approve or reject"]
    Q --> P["<b>Publish</b><br/>site, X, webhook"]
    M[("Newsroom memory")] <--> D
    M <--> R
    M <--> V
    DB[("Your data")] --> R
    DB --> V
```

1. **Scout** reads your watchlist, feeds and web searches, and groups what it finds into possible stories.
2. **Desk editor** picks the ones worth covering, and uses memory to skip repeats and spot follow-ups.
3. **Research** looks for a second source, builds an outline, and asks your data and memory for what's missing.
4. **Writer** drafts the story from that research in your beat's voice, and a separate editing pass flags weak sentences.
5. **Verifier** checks the claims and quotes without seeing the writer's reasoning.
6. **You** approve the story, and it goes out to your channels.

## Getting started

### Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Node.js](https://nodejs.org/) 22 or newer
- [pnpm](https://pnpm.io/installation)
- [Claude Code](https://code.claude.com/docs/en/setup), logged in (or [another model provider](#models))

Docker isn't required.

### Installation

1. Clone the repo:

   ```bash
   git clone https://github.com/KernelMcgregor/OpenNewsroom.git
   cd OpenNewsroom
   ```

2. Install it:

   ```bash
   uv sync
   ```

3. Start the desk, which opens in your browser:

   ```bash
   uv run newsroom desk
   ```

## Using the desk

The desk is where you run the newsroom. It's a web app on your own machine, laid out like a front page. `uv run newsroom desk` opens it at `http://localhost:3210`, and the sidebar takes you to everything below.

### 1. Set up your model and keys

Open **Settings** at the bottom of the sidebar. Choose Claude Code or an API key, then press **Test connection**. Add your X and web search keys here too, along with where to publish. Saved keys are never shown in full again.

![Settings: model access with a connection test, then keys for X and web search](docs/images/desk-settings.png)

### 2. Add a beat

Press **Add a beat** and describe what you want covered in your own words. Then:

1. Answer a few short questions. **What I understand** fills in beside them as you go.
2. Mark example stories **Cover it**, **Maybe** or **Skip** to show it what you'd run.
3. Check the summary, change any line that's wrong, and confirm.
4. If you like, connect a database and import your past coverage.

![Adding a beat: example stories to cover or skip, beside what the newsroom has understood so far](apps/web/screenshots/probe-react.png)

### 3. Start it

In a second terminal, start the beat. It keeps running on its schedule until you press Ctrl-C.

```bash
uv run newsroom beat list          # find your beat's name
uv run newsroom run <your-beat>
```

### 4. Check Today

**Today** is your home page. **Needs you** lists everything waiting on a decision, **Done today** shows what went out, and the bar at the top counts today's stories against your daily cap. Click a beat in the sidebar to see only that one.

![Today: stories that need a decision on the left, finished stories on the right, and the daily count at the top](docs/images/desk-today.png)

| You see | It means | What to do |
| --- | --- | --- |
| Checks passed | Every check passed | **Approve** it from the list, or **Review** it first |
| Needs review | Something needs your judgment, such as a claim with only one source | **Review** it and decide |
| Blocked | A claim or quote failed its check | **Open check** to see which one and why |
| Ready to write | The research is done and the story isn't written yet | **Write article**, or write it yourself |
| Changed or Answered | New evidence affects a story you've covered | **Review** it, then mark it **Done** or **Dismiss** it |

### 5. Review a story

Open a story to read it with its evidence, as in the screenshot at the top of this page.

- **Underlines** show each sentence's verdict: green is verified, orange needs review. Hover over one to see its source.
- **Checks** lists every claim with what supports it. **How the database checked it** opens the exact query and rows.
- **Sources** holds the stored text of each post and article.
- **Research** shows the notes, the questions asked and the outline.
- **Approve** or **Reject** from the bar at the bottom. Rejecting asks for a reason, and approving a blocked story asks you to confirm.

### 6. Write it yourself

When a story is ready to write, you can edit its outline and press **Write article**, or choose **I'll write it**. The editor puts the outline, research and usable quotes beside your draft, and points out any quote that doesn't match a source. Your own stories aren't fact-checked, and agents never edit them.

![The editor: your draft on the left, with the outline, quotes and research on the right](apps/web/screenshots/write-yourself.png)

To have every story wait at this point, turn off **Write stories on their own** in the beat's settings.

### 7. Tune a beat

Hover over a beat in the sidebar and click its gear. You can change what counts as news, the accounts and feeds it watches and how far to trust each one, its voice and editorial line, its schedule, its daily limits, and whether stories need your approval. Changes apply from the next time the beat starts.

### 8. Connect a database

Go to **Settings**, then **Connections**, and press **Add a connection**. Pick SQLite or Postgres, then press **Save and test**. Open the connection and:

1. Turn on **Sample this connection**. Until you do, nothing in the database is read.
2. Switch off any tables or columns you want left out.
3. Confirm what each column means, so claims are checked against the right one.
4. Choose which beats can use it.

Open Newsroom only ever reads your database. It never writes to it.

## Using the command line

Everything important also works from the terminal.

**Try the example beat.** `city-hall` is a fictional beat with recorded posts, so you don't need an X key:

```bash
uv run newsroom beat import beats/examples/city-hall
uv run newsroom run city-hall --once --offline --hours 8760
```

**Assign a story.** Give it a topic, get back a pitch with possible angles, and pick one to write:

```bash
uv run newsroom assign new <your-beat> "the transit budget"
uv run newsroom assign pick <id> 1
```

**Work through the queue:**

```bash
uv run newsroom queue list
uv run newsroom queue show <id>
uv run newsroom queue approve <id>
```

**Search the newsroom's memory:**

```bash
uv run newsroom memory search "the transit budget" --beat <your-beat>
```

See the [full command list](CLAUDE.md#commands) for everything else.

## Configuration

Add your keys on the desk's **Settings** page or with `uv run newsroom settings set KEY`. Every setting is listed in [`.env.example`](.env.example).

| Service | Setting | Used for |
| --- | --- | --- |
| X | `X_BEARER_TOKEN` | Reading posts |
| X | `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET` | Posting threads |
| Tavily | `TAVILY_API_KEY` | Web search |
| Webhook | `WEBHOOK_URL`, `WEBHOOK_SECRET` | Sending stories to your own app |
| Postgres | `DATABASE_URL` | Storage, instead of the default SQLite |

### Models

Open Newsroom uses your Claude Code login by default. To use OpenAI, Anthropic or another provider with an API key, install LiteLLM:

```bash
uv sync --all-packages --extra litellm
```

Then set `NEWSROOM_MODEL_BACKEND=litellm`, a small and a strong model, and your provider's key.

### Publishing

| Channel | What it sends |
| --- | --- |
| Site | Markdown pages for Astro, Next.js, Hugo and other static sites |
| X | A thread that links to the full story |
| Webhook | Signed JSON to any URL, with retries |

## Built with

- **Engine:** Python, FastAPI, SQLite or Postgres
- **Desk:** Next.js, React, TypeScript, Tailwind CSS
- **Models:** Claude Code, or any provider supported by LiteLLM

## Documentation

- [Product spec](docs/spec.md): how the whole system works
- [Memory and data](docs/memory.md): recall, database connections and claim checking
- [Beat packs](beats/README.md): the files behind a beat, and how to share one
- [Architecture decisions](docs/adr): why it's built this way

## Acknowledgments

- [STORM](https://github.com/stanford-oval/storm), for its approach to research questions
- [humanizer](https://github.com/blader/humanizer) and [avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing), for their work on natural writing
- [UnifrakturMaguntia](apps/web/src/fonts/OFL-UnifrakturMaguntia.txt), the typeface of the wordmark

Full notices are in [NOTICE](NOTICE).

## License

Released under the [MIT License](LICENSE).

<p align="right"><a href="#top">Back to top</a></p>
