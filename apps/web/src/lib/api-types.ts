/* Generated from packages/schema desk_api.schema.json by scripts/gen-api-types.mjs. Do not edit. */

export type Status = ("draft" | "ready_to_write" | "queued" | "approved" | "published" | "rejected")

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
Research?: Research
ResearchNotes?: ResearchNotes
NotedQuestion?: NotedQuestion
NotedSource?: NotedSource
Takeaway?: Takeaway
Outline?: Outline
OutlinePoint?: OutlinePoint
WriteRequest?: WriteRequest
HandDraft?: HandDraft
QuoteCheck?: QuoteCheck
HandWritten?: HandWritten
Voice?: Voice
Writing?: Writing
Approval?: Approval
Rejection?: Rejection
Beat?: Beat
ProbeQuestion?: ProbeQuestion
ProbeSlot?: ProbeSlot
ProbeExample?: ProbeExample
ProbeAnswered?: ProbeAnswered
Probe?: Probe
ProbeSetting?: ProbeSetting
SettingOption?: SettingOption
SettingField?: SettingField
SettingGroup?: SettingGroup
ClaudeCodeStatus?: ClaudeCodeStatus
Settings?: Settings
ConnectionCheck?: ConnectionCheck
}
export interface Verdicts {
pass: number
needs_review: number
fail: number
}
export interface StorySummary {
/**
 * human: a person wrote it, not fact-checked (ADR 0046)
 */
author: ("agent" | "human")
/**
 * A ready_to_write story being written now, after Write article (ADR 0045)
 */
writing: boolean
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
/**
 * What the story's research found and the outline it was written from (ADRs 0041, 0042); null for a story written before they were kept
 */
research: (Research | null)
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
export interface Research {
notes: (ResearchNotes | null)
outline: (Outline | null)
/**
 * How to name each source id the notes and outline cite: an outlet for evidence, the table and key for a record
 */
labels: {
[k: string]: string
}
}
export interface ResearchNotes {
sources: NotedSource[]
/**
 * Model output about scraped text: show as plain text only
 */
summary: string
/**
 * Quotes the model gave that its source doesn't hold: unchecked, never shown as quotes
 */
dropped_quotes: string[]
/**
 * Evidence ids corroboration added
 */
corroborated: string[]
/**
 * Whether corroboration looked for another outlet; null for notes kept before this was recorded
 */
corroboration_tried: (boolean | null)
/**
 * The perspective step's questions at research depth Deep, and whether the sources answer each (ADRs 0060, 0061); empty otherwise
 */
questions: NotedQuestion[]
}
export interface NotedSource {
id: string
takeaways: Takeaway[]
}
export interface Takeaway {
fact: string
/**
 * Exact words from the source, checked against its stored text
 */
quotes: string[]
}
export interface NotedQuestion {
/**
 * Model output about scraped text: show as plain text only
 */
question: string
answered: boolean
}
export interface Outline {
lede: string
points: OutlinePoint[]
}
export interface OutlinePoint {
text: string
via: string[]
}
export interface WriteRequest {
/**
 * A person's edit of the stored outline; the stored one when absent
 */
outline?: (Outline | null)
}
export interface HandDraft {
headline: string
dek?: (string | null)
/**
 * Markdown, saved exactly as written
 */
body: string
}
export interface QuoteCheck {
/**
 * Quotes that don't match the story's stored evidence; warnings, never blocks (ADR 0046)
 */
warnings: string[]
}
export interface HandWritten {
summary: StorySummary
warnings: string[]
/**
 * Listed as needs_review
 */
claims: number
/**
 * false: the extractor couldn't list them, so the ledger has none
 */
claims_listed: boolean
}
export interface Voice {
slug: string
name: string
/**
 * One line: what it sounds like
 */
summary: string
point_of_view: ("first" | "third" | null)
/**
 * analysis or opinion labels the beat's stories (ADR 0050)
 */
opinion: ("none" | "analysis" | "opinion" | null)
/**
 * Its first example paragraph: made up, for showing the voice
 */
example: string
version: string
}
export interface Writing {
status: "writing"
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
/**
 * One question the beat probe asks (docs/beat-probe.md), with quick replies. Model-written: show as plain text.
 */
export interface ProbeQuestion {
id: string
/**
 * The profile slot it asks about
 */
slot: string
/**
 * choice: pick one of the chips (a custom voice's question, ADR 0057)
 */
mode: ("open" | "confirm" | "edge_case" | "choice")
text: string
chips: string[]
}
/**
 * One slot of the playback, Here's what I understood: plain sentences written by code from the slot's value. Show as plain text.
 */
export interface ProbeSlot {
name: string
label: string
required: boolean
/**
 * inferred lines are shown dotted
 */
state: ("empty" | "inferred" | "asked" | "confirmed")
confidence: number
sentences: string[]
}
/**
 * One example story the beat probe shows for a reaction (docs/beat-probe.md, Example stories to react to; ADR 0036). A real one is scraped text from a dry-run sweep; a hypothetical one was written by a model from the profile and is never news. Show every field as plain text.
 */
export interface ProbeExample {
id: string
/**
 * A hypothetical example is labelled as one, never presented as news
 */
kind: ("real" | "hypothetical")
headline: string
/**
 * Who published it (an X handle, a feed's title, a site); null for a hypothetical
 */
source: (string | null)
url: (string | null)
/**
 * ISO 8601, UTC
 */
published_at: (string | null)
/**
 * Plain text, at most about 400 characters
 */
excerpt: (string | null)
/**
 * The owner's reaction, once given
 */
reaction: ("cover" | "maybe" | "skip" | null)
/**
 * The reason chips the owner picked, from the reaction's fixed list
 */
reasons: string[]
}
/**
 * A question the probe asked and the owner's answer. Plain text.
 */
export interface ProbeAnswered {
question: string
answer: string
}
/**
 * A beat probe session (ADR 0035, ADR 0036): asking questions, reacting to example stories, then the playback, then confirmed into a beat.
 */
export interface Probe {
id: string
name: string
description: string
status: ("asking" | "reacting" | "playback" | "confirmed")
/**
 * Questions answered so far
 */
asked: number
max_questions: number
/**
 * The question waiting for an answer; null outside asking
 */
question: (ProbeQuestion | null)
/**
 * The questions answered so far, oldest first, with the owner's answers
 */
answered: ProbeAnswered[]
/**
 * The example stories to react to; empty outside reacting
 */
examples: ProbeExample[]
slots: ProbeSlot[]
/**
 * The step-1 settings no slot holds (ADR 0052), in plain words
 */
settings: ProbeSetting[]
/**
 * The owner chose to let clean, checked stories publish without them (approval auto_after_checks); false: every story waits (ADR 0053)
 */
publishes_alone: boolean
/**
 * The beat's slug, once confirmed
 */
beat: (string | null)
/**
 * Why the last step fell short: a confirm that didn't save the beat, or no example stories to show
 */
problems: string[]
}
export interface ProbeSetting {
name: ("voice" | "auto_write" | "humanize" | "research" | "cadence" | "approval" | "publish")
sentence: string
/**
 * The owner's choice; false: the safe default
 */
chosen: boolean
}
/**
 * One choice for a setting of kind choice.
 */
export interface SettingOption {
value: string
label: string
}
/**
 * One setting on the Settings page (ADR 0037). A secret's value is never sent: at most a hint of its last four characters, and where it comes from.
 */
export interface SettingField {
/**
 * The environment variable, e.g. TAVILY_API_KEY
 */
key: string
label: string
/**
 * One plain line on what it's for
 */
help: string
secret: boolean
kind: ("text" | "secret" | "choice" | "url")
/**
 * The choices, for kind choice; null otherwise
 */
options: (SettingOption[] | null)
/**
 * The effective value; always null for a secret
 */
value: (string | null)
/**
 * For a secret that's set: four dots and its last four characters, or null when it's too short to show any
 */
hint: (string | null)
/**
 * Where the effective value comes from: the home's settings.env, or the environment, which wins; null when unset
 */
source: ("saved" | "environment" | null)
}
export interface SettingGroup {
id: ("model" | "sources" | "publishing")
label: string
fields: SettingField[]
}
/**
 * Whether the Claude Code CLI (the claude_code backend runs `claude -p`) is on this machine's PATH.
 */
export interface ClaudeCodeStatus {
installed: boolean
path: (string | null)
}
/**
 * GET and POST /api/settings: every known setting, grouped, and the Claude Code status.
 */
export interface Settings {
groups: SettingGroup[]
claude_code: ClaudeCodeStatus
}
/**
 * POST /api/settings/test-model: one tiny task on the configured small model.
 */
export interface ConnectionCheck {
ok: boolean
/**
 * Plain words for the page
 */
message: string
}
