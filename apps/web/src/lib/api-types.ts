/* Generated from packages/schema desk_api.schema.json by scripts/gen-api-types.mjs. Do not edit. */

export type Status = ("draft" | "ready_to_write" | "queued" | "approved" | "published" | "rejected")
/**
 * Under the owner's usage policy (ADR 0069): usable; off (a column switched off) or excluded (a table); waiting for review; or hidden (a view over something hidden, a table with every column off, or a column of a hidden table)
 */
export type UsageState = ("usable" | "off" | "excluded" | "pending" | "hidden")
/**
 * inferred: drafted, or dropped back after a schema change (shown dotted); confirmed: the owner's. Only confirmed meanings back a published verdict.
 */
export type MeaningState = ("inferred" | "confirmed")
/**
 * records: facts; log: facts as of each row's date; state: facts as of now, stamped when read; model_output: never a fact, only predictions from the newest run
 */
export type TableKind = ("records" | "log" | "state" | "model_output")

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
DataStep?: DataStep
DataAnswer?: DataAnswer
DataMeaning?: DataMeaning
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
StepSettings?: StepSettings
BeatVoice?: BeatVoice
BeatSettingsPage?: BeatSettingsPage
BeatSettingsChange?: BeatSettingsChange
BeatSources?: BeatSources
BeatEntity?: BeatEntity
BeatBudget?: BeatBudget
BeatDetailsPage?: BeatDetailsPage
BeatDetailsChange?: BeatDetailsChange
DatabaseConnectionSettings?: DatabaseConnectionSettings
DatabaseConnection?: DatabaseConnection
StructureChange?: StructureChange
ChangesReviewed?: ChangesReviewed
Need?: Need
LeadSettled?: LeadSettled
Suggestion?: Suggestion
UnrecordedClaim?: UnrecordedClaim
FactsRecorded?: FactsRecorded
ClaimFactState?: ClaimFactState
FactRef?: FactRef
FactRetraction?: FactRetraction
RetractRequest?: RetractRequest
MemoryPassage?: MemoryPassage
CoverageImport?: CoverageImport
CoverageImported?: CoverageImported
SuggestionSettled?: SuggestionSettled
RecheckSwitch?: RecheckSwitch
DatabaseCheck?: DatabaseCheck
DatabaseConnectionAdd?: DatabaseConnectionAdd
DatabaseConnectionAdded?: DatabaseConnectionAdded
UsageState?: UsageState
ConnectionColumn?: ConnectionColumn
ConnectionForeignKey?: ConnectionForeignKey
ConnectionTable?: ConnectionTable
ConnectionSample?: ConnectionSample
ConnectionSamples?: ConnectionSamples
BeatConnectionAccess?: BeatConnectionAccess
ConnectionDetail?: ConnectionDetail
ConnectionSampling?: ConnectionSampling
ConnectionTableChoice?: ConnectionTableChoice
ConnectionColumnChoice?: ConnectionColumnChoice
ConnectionAttach?: ConnectionAttach
ConnectionDetach?: ConnectionDetach
DatabaseConnectionRemoved?: DatabaseConnectionRemoved
MeaningState?: MeaningState
TableKind?: TableKind
SuggestedMeaning?: SuggestedMeaning
ColumnMeaning?: ColumnMeaning
TableMeaning?: TableMeaning
Dictionary?: Dictionary
ExampleClaim?: ExampleClaim
DictionaryPage?: DictionaryPage
ExampleChange?: ExampleChange
MeaningChange?: MeaningChange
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
 * What the nightly re-check suggests for it, waiting for a person (ADR 0072)
 */
suggestions?: Suggestion[]
/**
 * Each claim kept in the facts ledger once the story went out (ADR 0074), by its position: current, superseded or retracted, with the other facts on its key. A claim never recorded is left out
 */
facts?: ClaimFactState[]
/**
 * Claims of a story that went out that the facts ledger couldn't keep (#263): no fact, so they can't close an older one or be retracted until recorded again
 */
