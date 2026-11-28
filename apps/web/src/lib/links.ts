/** A link only for http(s): a stored URL is scraped data, and `javascript:` would run here. */
export function safeHref(url: string | undefined): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}
