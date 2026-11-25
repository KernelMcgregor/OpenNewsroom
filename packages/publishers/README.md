# packages/publishers

Plug-ins that render a verified story file into a channel: `site_markdown`, `webhook` (HMAC-signed, retries), `x_thread`, later `x_article`, `ghost`, `wordpress`, `newsletter`. Interface: `render(story) -> payload`, `publish(payload) -> result`. Publishers never modify the story file.

Must not: modify the story file, or publish a story whose status is not `approved`.

So far: `site_markdown` (`newsroom_publishers.site_markdown.SiteMarkdown`). `render(story, body)` is pure, refuses anything not approved, and leaves internal fields (status, review, channels) out of the public page; `publish(page)` writes it atomically inside the site folder. Absolute URLs need the site's base URL (`NEWSROOM_SITE_URL`). Publishers depend on `packages/schema` only, never on core.
