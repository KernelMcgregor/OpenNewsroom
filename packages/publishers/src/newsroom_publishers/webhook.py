"""webhook: an approved story as signed JSON, POSTed to any URL (spec: Output format; ADR 0020).

render is pure and refuses anything not approved. The payload is the story's public fields (the
same a site page shows: never its status, review or channel state) and its markdown body.

publish signs each delivery like Stripe or GitHub webhooks: the header X-Newsroom-Signature is
sha256=HMAC-SHA256(secret, "<timestamp>.<body>"), with X-Newsroom-Timestamp beside it, so a
receiver can check the sender and refuse replays (verify_signature does it).
X-Newsroom-Delivery names the delivery: the story's id, so retries and later approvals reuse it
and a receiver can drop duplicates. X-Newsroom-Content is a hash of this payload.

Redirects are refused, never followed: a 3xx is a failure, so the signed headers never go to a
host nobody configured. Server errors (5xx, 429) and network failures are retried with backoff,
three attempts in all; other client errors aren't. The URL must be https (http only for
localhost), and neither the secret nor the URL appears in an error or a repr.
"""

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from newsroom_publishers.site_markdown import Published, PublishError, public_fields
from newsroom_schema import Story

ATTEMPTS = 3
BACKOFF = (2.0, 8.0)  # seconds before the second and third attempts
MIN_SECRET = 16
_LOCAL = ("localhost", "127.0.0.1", "::1")

Post = Callable[[str, bytes, dict[str, str]], int]


@dataclass(frozen=True)
class Delivery:
    id: str  # the story's id: the same for every attempt and every approval
    content: str  # a hash of this payload
    data: bytes = field(repr=False)


class Webhook:
    name = "webhook"

    def __init__(
        self,
        url: str,
        secret: str,
        post: Post | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        parts = urllib.parse.urlsplit(url)
        local = parts.scheme == "http" and parts.hostname in _LOCAL
        if not (parts.scheme == "https" and parts.hostname) and not local:
            raise PublishError("WEBHOOK_URL must be an https:// URL (http only for localhost)")
        if len(secret.strip()) < MIN_SECRET:
            raise PublishError(f"WEBHOOK_SECRET must be at least {MIN_SECRET} characters")
        self._url, self._secret = url, secret.strip()
        self._post, self._sleep, self._clock = post or _http_post, sleep, clock

    def __repr__(self) -> str:  # webhook URLs often carry a token: show only where they go
        parts = urllib.parse.urlsplit(self._url)
        return f"Webhook('{parts.scheme}://{parts.netloc}/...')"

    def render(self, story: Story, body: str) -> Delivery:
        if story.status != "approved":
            raise PublishError(f"{story.id} is {story.status}; only approved stories publish")
        payload = {"event": "story.published", "story": public_fields(story), "body": body}
        data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return Delivery(story.id, hashlib.sha256(data).hexdigest()[:16], data)

    def publish(self, delivery: Delivery) -> Published:
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                self._sleep(BACKOFF[attempt - 1])
            stamp = str(int(self._clock()))
            headers = {
                "Content-Type": "application/json",
                "X-Newsroom-Delivery": delivery.id,
                "X-Newsroom-Content": delivery.content,
                "X-Newsroom-Timestamp": stamp,
                "X-Newsroom-Signature": _sign(self._secret, stamp, delivery.data),
            }
            try:
                status = self._post(self._url, delivery.data, headers)
            except Exception as exc:  # the kind only: a message could echo what was sent
                problem = f"failed ({type(exc).__name__})"
                continue
            if 200 <= status < 300:
                return Published(delivery.id, None)
            problem = f"returned {status}"
            if status < 500 and status != 429:
                raise PublishError(f"the webhook {problem}; not retried")
        raise PublishError(f"the webhook {problem}; gave up after {ATTEMPTS} attempts")


def verify_signature(secret: str, timestamp: str, data: bytes, signature: str) -> bool:
    """For receivers: is this delivery signed with our shared secret? (Check the timestamp is
    recent too, say within five minutes, to refuse replays.)"""
    return hmac.compare_digest(_sign(secret.strip(), timestamp, data), signature)


def _sign(secret: str, timestamp: str, data: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + data, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # a 3xx comes back as an HTTPError: a failure, never followed


_OPENER = urllib.request.build_opener(_NoRedirects())


def _http_post(url: str, data: bytes, headers: dict[str, str]) -> int:
    request = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with _OPENER.open(request, timeout=30) as response:
            return int(getattr(response, "status", 200))
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code