unrecorded?: UnrecordedClaim[]
/**
 * Showing the work (ADR 0071): each claim checked against the beat's databases, each outline need asked of them, and the verifier's own reading of each answer a claim cites, in order, with what ran, the rows logged for its answer and what each verdict rests on
 */
data: DataStep[]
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
/**
 * What the nightly re-check suggests for a published story (ADR 0072): an answer it rests on changed since. Names the answer and its tables, never the owner's values.
 */
export interface Suggestion {
id: number
kind: ("correction" | "follow_up")
connection: string
/**
 * q_<16 hex>
 */
query: string
found: string
detail: string
}
/**
 * A claim of a story as the facts ledger holds it (ADR 0074)
 */
export interface ClaimFactState {
/**
 * The claim's place in the story's claims, from 0
 */
position: number
kind: ("fact" | "attributed" | "opinion")
entity: (string | null)
attribute: (string | null)
/**
 * Model output in the claim's own words: show as plain text
 */
value: (string | null)
/**
 * When it was true from
 */
valid_at: string
state: ("current" | "superseded" | "retracted")
/**
 * The newer fact that replaced it
 */
superseded_by: (FactRef | null)
retracted: (FactRetraction | null)
/**
 * The other facts on its entity and attribute, oldest first
 */
history: FactRef[]
}
/**
 * Another fact on the same entity and attribute
 */
export interface FactRef {
story_id: string
position: number
/**
 * An attributed statement or opinion on the same key never closes a fact
 */
kind: ("fact" | "attributed" | "opinion")
/**
 * Model output: show as plain text
 */
text: string
value: (string | null)
valid_at: string
state: ("current" | "superseded" | "retracted")
}
export interface FactRetraction {
at: string
by: string
reason: string
}
/**
 * A claim the facts ledger couldn't keep when its story went out (#263)
 */
