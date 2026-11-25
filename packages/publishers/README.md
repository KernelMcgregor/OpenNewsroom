# packages/publishers

Plug-ins that render a verified story file into a channel: `site_markdown`, `webhook` (HMAC-signed, retries), `x_thread`, later `x_article`, `ghost`, `wordpress`, `newsletter`. Interface: `render(story) -> payload`, `publish(payload) -> result`. Publishers never modify the story file.
