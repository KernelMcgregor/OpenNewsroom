# 20. The webhook publisher

Date: 2026-11-27

## Status
Accepted. ADR 0038 removes the AI disclosure from it.

## Context
The spec lists `webhook` as an MVP publisher: "POSTs HMAC-signed story JSON to any URL, with retries", so any site or system can receive stories without a plug-in written for it.

## Decision
- **`newsroom_publishers.webhook.Webhook`.** `render` is pure, and refuses any story that isn't `approved`. The payload is `{"event": "story.published", "story": <public fields>, "body": <markdown>}`. The public fields are shared with `site_markdown` (`public_fields`): the story's id, title, dek, date, type, thread, entities, related, sources, claims and AI disclosure, and never its status, review or channel state.
- **Signing follows the common pattern** (Stripe, GitHub). Each request carries:
  - `X-Newsroom-Timestamp`;
  - `X-Newsroom-Signature: sha256=HMAC-SHA256(secret, "<timestamp>.<body>")`;
  - `X-Newsroom-Delivery`: the story's id, the same on every attempt and every approval;
  - `X-Newsroom-Content`: a hash of the payload.

  A receiver can drop duplicates by delivery id, and see a changed payload by its content hash. `verify_signature` shows receivers how to check a request; they should also refuse old timestamps.
- **Retries:** three attempts, after 2 and 8 seconds, for 5xx, 429 and network failures. Other client errors aren't retried. A failed channel can be retried with `newsroom queue approve`.
- **Settings:** `WEBHOOK_URL` (https, or http only for localhost) and `WEBHOOK_SECRET` (at least 16 characters) turn it on. A bad setting is reported and the channel left off. The secret never appears in an error or a `repr`. No new dependency.

## Consequences
- The beat chooses webhook delivery by listing `webhook` in `publish`.
- Redirects are refused, never followed: a 3xx is a failure. Otherwise the standard library would follow a 301, 302 or 303 as a GET without the story and report success, and the signed headers would go to a host nobody configured.
- In the worst case an approval waits about 100 seconds (three 30-second timeouts plus the backoff). A 429's `Retry-After` isn't read yet.
