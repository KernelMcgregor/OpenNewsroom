"""x_thread: an approved story as a thread on X (spec: Output format; ADR 0019). Rendered from
the story file's own words, cut only between sentences; the link in the last post, with no
disclosure (ADR 0038). Posting signs with OAuth 1.0a user keys and never leaks them."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from newsroom_publishers.site_markdown import PublishError
from newsroom_publishers.x_thread import XCredentials, XThread, oauth_signature
from newsroom_schema import Story

EXAMPLE = Path(__file__).parents[2] / "schema" / "examples" / "transit-budget-vote-delayed.md"
LINK = "https://news.example.com/2026/11/24/council-delays-transit-budget-vote-to-march-12/"
KEYS = XCredentials("key-123", "secret-456", "token-789", "tsecret-000")


def story(body: str | None = None, **changes: Any) -> tuple[Story, str]:
    _, front, original = EXAMPLE.read_text().split("---\n", 2)
    site = {"status": "published", "remote_id": "x.md", "url": LINK}
    data = yaml.safe_load(front) | {"status": "approved", "channels": {"site_markdown": site}}
    return Story.model_validate(data | changes), body if body is not None else original


class FakeX:
    def __init__(self, fail_at: int | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.fail_at = fail_at

    def __call__(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        self.calls.append((url, body, headers))
        if self.fail_at is not None and len(self.calls) == self.fail_at:
            return 403, {"detail": f"forbidden for {KEYS.access_token}"}
        return 201, {"data": {"id": str(1000 + len(self.calls))}}


def test_the_signature_matches_xs_documented_example() -> None:
    params = {
        "include_entities": "true",
        "oauth_consumer_key": "xvz1evFS4wEEPTGEFPHBog",
        "oauth_nonce": "kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg",
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": "1318622958",
        "oauth_token": "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb",
        "oauth_version": "1.0",
        "status": "Hello Ladies + Gentlemen, a signed OAuth request!",
    }
    signature = oauth_signature("POST", "https://api.twitter.com/1.1/statuses/update.json",
                                params, "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",
                                "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE")  # fmt: skip
    assert signature == "hCtSmYh+iHYCEqBWrE7C7hYmtUk="


def test_the_thread_is_the_storys_own_words_cut_between_sentences() -> None:
    approved, body = story()
    thread = XThread(KEYS).render(approved, body)
    assert thread.posts[0].startswith(approved.headline)
    assert all(len(p) <= 280 for p in thread.posts)
    words = " ".join(body.replace("*", "").split())  # emphasis markers aside, word for word
    for post in thread.posts[1:-1]:
        assert " ".join(post.split()) in words  # never rewritten, only cut
    assert thread.posts[-1] == f"Full story: {LINK}"  # no disclosure (ADR 0038)


def test_a_link_too_long_for_its_label_is_posted_alone() -> None:
    long = "https://news.example.com/" + "a" * 260
    site = {"status": "published", "remote_id": "x.md", "url": long}
    approved, body = story(channels={"site_markdown": site})
    assert XThread(KEYS).render(approved, body).posts[-1] == long


def test_a_quote_is_never_split_and_a_blockquote_stays_a_quote() -> None:
    sentence = (
        'Mayor Maria Alvarez said "We are not done yet. Residents will be heard '
        'before any vote." She spoke at noon.'
    )
    filler = [f"Sentence number {n} about the transit budget vote moving. " * 3 for n in range(4)]
    body = "\n\n".join([*filler, sentence, "> The plan deserves a full hearing."])
    approved, _ = story(body)
    posts = XThread(KEYS).render(approved, body).posts
    quote = '"We are not done yet. Residents will be heard before any vote."'
    assert any(quote in p for p in posts)  # a two-sentence quote stays in one post
    assert any("\u201cThe plan deserves a full hearing.\u201d" in p for p in posts)


def test_a_long_story_is_cut_to_six_posts_after_the_hook() -> None:
    body = "\n\n".join(f"Paragraph {n} says one thing about the transit budget." for n in range(40))
    approved, _ = story(body)
    posts = XThread(KEYS).render(approved, body).posts
    assert 2 <= len(posts) <= 7 and LINK in posts[-1]


def test_a_sentence_too_long_for_a_post_is_refused_not_cut() -> None:
    body = "The council " + "really " * 60 + "voted."
    approved, _ = story(body)
    with pytest.raises(PublishError, match="280"):
        XThread(KEYS).render(approved, body)


@pytest.mark.parametrize("status", ["queued", "rejected", "draft"])
def test_only_approved_stories_render(status: str) -> None:
    unapproved, body = story(status=status)
    with pytest.raises(PublishError, match="approved"):
        XThread(KEYS).render(unapproved, body)


def test_the_thread_needs_the_sites_link() -> None:
    linkless, body = story(channels=None)
    with pytest.raises(PublishError, match="site_markdown"):
        XThread(KEYS).render(linkless, body)


def test_publish_posts_a_reply_chain_signed_with_oauth() -> None:
    approved, body = story()
    fake = FakeX()
    x = XThread(KEYS, post=fake)
    result = x.publish(x.render(approved, body))
    assert [b.get("reply") for _, b, _ in fake.calls][1:] == [
        {"in_reply_to_tweet_id": str(1000 + n)} for n in range(1, len(fake.calls))]  # fmt: skip
    assert result.remote_id == "1001" and result.url == "https://x.com/i/status/1001"
    auth = fake.calls[0][2]["Authorization"]
    assert auth.startswith("OAuth ") and 'oauth_token="token-789"' in auth
    assert "secret-456" not in auth and "tsecret-000" not in auth


def test_a_failure_part_way_names_what_was_posted_and_never_the_keys() -> None:
    approved, body = story()
    x = XThread(KEYS, post=FakeX(fail_at=2))
    with pytest.raises(PublishError) as caught:
        x.publish(x.render(approved, body))
    message = str(caught.value)
    assert "1001" in message and "403" in message
    assert all(k not in message for k in ("key-123", "secret-456", "token-789", "tsecret-000"))


def posts_for(body: str) -> list[str]:
    approved, _ = story(body)
    return list(XThread(KEYS).render(approved, body).posts)


def filler(n: int) -> list[str]:
    return [f"Paragraph {i} says one plain thing about the transit budget vote." for i in range(n)]


@pytest.mark.parametrize(
    "quote",
    [
        "\u2018We aren\u2019t done. Residents will be heard,\u2019 she said.",
        "\u201cWe are not done. Residents will be heard,\u201d she said.",
        '"We are not done. Residents will be heard," she said.',
    ],
)  # fmt: skip
def test_a_paragraph_with_a_quote_is_never_cut(quote: str) -> None:
    posts = posts_for("\n\n".join([*filler(3), quote, *filler(2)]))
    assert any(quote in p for p in posts)


def test_a_quote_running_over_paragraphs_stays_together() -> None:
    first, second = "\u201cWe are not done.", "\u201cResidents will be heard,\u201d she said."
    posts = posts_for("\n\n".join([*filler(2), first, second, *filler(2)]))
    assert any(first in p and second in p for p in posts)


def test_the_thread_never_ends_on_a_quote_whose_speaker_comes_next() -> None:
    quote = "\u201cWe are not done,\u201d the statement said."
    body = "\n\n".join([*filler(18), quote, "That was how Alvarez put it.", *filler(10)])
    posts = posts_for(body)
    body_posts = posts[1:-1]
    assert not any(quote in p for p in body_posts) or any(
        "That was how Alvarez put it." in p for p in body_posts)  # fmt: skip


def test_markdown_is_rendered_as_plain_words_and_headings_stand_apart() -> None:
    body = "## What's next\n\nThe council votes on *March 12*, **officials** said. See [the agenda](https://example.com/a)."
    posts = posts_for(body)
    text = "\n".join(posts)
    assert "*" not in text and "](" not in text and "the agenda (https://example.com/a)" in text
    assert "What's next The council" not in text and "What's next" in text


def test_a_mixed_blockquote_paragraph_is_refused_not_posted_raw() -> None:
    approved, _ = story()
    with pytest.raises(PublishError, match="blockquote"):
        XThread(KEYS).render(approved, "Alvarez said:\n> We are not done.")


def test_a_blockquote_gets_curly_marks() -> None:
    posts = posts_for('> She said "yes" to the plan.')
    assert any('\u201cShe said "yes" to the plan.\u201d' in p for p in posts)


def test_abbreviations_are_never_cut_from_their_name() -> None:
    long = " ".join(["Mr. Smith of the U.S. Senate spoke about the budget at length."] * 6)
    posts = posts_for(long)
    assert not any(p.endswith("Mr.") or p.endswith("U.S.") for p in posts)


def test_the_keys_never_show_in_repr() -> None:
    assert all(k not in repr(KEYS) for k in KEYS.secrets())


def test_a_timeout_may_have_posted_and_says_so() -> None:
    approved, body = story()

    def slow(url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        raise TimeoutError("read timed out")

    with pytest.raises(PublishError, match="may have gone out"):
        x = XThread(KEYS, post=slow)
        x.publish(x.render(approved, body))


def test_a_partial_failure_carries_what_went_out() -> None:
    from newsroom_publishers.x_thread import XThreadPartial

    approved, body = story()
    x = XThread(KEYS, post=FakeX(fail_at=3))
    with pytest.raises(XThreadPartial) as caught:
        x.publish(x.render(approved, body))
    assert caught.value.posted == ["1001", "1002"]


def test_a_link_inside_a_quote_is_refused() -> None:
    approved, _ = story()
    with pytest.raises(PublishError, match="link inside a quotation"):
        XThread(KEYS).render(approved, '"We [are not done](https://e.com/a)," she said.')


def test_a_single_quote_after_a_dash_is_a_quote() -> None:
    quote = "Alvarez said —'We are done. Truly.'"
    posts = posts_for("\n\n".join([*filler(3), quote]))
    assert any(quote in p for p in posts)


def test_a_multi_paragraph_quote_ends_where_it_closes() -> None:
    first, second = "“We are not done.", "“Residents will be heard,” she said."
    after = filler(12)
    posts = posts_for("\n\n".join([first, second, *after]))
    assert any(first in p and second in p for p in posts)
    assert not any(second in p and after[0] in p and after[5] in p for p in posts)


def test_images_are_refused() -> None:
    approved, _ = story()
    with pytest.raises(PublishError, match="image"):
        XThread(KEYS).render(approved, "![A chart](https://e.com/c.png)")
