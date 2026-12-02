"""webhook: an approved story as HMAC-signed JSON POSTed to any URL, with retries (spec: Output
format; ADR 0020). Receivers verify the signature and dedupe by delivery id."""

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from newsroom_publishers.site_markdown import PublishError
from newsroom_publishers.webhook import Webhook, verify_signature
from newsroom_schema import Story

EXAMPLE = Path(__file__).parents[2] / "schema" / "examples" / "transit-budget-vote-delayed.md"
URL = "https://hooks.example.com/newsroom"
SECRET = "whsec-very-secret"


def story(**changes: Any) -> tuple[Story, str]:
    _, front, body = EXAMPLE.read_text().split("---\n", 2)
    data = yaml.safe_load(front) | {"status": "approved",
        "review": {"outcome": "pass", "problems": [], "needs_human": ["v1"]}}  # fmt: skip
    return Story.model_validate(data | changes), body


class FakeReceiver:
    def __init__(self, statuses: list[int | Exception]) -> None:
        self.statuses, self.calls = statuses, []  # type: ignore[var-annotated]

    def __call__(self, url: str, data: bytes, headers: dict[str, str]) -> int:
        self.calls.append((url, data, headers))
        status = self.statuses.pop(0)
        if isinstance(status, Exception):
            raise status
        return status


def hook(receiver: FakeReceiver) -> Webhook:
    return Webhook(URL, SECRET, post=receiver, sleep=lambda s: None, clock=lambda: 1764000000)


def test_the_payload_is_the_public_story_and_its_body() -> None:
    approved, body = story()
    delivery = hook(FakeReceiver([])).render(approved, body)
    payload = json.loads(delivery.data)
    assert payload["story"]["id"] == approved.id and payload["story"]["title"] == approved.headline
    assert payload["body"] == body and payload["event"] == "story.published"
    assert "review" not in payload["story"] and "status" not in payload["story"]
    assert "ai_disclosure" not in payload["story"]  # ADR 0038


def test_a_delivery_is_signed_and_the_receiver_can_check_it() -> None:
    approved, body = story()
    receiver = FakeReceiver([200])
    result = hook(receiver).publish(hook(receiver).render(approved, body))
    _, data, headers = receiver.calls[0]
    assert headers["X-Newsroom-Delivery"] == result.remote_id
    assert verify_signature(SECRET, headers["X-Newsroom-Timestamp"], data,
                            headers["X-Newsroom-Signature"])  # fmt: skip
    expected = hmac.new(SECRET.encode(), b"1764000000." + data, hashlib.sha256).hexdigest()
    assert headers["X-Newsroom-Signature"] == f"sha256={expected}"
    assert not verify_signature(SECRET, headers["X-Newsroom-Timestamp"], data + b" ",
                                headers["X-Newsroom-Signature"])  # fmt: skip


def test_server_errors_and_timeouts_are_retried_with_the_same_delivery() -> None:
    approved, body = story()
    receiver = FakeReceiver([503, TimeoutError("slow"), 200])
    hook(receiver).publish(hook(receiver).render(approved, body))
    deliveries = {h["X-Newsroom-Delivery"] for _, _, h in receiver.calls}
    assert len(receiver.calls) == 3 and len(deliveries) == 1


def test_a_client_error_is_not_retried() -> None:
    approved, body = story()
    receiver = FakeReceiver([400])
    with pytest.raises(PublishError, match="400"):
        hook(receiver).publish(hook(receiver).render(approved, body))
    assert len(receiver.calls) == 1


def test_giving_up_says_so_and_never_shows_the_secret() -> None:
    approved, body = story()
    receiver = FakeReceiver([500, 502, ValueError(f"bad {SECRET}")])
    with pytest.raises(PublishError) as caught:
        hook(receiver).publish(hook(receiver).render(approved, body))
    assert "3 attempts" in str(caught.value) and SECRET not in str(caught.value)


@pytest.mark.parametrize("status", ["queued", "rejected"])
def test_only_approved_stories_render(status: str) -> None:
    unapproved, body = story(status=status)
    with pytest.raises(PublishError, match="approved"):
        hook(FakeReceiver([])).render(unapproved, body)


def test_the_url_must_be_https_and_the_secret_long_enough() -> None:
    with pytest.raises(PublishError, match="https"):
        Webhook("http://hooks.example.com/x", SECRET)
    Webhook("http://localhost:8000/x", SECRET)  # local testing is fine
    with pytest.raises(PublishError, match=r"(?i)secret"):
        Webhook(URL, "short")
    assert SECRET not in repr(Webhook(URL, SECRET))


def test_a_redirect_is_a_failure_never_a_delivery() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from newsroom_publishers.webhook import _http_post

    seen: list[str] = []

    class Redirecting(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            seen.append("POST " + self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def do_GET(self) -> None:
            seen.append("GET " + self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Redirecting)
    threading.Thread(target=server.handle_request, daemon=True).start()
    status = _http_post(f"http://127.0.0.1:{server.server_port}/hook", b"{}", {})
    server.server_close()
    assert status == 302 and seen == ["POST /hook"]


def test_a_rate_limit_is_retried() -> None:
    approved, body = story()
    receiver = FakeReceiver([429, 200])
    hook(receiver).publish(hook(receiver).render(approved, body))
    assert len(receiver.calls) == 2


def test_the_delivery_id_is_the_storys_and_the_url_stays_out_of_repr() -> None:
    approved, body = story()
    changed = approved.model_copy(update={"dek": "Another dek."})
    h = hook(FakeReceiver([]))
    assert h.render(approved, body).id == h.render(changed, body).id == approved.id
    secret_url = "https://hooks.example.com/T000/B000/tokentokentoken"
    assert "tokentoken" not in repr(Webhook(secret_url, SECRET))


def test_a_storys_database_queries_are_never_sent() -> None:
    query = {"id": "q_0123456789abcdef", "connection": "hall", "params": ["dev@private.example"],
             "sql": "SELECT name FROM members WHERE email = ?", "rows_hash": "h",
             "structure": "f", "ran": "2026-11-24T14:00:00Z",
             "reads": ["members.email"]}  # fmt: skip
    approved, body = story(status="approved", queries=[query])
    sent = hook(FakeReceiver([])).render(approved, body).data.decode()
    assert "SELECT" not in sent and "private.example" not in sent