export interface UnrecordedClaim {
/**
 * The claim's place in the story's claims, from 0
 */
position: number
/**
 * When it last failed
 */
at: string
/**
 * What went wrong, as logged: show as plain text
 */
error: string
}
export interface DataStep {
/**
 * verified: the verifier's claim judge reading an answer the claim cites, as the story was last verified
 */
kind: ("checked" | "researched" | "verified")
/**
 * The claim checked, or the need asked: model output, show as plain text only
 */
text: string
label: ("supported" | "contradicted" | "not_enough_info" | "not_checked" | "found" | "open" | "unasked")
at: string
/**
 * What ran, or was last tried
 */
sql: (string | null)
/**
 * Each failed try's error
 */
tries: string[]
/**
 * Why a claim wasn't checked
 */
why: string
answer: (DataAnswer | null)
/**
 * The claim judge's reasoning: the exact span its verdict quotes from the answer; empty when it rests on nothing. The owner's data: show as plain text
 */
span: string
/**
 * The answer's rows (counted from 1) the span covers, given only when the rows shown are the ones the verdict read
 */
rests_on: number[]
/**
 * The answer's rows shown are the ones this step read (a step recorded before the rows it read were kept shows the story's)
 */
read_rows: boolean
}
export interface DataAnswer {
/**
 * q_<16 hex>
 */
id: string
connection: string
sql: string
first_ran: string
last_ran: string
/**
 * Logged runs: one more each time its rows changed
 */
runs: number
/**
 * Each labelled by the table and column it comes from
 */
columns: string[]
/**
 * The newest rows logged, at most 20: the owner's data, show as plain text
 */
rows: string[][]
/**
 * Rows not shown
 */
more: number
/**
 * The runner cut the answer at its row limit
 */
truncated: boolean
/**
 * Which rows the answer covers; empty for all
 */
scope: string
/**
 * These are the rows the story was last checked against; false: the newest logged
 */
as_checked: boolean
/**
 * A later run logged different rows
 */
changed_since: boolean
/**
 * Each column the answer read, with its meaning as the connection's dictionary holds it now
 */
meanings: DataMeaning[]
}
export interface DataMeaning {
/**
 * table.column
 */
column: string
/**
 * The meaning in plain words; empty when there's none. Plain text
 */
meaning: string
/**
 * confirmed: the owner's; inferred: drafted, shown dotted; none: no meaning yet
 */
state: ("confirmed" | "inferred" | "none")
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
/**
 * What the point still lacks that the beat's own data could state, as questions (ADR 0071); asked of the database, never written
 */
needs?: string[]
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
id: ("model" | "sources" | "publishing" | "memory")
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
/**
 * A beat's step-1 settings (ADR 0052, ADR 0067): beat_profile.schema.json's Settings, copied so the web app's types come from this contract. A test fails if the two drift.
 */
export interface StepSettings {
/**
 * A voice preset's slug (prompts/voices/; ADR 0051).
 */
voice?: string
/**
 * A custom voice instead of a preset: 2 to 5 samples of writing the owner likes, drafted into a voice by voice-draft (ADR 0056, ADR 0057). Never with `voice`.
 * 
 * @minItems 2
 * @maxItems 5
 */
voice_samples?: [string, string]|[string, string, string]|[string, string, string, string]|[string, string, string, string, string]
audience?: string
/**
 * The owner's line in their own words; empty for neutral.
 */
editorial_line?: string
single_source_briefs?: boolean
auto_write?: boolean
humanize?: boolean
/**
 * beat.yaml research.depth (ADR 0060): quick, standard or deep. Never inferred.
 */
research_depth?: ("quick" | "standard" | "deep")
/**
 * beat.yaml research.perspectives (ADR 0060): which sides the perspective step looks from. Never inferred.
 */
research_perspectives?: ("full_picture" | "lean_to_line" | "mostly_our_side")
/**
 * When full sweeps run, as a 5-field cron.
 */
schedule?: string
max_stories_per_day?: number
fast_lane?: boolean
/**
 * beat.yaml fast_lane_minutes (ADR 0065, ADR 0066). Never inferred.
 */
fast_lane_minutes?: (5 | 15 | 30)
/**
 * beat.yaml timezone, an IANA name (ADR 0065, ADR 0066). Never inferred.
 */
timezone?: string
/**
 * beat.yaml quiet_hours (ADR 0065, ADR 0066). Never inferred.
 */
quiet_hours?: {
start: string
end: string
}
approval?: ("queue" | "auto_after_checks")
/**
 * beat.yaml breaking.approval (ADR 0064): queue (breaking stories always wait) or follow_beat. Never inferred.
 */
breaking_approval?: ("queue" | "follow_beat")
/**
 * @minItems 1
 */
publish?: [("site_markdown" | "x_thread" | "webhook"), ...(("site_markdown" | "x_thread" | "webhook"))[]]
}
/**
 * How a beat's voice came about (ADR 0067): a preset as it is, a preset edited by hand, a custom voice from samples, or one written by hand.
 */
export interface BeatVoice {
kind: ("preset" | "edited" | "custom" | "own")
/**
 * The preset, for preset and edited
 */
preset: (string | null)
}
/**
 * GET and POST /api/beats/{slug}/settings (ADR 0067): every step-1 setting, defaults filled in.
 */
export interface BeatSettingsPage {
/**
 * The beat's slug
 */
beat: string
/**
 * How the desk shows the beat
 */
name: string
settings: StepSettings
voice: BeatVoice
/**
 * Settings the beat holds in a form these can't show (written by hand): unset in settings, kept as written
 */
kept: string[]
/**
 * When the beat was last saved: send it back unchanged with a change, so the change never overwrites a save you haven't seen
 */
updated: string
}
/**
 * POST /api/beats/{slug}/settings (ADR 0067): every step-1 setting to save; one left out means its default.
 */
export interface BeatSettingsChange {
settings: StepSettings
/**
 * BeatSettingsPage.updated, as read
 */
updated: string
}
/**
 * The parts of a beat's sources.yaml the beat settings page edits (ADR 0067), copied from sources.schema.json; a test fails if they drift. Recorded posts and document folders are files, kept by the engine.
 */
export interface BeatSources {
x_watchlist?: {
handle: string
trust: ("high" | "medium" | "low")
}[]
rss?: {
url: string
trust: ("high" | "medium" | "low")
/**
 * Read each new item's article page on the feed's own site for its full text (ADR 0025). False keeps only the feed's headline and summary.
 */
full_text?: boolean
}[]
search_seeds?: string[]
}
/**
 * An entity as the beat settings page edits it (ADR 0067): entities.schema.json's Entity, copied; a test fails if they drift. data_key, its link to a fact row, travels with it, so renaming an entity keeps the link.
 */
export interface BeatEntity {
/**
 * kind/slug, e.g. person/maria-alvarez.
 */
id: string
name: string
aliases?: string[]
x_handles?: string[]
/**
 * Row id of this entity in the fact source.
 */
data_key?: (number | string)
}
/**
 * A beat's daily budgets (beat.schema.json's budget, copied; a test fails if they drift).
 */
export interface BeatBudget {
x_reads_per_day: number
llm_usd_per_day: number
/**
 * Web searches a day (full sweeps run each search seed). Unset or 0: no web search.
 */
searches_per_day?: number
}
/**
 * GET and POST /api/beats/{slug}/details (ADR 0067): the rest of a beat, as its files hold it.
 */
export interface BeatDetailsPage {
/**
 * The beat's slug
 */
beat: string
/**
 * How the desk shows the beat
 */
name: string
description: string
/**
 * news.md: scope, out of scope, what counts as news, story types
 */
news: string
sources: BeatSources
entities: BeatEntity[]
budget: BeatBudget
/**
 * When the beat was last saved: send it back unchanged with a change
 */
updated: string
/**
 * After a save: news.md changed, so the desk's evals are worth a run. Always false on a read.
 */
news_changed: boolean
}
/**
 * POST /api/beats/{slug}/details (ADR 0067): the rest of a beat, whole.
 */
export interface BeatDetailsChange {
/**
 * Checked as beat.yaml's name, only when it changed
 */
name: string
description: string
news: string
sources: BeatSources
entities: BeatEntity[]
budget: BeatBudget
/**
 * BeatDetailsPage.updated, as read
 */
updated: string
}
/**
 * A database connection's settings (ADR 0068): connection.schema.json, copied so the web app's types come from this contract; a test fails if the two drift. Never the secret.
 */
export interface DatabaseConnectionSettings {
/**
 * How the newsroom names it: a-z, 0-9 and _, starting with a letter.
 */
name: string
kind: ("sqlite" | "postgres")
/**
 * sqlite: the database file, an absolute path. Opened read-only; never created.
 */
path?: string
/**
 * postgres
 */
host?: string
/**
 * postgres; 5432 if unset
 */
port?: number
/**
 * postgres
 */
database?: string
/**
 * postgres: a read-only user, asked for and checked (Test)
 */
user?: string
/**
 * postgres: libpq's sslmode; prefer if unset
 */
sslmode?: ("disable" | "allow" | "prefer" | "require" | "verify-ca" | "verify-full")
/**
 * postgres: what settings.env holds for it: a password beside these fields, or the whole connection URL instead of them.
 */
secret?: ("password" | "url")
/**
 * Each night, re-run the database answers recent published stories rest on, and suggest a correction or follow-up for a person where one changed (ADR 0072). Off unless set (owner's decision, 2026-12-03).
 */
recheck?: boolean
}
/**
 * GET /api/connections: one of the newsroom's database connections. Its secret is never sent, only whether one is saved.
 */
export interface DatabaseConnection {
settings: DatabaseConnectionSettings
/**
 * Plain words: the file, or user@host:port/database, or 'a connection URL'
 */
where: string
/**
 * Postgres: a password or URL is there to use, saved or from the environment (never its value; stricter than showing its last four characters)
 */
secret_saved: boolean
/**
 * The beats attached to it (ADR 0069)
 */
beats: string[]
/**
 * Changes found in its structure that the owner hasn't reviewed (ADR 0072): until then, claims on what they touched go to a person
 */
to_review?: number
}
/**
 * A change found in a connection's structure (ADR 0072)
 */
export interface StructureChange {
/**
 * Send the newest one shown when marking changes reviewed
 */
id: number
found: string
/**
 * In plain words: 'retyped column members.ward'
 */
changes: string[]
/**
 * When the owner reviewed it; null while it's open
 */
reviewed?: (string | null)
}
/**
 * POST /api/connections/{name}/reviewed: the owner has reviewed the open changes up to `through`, the newest id they were shown; one found since stays open (ADR 0072)
 */
export interface ChangesReviewed {
through: number
}
/**
 * GET /api/desk/needs: something waiting for the owner that isn't a story, shown in Needs you (ADR 0072): a connection whose structure changed, unreviewed, or a correction or follow-up the nightly re-check suggests for a published story; or a follow-up lead memory found (ADR 0079). A lead's title and detail are our copy or scraped text: show as plain text.
 */
export interface Need {
kind: ("schema_changed" | "suggestion" | "lead")
title: string
detail: string
/**
 * A path on the desk where it's settled; empty for a lead with no story to open
 */
href: string
/**
 * Since when it has waited
 */
at: string
connection?: (string | null)
/**
 * A suggestion's id, to settle it
 */
suggestion?: (number | null)
/**
 * A lead's id, to settle it (ADR 0079)
 */
lead?: (number | null)
/**
 * change: new evidence says other than what we published; answer: it answers a question a story left open
 */
lead_kind?: ("change" | "answer" | null)
/**
 * The evidence a lead rests on
 */
evidence?: (string | null)
/**
 * A lead's beat
 */
beat?: (string | null)
}
/**
 * POST /api/leads/{id}/settle: done (used) or dismissed (ADR 0079); dismissing an answer reopens its question
 */
export interface LeadSettled {
how: ("done" | "dismissed")
}
/**
 * POST /api/stories/{id}/facts/record: the story's claims recorded again (#263); what's still unrecorded
 */
export interface FactsRecorded {
unrecorded: UnrecordedClaim[]
}
/**
 * POST /api/stories/{id}/claims/{position}/retract: why (ADR 0074). The story's copy isn't changed
 */
export interface RetractRequest {
reason: string
}
/**
 * GET /api/memory/search: one passage from memory with its labels (ADR 0075). title and snippet are stored text, model output or scraped: show as plain text
 */
export interface MemoryPassage {
/**
 * imported: past coverage brought in from a feed or folder, never checked by the verifier (ADR 0078)
 */
kind: ("story" | "notes" | "outline" | "question" | "evidence" | "fact" | "imported")
/**
 * The kept thing's own id: a story, an evidence item, a fact, an imported item
 */
ref: string
/**
 * Beat of origin
 */
beat: (string | null)
title: string
snippet: string
/**
 * When it was said or true
 */
as_of: (string | null)
stored_at: string
source: (string | null)
/**
 * The asking beat's own rating when it has one, else its beat of origin's
 */
trust: (string | null)
/**
 * Sources behind it when kept
 */
sourcing: (number | null)
claim_kind: (string | null)
cited: boolean
story_id: (string | null)
entities: string[]
/**
 * Which searches found it; meaning only when an embedding model is set (ADR 0076)
 */
found_by: ("keyword" | "entities" | "keyword+entity" | "meaning")[]
/**
 * Never counts as corroboration for the asking beat (ADR 0073)
 */
informs_only: boolean
/**
 * A fact a newer one replaced
 */
history: boolean
}
/**
 * POST /api/beats/{beat}/memory/import: past coverage from a feed (an http(s) URL or a local feed file) or a folder of Markdown, text and HTML files (ADR 0078)
 */
export interface CoverageImport {
source: string
}
/**
 * What an import kept, and anything it skipped and why
 */
export interface CoverageImported {
imported: number
problems: string[]
}
/**
 * POST /api/suggestions/{id}/settle: done (the person wrote the correction or follow-up) or dismissed
 */
export interface SuggestionSettled {
how: ("done" | "dismissed")
}
/**
 * POST /api/connections/{name}/recheck: the nightly re-check on or off (ADR 0072)
 */
export interface RecheckSwitch {
on: boolean
}
/**
 * POST /api/connections/{name}/test, and after an add: whether the connection is safe to use, why not, and what it can see. Never the secret.
 */
export interface DatabaseCheck {
ok: boolean
/**
 * Why it isn't safe to use yet
 */
problems: string[]
tables: string[]
/**
 * Worth knowing, never a reason to refuse
 */
notes: string[]
}
/**
 * POST /api/connections: a connection to keep, with its Postgres password or URL. The secret is saved in settings.env and never sent back, not even in a refusal.
 */
export interface DatabaseConnectionAdd {
settings: DatabaseConnectionSettings
secret?: (string | null)
}
/**
 * POST /api/connections: the connection as kept, its test, and for Postgres the SQL that makes a read-only user.
 */
export interface DatabaseConnectionAdded {
connection: DatabaseConnection
check: DatabaseCheck
/**
 * Postgres with a password: the SQL that makes a read-only user
 */
role_sql?: string
}
export interface ConnectionColumn {
name: string
type: string
nullable: boolean
primary_key: boolean
generated: boolean
comment?: (string | null)
/**
 * A column is off, never excluded
 */
state: ("usable" | "off" | "excluded" | "pending" | "hidden")
}
export interface ConnectionForeignKey {
columns: string[]
/**
 * The table it points at, by its full name (schema.table on Postgres)
 */
table: string
references: string[]
}
/**
 * A table or view of a connection, as last read: structure only, never a value, with what the owner's policy makes of it.
 */
export interface ConnectionTable {
/**
 * Its full name as the catalog gives it: schema.table on Postgres. What the owner's choices and a beat's are made by
 */
name: string
schema?: (string | null)
kind: ("table" | "view")
/**
 * The database's own estimate, if it has one
 */
rows?: (number | null)
comment?: (string | null)
/**
 * A view: the tables it reads; ["?"] if they can't be known
 */
reads?: (string[] | null)
columns: ConnectionColumn[]
foreign_keys: ConnectionForeignKey[]
state: UsageState
}
/**
 * Values from the owner's database: untrusted text, shown as text only, and passed to a model only as delimited data.
 */
export interface ConnectionSample {
table: string
column: string
values: string[]
/**
 * It has more distinct values than these
 */
more: boolean
min?: (string | null)
max?: (string | null)
failed?: (string | null)
}
export interface ConnectionSamples {
taken: string
columns: ConnectionSample[]
}
/**
 * A beat's access to a connection (ADR 0069): what it chose (both null: everything usable) and what it can read now, never more than the policy.
 */
export interface BeatConnectionAccess {
beat: string
connection: string
tables?: (string[] | null)
schemas?: (string[] | null)
/**
 * The tables it can read now
 */
usable: string[]
/**
 * What its choice leaves out, and why (after attaching)
 */
notes?: string[]
}
/**
 * GET /api/connections/{name}/detail, and the answer to every change on it: its structure as last read, the owner's usage policy over it, its latest samples of what's usable, and the beats that use it.
 */
export interface ConnectionDetail {
connection: DatabaseConnection
/**
 * When its structure was last read; null before the first read
 */
read?: (string | null)
sampling: boolean
tables: ConnectionTable[]
broken_joins: string[]
notes: string[]
samples?: (null | ConnectionSamples)
beats: BeatConnectionAccess[]
/**
 * After a check: what changed since the last one, in plain words; left out on a first read, with nothing to compare
 */
changes?: string[]
/**
 * Every change found in its structure, newest first, open ones unreviewed (ADR 0072)
 */
history?: StructureChange[]
}
/**
 * POST /api/connections/{name}/sampling
 */
export interface ConnectionSampling {
on: boolean
}
/**
 * POST /api/connections/{name}/table: include or exclude a table
 */
export interface ConnectionTableChoice {
table: string
included: boolean
}
/**
 * POST /api/connections/{name}/column: switch a column's sampling on or off
 */
export interface ConnectionColumnChoice {
/**
 * The table's full name and the column: table.column, or schema.table.column on Postgres
 */
column: string
on: boolean
}
/**
 * POST /api/connections/{name}/attach: let a beat use it, all of what's usable or only these
 */
export interface ConnectionAttach {
beat: string
tables?: (string[] | null)
schemas?: (string[] | null)
}
/**
 * POST /api/connections/{name}/detach
 */
export interface ConnectionDetach {
beat: string
}
/**
 * POST /api/connections/{name}/remove: the connection and its secret are gone.
 */
export interface DatabaseConnectionRemoved {
removed: true
}
/**
 * A redraft of a confirmed meaning, kept beside it for the owner to accept or dismiss: a confirmed meaning is never overwritten
 */
export interface SuggestedMeaning {
meaning?: (string | null)
unit?: (string | null)
null_means?: (string | null)
description?: (string | null)
kind?: (null | TableKind)
}
export interface ColumnMeaning {
name: string
/**
 * Plain words: 'date of birth', 'date of the fighter's most recent bout'
 */
meaning?: (string | null)
/**
 * kg, USD, minutes, or a code list's name
 */
unit?: (string | null)
/**
 * What an empty value means: 'still active', 'not recorded'
 */
null_means?: (string | null)
state: MeaningState
/**
 * Why it's ambiguous, shown first for review: 'two date columns, not sure which is which'
 */
flag?: (string | null)
suggested?: (null | SuggestedMeaning)
}
export interface TableMeaning {
/**
 * Its full name, as the catalog gives it: schema.table on Postgres
 */
name: string
description?: (string | null)
kind?: (null | TableKind)
/**
 * inferred: drafted, or dropped back after a schema change (shown dotted); confirmed: the owner's. Only confirmed meanings back a published verdict.
 */
state: ("inferred" | "confirmed")
flag?: (string | null)
suggested?: (null | SuggestedMeaning)
columns: ColumnMeaning[]
}
/**
 * A connection's data dictionary (ADR 0070): a copy of dictionary.schema.json, so the web app's types come from this contract; a test fails if the two drift.
 */
export interface Dictionary {
connection: string
/**
 * Bumped on every save; a save from an older one is refused
 */
version: number
tables: TableMeaning[]
/**
 * The owner's example claims with the SQL that checks each (ADR 0071, Vanna's third kind of context): each checked by the SQL checker before it's kept, and given to write-sql for a claim that shares its words
 * 
 * @maxItems 200
 */
examples?: ExampleClaim[]
}
/**
 * An example claim and the one plain SELECT that checks it, approved by the owner
 */
export interface ExampleClaim {
claim: string
sql: string
/**
 * The tables it reads, as the checker named them: a beat is given it only when it can see all of them
 */
tables: string[]
/**
 * Every column it reads, table.column
 */
reads: string[]
/**
 * Why it no longer holds (a column it reads was removed, say): a flagged example is never given to write-sql
 */
flag?: (string | null)
}
/**
 * GET /api/connections/{name}/dictionary, and the answer to every change of a meaning: the dictionary, and what waits for the owner's review, flagged first.
 */
export interface DictionaryPage {
dictionary: Dictionary
/**
 * table or table.column, flagged first, then suggestions, then inferred
 */
review: string[]
/**
 * After a draft: what the model left out, described without being shown, or quoted from the data
 */
notes?: string[]
}
/**
 * POST /api/connections/{name}/examples: add an example claim with the SQL that checks it (kept only once the SQL checker passes it), or remove one by its number as listed (counted from 1), from the version read (ADR 0071).
 */
export interface ExampleChange {
action: ("add" | "remove")
version: number
claim?: (string | null)
sql?: (string | null)
number?: (number | null)
}
/**
 * POST /api/connections/{name}/meaning: one change to one table's or column's meaning, made from the version read. edit: the owner's words, confirmed (a drafted entry's every drafted field restated); confirm: agree with what's there; accept or dismiss: a suggested change to a confirmed meaning.
 */
export interface MeaningChange {
/**
 * table or table.column (schema.table.column on Postgres)
 */
target: string
version: number
action: ("edit" | "confirm" | "accept" | "dismiss")
meaning?: (string | null)
unit?: (string | null)
null_means?: (string | null)
description?: (string | null)
kind?: (null | TableKind)
}
