# packages/publishers

Plug-ins that render a verified story (its ledger row, ADR 0033) into a channel: `site_markdown`, `webhook` (HMAC-signed, retries), `x_thread`, later `x_article`, `ghost`, `wordpress`, `newsletter`. Interface: `render(story) -> payload`, `publish(payload) -> result`. Publishers never modify the story.

Must not: modify the story, or publish a story whose status is not `approved`.

So far: `site_markdown` (`newsroom_publishers.site_markdown.SiteMarkdown`). `render(story, body)` is pure, refuses anything not approved, and leaves internal fields (status, review, channels) out of the public page; `publish(page)` writes it atomically inside the site folder. Absolute URLs need the site's base URL (`NEWSROOM_SITE_URL`). Publishers depend on `packages/schema` only, never on core.

`webhook` (`newsroom_publishers.webhook.Webhook`, ADR 0020) POSTs an approved story's public fields and body as JSON to `WEBHOOK_URL`, signed with `WEBHOOK_SECRET` (header `X-Newsroom-Signature: sha256=HMAC(secret, "<timestamp>.<body>")`; check it with `verify_signature`), retrying 5xx and network failures under one delivery id.

`x_thread` (`newsroom_publishers.x_thread.XThread`, ADR 0019) posts an approved story as a reply chain on X: the headline as the hook, the body cut only between sentences (never inside a quote), and a last post with the AI disclosure and the site link. It needs the posting account's OAuth 1.0a keys (`X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET`) and runs after `site_markdown`.
