/* Generated from packages/schema desk_api.schema.json by scripts/gen-api-types.mjs. Do not edit. */

export type Status = ("draft" | "queued" | "approved" | "published" | "rejected")

/**
 * What the desk API (ADR 0031) answers: the web UI's contract with the engine. Generated into Pydantic models (newsroom_schema.desk_api) and TypeScript types.
 */
export interface DeskApi {
Status?: Status
Verdicts?: Verdicts
StorySummary?: StorySummary
Source?: Source
Event?: Event
StoryDetail?: StoryDetail
Approval?: Approval
Rejection?: Rejection
Beat?: Beat
}
export interface Verdicts {
pass: number
needs_review: number
fail: number
}
export interface StorySummary {
id: string
beat: string
type: string
status: Status
headline: string
dek: (string | null)
/**
 * UTC, YYYY-MM-DDTHH:MM:SSZ
 */
created: string
/**
 * The verifier's review; null before one exists
 */
outcome: ("pass" | "block" | null)
claims: Verdicts
sources: number
problems: string[]
needs_human: string[]
}
export interface Source {
id: string
url: string
kind: string
trust: ("high" | "medium" | "low")
outlet: (string | null)
title: (string | null)
published_at: (string | null)
/**
 * The stored evidence: untrusted scraped text, to be shown as plain text only
 */
text: (string | null)
}
export interface Event {
at: string
status: string
note: {

}
}
export interface StoryDetail {
summary: StorySummary
/**
 * The story file's frontmatter, as story.schema.json defines it
 */
story: {

}
/**
 * The story's markdown: render with raw HTML off
 */
body: string
sources: Source[]
events: Event[]
}
export interface Approval {
published: string[]
failed: string[]
skipped: string[]
errors: {
[k: string]: string
}
}
export interface Rejection {
status: "rejected"
}
export interface Beat {
/**
 * The beat's slug
 */
beat: string
/**
 * How the desk shows the beat
 */
name: string
/**
 * One line on what it covers; may be empty
 */
description: string
approval: ("queue" | "auto" | "auto_after_checks")
max_stories_per_day: number
single_source_briefs: boolean
}
