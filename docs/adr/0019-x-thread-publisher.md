# 19. The x_thread publisher

Date: 2026-11-27

## Status
Accepted. ADR 0038 removes the AI disclosure from it.

## Context
The spec lists `x_thread` as an MVP publisher: "Hook post + 3 to 6 post thread, link in final post". Publishers render from the story file and never change it, and quotes must stay exactly as checked. Posting needs the account owner's permission: X's app-only bearer token (used for reading) can't post. OAuth 2.0 user tokens expire after two hours, which doesn't suit an unattended newsroom.

## Decision
- **`newsroom_publishers.x_thread.XThread`.** `render` is pure, and refuses any story that isn't `approved`. The thread is built from the story's own words:
  - a hook: the headline, plus the dek if it fits;
  - the body, in at most five posts;
  - a last post with the story's AI disclosure and "Full story:" plus the link to the story on the site.

  That gives up to 7 posts, or fewer for a short story. The spec's "3 to 6" is a target, not padding.
- **The body is cut only between paragraphs, or between sentences of a paragraph with no quotation.** Nothing is rewritten:
  - a paragraph with any quotation mark stays whole, and so does a quotation running over paragraphs;
  - a blockquote gets curly quotation marks;
  - markdown becomes plain words: emphasis markers are dropped, links become "text (url)", and a heading stands on its own line;
  - sentences are never cut after an abbreviation or an initial.

  What can't be shown faithfully is refused, never posted raw or cut: a blockquote mixed into other text, or a unit over 280 characters. A thread cut short never ends on a quotation (its speaker may come next) or on a bare heading; the link leads to the rest.
- **The link comes from the story's `site_markdown` channel.** So `x_thread` comes after `site_markdown` in `beat.yaml`, and needs `NEWSROOM_SITE_URL`. Without the link, the channel fails and can be retried. The queue renders each publisher with the channels as they stand at that moment.
- **Posting uses OAuth 1.0a user keys,** which don't expire: `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN` and `X_ACCESS_SECRET`, signed with the standard library (no new dependency). The signature is tested against X's documented example. The keys go only in an unredirected Authorization header; they are masked out of every error and hidden from `repr`. Without all four keys, the CLI's queue skips `x_thread` and says which keys are missing.
- **A thread is a reply chain, and posts can't be taken back.** If X fails partway, or a request times out after X may have taken a post, `XThreadPartial` carries what went out.
  - The queue records the first post on the failed channel, and won't post that thread again on its own. The approver is told to finish or delete it by hand, then clear the channel (`newsroom queue clear-channel <id> x_thread`, since ADR 0033) to post again.
  - A channel the event log shows was published (say, the story file's save failed afterwards) is recorded from the log, never posted twice.
  - A story already `published` on one channel can be approved again to retry the others.
- **It publishes only through `newsroom queue approve`,** like every channel: after the re-verify, or with a recorded override.

## Consequences
- The 280-character check counts characters as Python does. X counts some characters as two and URLs as 23, so an edge case could still be refused by X. That shows up as a failed channel.
- `x_article` and posting images come later.
