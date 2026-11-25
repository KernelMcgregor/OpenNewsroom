# 1. Record architecture decisions

Date: 2026-11-25

## Status
Accepted

## Context
Decisions about this project are made across many sessions, often with AI coding agents. Without a record, agents and contributors re-open settled questions or drift from the spec.

## Decision
Every significant decision gets a short ADR in `docs/adr/`, numbered in order, with Context, Decision and Consequences. When a decision changes the spec, `docs/spec.md` is updated in the same change.

## Consequences
Agents read the ADRs alongside the spec before planning. Reversing a decision means writing a new ADR that supersedes the old one.
