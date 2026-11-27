# 13. Threads are assigned in code

Date: 2026-11-26

## Status
Accepted

## Context
The spec's dedupe rule says a candidate that matches an existing thread becomes a follow-up or an update to that thread, never a new standalone story. Slice 4 left threads to the desk's `follows` answer, so a model could still pitch a second standalone story on a running storyline. Entity kinds are free-form (`kind/slug`), so the engine can't assume which ones are storylines.

## Decision
- A beat pack names its storyline entities in `beat.yaml` `thread_kinds` (default `[event]`; `[]` turns threads off). This keeps the engine topic-agnostic: a sports pack might use `game`, a company pack `deal`.
- A candidate naming one of those entities belongs to that entity's thread, `thread/<kind>-<slug>`. When it names several, the one with our most recent story wins; with no story on any of them, the first by thread id.
- The pipeline applies the rule after the desk, in code. When the thread already has a story that wasn't rejected or blocked by the verifier, a pitch becomes a follow-up of the thread's latest story, and a follow-up naming a story off the thread is pointed at the thread's latest; a follow-up of an older story on the same thread is the desk's call and stands. A `breaking` pitch is retyped `follow_up`; a preview, recap or stat feature keeps its type (the spec's "follow-up or update"). The followed story is always in the writer's coverage, even when newer stories pushed it off the list. The desk can still skip. The `planned` event records the thread and why the decision changed.
- A story saved without a thread (before this change, or under different `thread_kinds`) counts as being on the thread its own entities anchor, so old coverage still turns new pitches into follow-ups.
- A new story with no thread entity gets no thread. A follow-up of it inherits the thread of the story it follows, if any.
- The desk prompt is unchanged, so no eval run is needed.

## Consequences
- A running storyline can't fork into duplicate standalone stories, whatever the model says.
- `merged` (folding a candidate into an existing story instead of writing a follow-up) is still not built. A candidate on a thread is either a follow-up or skipped.
- A story that is queued (not blocked) anchors its thread until a person rejects it. If they do, a follow-up already written against it still names it in `related`; approval doesn't re-check that yet.
- Each anchor entity is its own thread. A pack that models a storyline's stages as separate events (a vote, then a council vote) gets one thread per stage; packs that want one storyline should name one entity for it.
- Coverage still has no time window, so a thread never goes stale. That comes with the spec's "past N days" retrieval.
