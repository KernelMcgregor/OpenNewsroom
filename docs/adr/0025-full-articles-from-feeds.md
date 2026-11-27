# 25. Reading the full article behind a feed item

Date: 2026-11-27

## Status
Accepted

## Context
A feed entry carries a headline and a teaser of a sentence or two. The first live run on a real beat showed what follows:
- the writer had too little to work with;
- quotes were rarely in the stored text, so they couldn't be checked;
- the other outlets' teasers seldom backed the same fact.

The facts and quotes are on the article's page. But the link comes from the feed, which is scraped content, so fetching it is fetching a URL chosen by someone outside the newsroom.

## Decision
- **The scout reads the article for a new feed item that names the beat's entities.** The stored text becomes the headline plus the article's own words.
  - Items already stored are never fetched again: a URL keeps its first version.
  - At most 20 article pages are read in one sweep (`MAX_ARTICLES_PER_SWEEP`).
  - Items that name nothing on the beat are not fetched.
- **The teaser stays when the article can't be used:**
  - when the read fails (a 403, a timeout, a paywall), the failure is reported with the sweep's source errors and the feed's text is stored as before;
  - when the page itself names nothing on the beat once its headline is set aside (a "subscribe to keep reading" page, which repeats the headline; a swapped page), the feed's text is stored too.
- **The reader (`newsroom_agents.articles`) fetches only within strict limits:**
  - **Same site only.** It reads only http(s) links on the feed's own site, and only redirects within that site.
    - "Site" is the last two labels of the host name, or three for a two-letter country ending such as `co.uk`. An IP address is its own site.
    - Links with a user name in them are refused, as are ports other than 80, 443 or the feed's own.
    - A redirect from https to http is refused.
  - **Public addresses only.** Every address the host name resolves to must be public.
    - Loopback, private, link-local (cloud metadata), carrier-grade NAT and multicast addresses are refused.
    - IPv6 must be in the global unicast range `2000::/3`.
    - IPv6 forms that carry an IPv4 address (mapped, IPv4-compatible, and the NAT64 prefixes) are judged by that IPv4 address.
  - **No DNS rebinding.** The connection is made to the address that was checked, so a name can't resolve to a private address a moment later. Https still checks the certificate against the site's name.
  - **No proxies.** It uses `http.client` directly, so no proxy settings are read.
  - **Limits.** HTML only, 2 MB per page, 3 redirects, and a 10-second deadline for the whole read.
    - A timer shuts the connection when the deadline passes, so a server that sends a byte at a time is cut off.
    - DNS lookups are bounded only by the system resolver's own timeout.
    - The page's charset is used only if it's a real text encoding.
  - **Article text only.** It keeps the first `<article>`, else `<main>`, else `<body>`, with paragraph breaks kept, cut at 20,000 characters. It skips:
    - the page's `<head>`, navigation, headers, footers, asides, forms, figures, scripts, styles and embedded media;
    - anything hidden inline: the `hidden` attribute, `aria-hidden`, inline styles such as `display:none` or `font-size:0`, and common hiding classes such as `sr-only`.

    That way a page can't plant a quote readers never see. Text hidden by a stylesheet can't be detected without rendering the page, so it would get through. So would inline tricks short of those listed, such as off-screen positioning, a transparent colour or CSS escapes.
- **The article is evidence like any other.** It is stored as untrusted data, with the feed's kind and trust.
- **A pack can turn this off per feed** with `full_text: false` in `sources.yaml`. It's on by default, because a teaser rarely makes a checkable story.
- **`--offline` runs never fetch articles.**

## Consequences
- Stories can quote what people said in the articles, and the verifier can check those quotes against the stored text. More of a story's facts can be found in more than one outlet's text.
- A sweep makes up to 20 more web requests and takes longer.
- Some outlets refuse automated readers. For those, the run reports an error and keeps the teaser.
- The "same site" rule is a heuristic without a public-suffix list:
  - On shared hosting such as `*.github.io`, one tenant's feed can link to another tenant's pages. The pages are still public, and they're still stored at the feed's trust, which the pack owner chose.
  - A feed hosted on a different domain from its articles (some feed services do this) gets only teasers.
- An outlet can change an article after it's read. The first version stays the record, as for all evidence.
- A read that fails is not retried: the teaser becomes the item's record, because a stored URL is never fetched again.
