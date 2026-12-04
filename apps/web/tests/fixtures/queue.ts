/** A made-up city-hall queue for the screen tests: no real outlet's text. */
import type { Beat, StoryDetail, StorySummary } from "../../src/lib/api-types";

export const CLEAN: StorySummary = {
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1A",
  beat: "city-hall",
  type: "breaking",
  status: "queued",
  headline: "Council delays transit budget vote to March 12",
  dek: "The plan cleared the Budget and Finance Committee 7-2 last week.",
  created: "2026-11-27T18:05:00Z",
  outcome: "pass",
  claims: { pass: 2, needs_review: 1, fail: 0 },
  sources: 2,
  problems: [],
  needs_human: ["a claim rests on one source that isn't high trust, or on web search"],
  writing: false,
  author: "agent",
};

export const BLOCKED: StorySummary = {
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1B",
  beat: "city-hall",
  type: "brief",
  status: "queued",
  headline: "Mayor calls the delay a victory for riders",
  dek: null,
  created: "2026-11-27T16:40:00Z",
  outcome: "block",
  claims: { pass: 1, needs_review: 0, fail: 1 },
  sources: 1,
  problems: ['claim "Alvarez called the delay a victory": nothing it cites supports it'],
  needs_human: [],
  writing: false,
  author: "agent",
};

export const DETAILS: Record<string, StoryDetail> = {
  [CLEAN.id]: {
    summary: CLEAN,
    story: {
      claims: [
        {
          text: "The full council vote on the transit budget moves to March 12",
          verdict: "pass",
          via: ["ev_council"],
        },
        {
          text: "The plan cleared the Budget and Finance Committee 7-2",
          verdict: "pass",
          via: ["ev_council", "ev_ledger", "q_7a1c0e3b9d2f4e62"],
        },
        { text: "Riders' groups asked for the delay", verdict: "needs_review", via: ["ev_ledger"] },
      ],
    },
    body: "The full council vote on the transit budget moves to March 12, the council said on Monday. The plan cleared the Budget and Finance Committee 7-2 last week.\n\nRiders' groups had asked for the delay, the City Ledger reported. Residents packed the hall.\n",
    sources: [
      {
        id: "ev_council",
        url: "https://x.com/CityCouncil/status/1",
        kind: "x_post",
        trust: "high",
        outlet: "@CityCouncil",
        title: null,
        published_at: "2026-11-24T14:00:00Z",
        text: "The full council vote on the transit budget moves to March 12. The plan cleared the committee 7-2 last week.",
      },
      {
        id: "ev_ledger",
        url: "https://ledger.example/transit-delay",
        kind: "article",
        trust: "medium",
        outlet: "City Ledger",
        title: "Transit vote pushed to March",
        published_at: "2026-11-24T16:00:00Z",
        text: "Riders' groups had asked for the delay.\n\nThe Budget and Finance Committee approved the plan 7-2.",
      },
    ],
    events: [{ at: "2026-11-27T18:05:00Z", status: "queued", note: {} }],
    research: {
      notes: {
        sources: [
          {
            id: "ev_council",
            takeaways: [
              {
                fact: "The council says the full vote on the transit budget moves to March 12.",
                quotes: ["The full council vote on the transit budget moves to March 12."],
              },
            ],
          },
          {
            id: "ev_ledger",
            takeaways: [
              {
                fact: "The City Ledger reports riders' groups had asked for the delay.",
                quotes: [],
              },
            ],
          },
          {
            id: "data:votes/5521",
            takeaways: [{ fact: "The committee passed the plan 7-2 on Nov. 17.", quotes: [] }],
          },
        ],
        summary:
          "The council and the vote record agree the plan cleared committee 7-2 and the full vote is now March 12. The Ledger adds that riders' groups asked for the delay. No source says why the date moved.",
        dropped_quotes: ["Riders won this round."],
        corroborated: ["ev_ledger"],
        corroboration_tried: true,
        questions: [
          { question: "Why was the full council vote moved to March 12?", answered: false },
          { question: "How did the committee vote?", answered: true },
        ],
      },
      outline: {
        lede: "The full council vote on the transit budget moves to March 12.",
        points: [
          { text: "The new date, from the council.", via: ["ev_council"] },
          {
            text: "The committee's 7-2 vote last week.",
            via: ["data:votes/5521", "ev_council", "q_5e1a0c3b9d2f4e61"],
            needs: ["How did each committee member vote on the transit budget?"],
          },
          { text: "Riders' groups asked for the delay, the Ledger reports.", via: ["ev_ledger"] },
        ],
      },
      labels: {
        ev_council: "@CityCouncil",
        ev_ledger: "City Ledger",
        "data:votes/5521": "votes 5521",
        q_5e1a0c3b9d2f4e61: "database answer",
        q_7a1c0e3b9d2f4e62: "database answer",
      },
    },
    data: [
      {
        kind: "researched",
        text: "How did each committee member vote on the transit budget?",
        label: "found",
        at: "2026-11-27T17:50:00Z",
        sql: "SELECT m.name, mv.choice FROM member_votes mv JOIN members m ON m.id = mv.member_id WHERE mv.vote_id = 5521",
        tries: ["no such column: mv.vote — use a column the tables list"],
        why: "",
        answer: {
          id: "q_5e1a0c3b9d2f4e61",
          connection: "hall",
          sql: "SELECT m.name, mv.choice FROM member_votes AS mv JOIN members AS m ON m.id = mv.member_id WHERE mv.vote_id = 5521 LIMIT 201",
          first_ran: "2026-11-27T17:50:00Z",
          last_ran: "2026-11-27T18:04:00Z",
          runs: 1,
          columns: ["members.name", "member_votes.choice"],
          rows: [
            ["Maria Alvarez", "yes"],
            ["Dev Okafor", "no"],
            ["Lena Brooks", "yes"],
          ],
          more: 0,
          truncated: false,
          scope: "only rows where member_votes.vote_id = 5521",
          as_checked: true,
          changed_since: false,
          meanings: [
            {
              column: "members.name",
              meaning: "the council member's full name",
              state: "confirmed",
            },
            { column: "member_votes.choice", meaning: "how the member voted", state: "inferred" },
            { column: "member_votes.vote_id", meaning: "", state: "none" },
          ],
        },
        span: "",
        rests_on: [],
        read_rows: false,
      },
      ...committeeVote("checked", "2026-11-27T18:01:00Z"),
      ...committeeVote("verified", "2026-11-27T18:03:00Z"),
      {
        kind: "checked",
        text: "Riders' groups had asked for the delay",
        label: "not_enough_info",
        at: "2026-11-27T18:02:00Z",
        sql: null,
        tries: [],
        why: "",
        answer: null,
        span: "",
        rests_on: [],
        read_rows: false,
      },
    ],
  },
  [BLOCKED.id]: {
    summary: BLOCKED,
    story: {
      claims: [
        {
          text: "Mayor Maria Alvarez wrote that riders deserve better",
          verdict: "pass",
          via: ["ev_mayor"],
        },
        { text: "Alvarez called the delay a victory", verdict: "fail", via: ["ev_mayor"] },
      ],
    },
    body: "Mayor Maria Alvarez wrote that riders deserve better than another delay. Alvarez called the delay a victory.\n",
    sources: [
      {
        id: "ev_mayor",
        url: "https://x.com/MayorAlvarez/status/2",
        kind: "x_post",
        trust: "high",
        outlet: "@MayorAlvarez",
        title: null,
        published_at: "2026-11-26T09:00:00Z",
        text: "Riders deserve better than another delay.",
      },
    ],
    events: [{ at: "2026-11-27T16:40:00Z", status: "queued", note: { blocked: true } }],
    research: null, // written before research was kept: the panel stays hidden
    data: [], // asked no database: the section stays hidden
  },
};

/** Every check passed and nothing needs a person: the one kind Today approves inline. */
export const READY: StorySummary = {
  ...CLEAN,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1C",
  beat: "transit",
  type: "follow_up",
  headline: "Library weekend hours restored",
  dek: null,
  created: "2026-11-27T15:10:00Z",
  claims: { pass: 3, needs_review: 0, fail: 0 },
  needs_human: [],
};

export const APPROVED: StorySummary = {
  ...READY,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1D",
  beat: "city-hall",
  status: "approved",
  headline: "Riders' groups ask to speak at the hearing",
  created: "2026-11-27T11:20:00Z",
};

export const PUBLISHED: StorySummary = {
  ...READY,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1E",
  beat: "city-hall",
  type: "brief",
  status: "published",
  headline: "Snow routes announced for the season",
  created: "2026-11-27T08:02:00Z",
};

export const BEATS: Beat[] = [
  {
    beat: "city-hall",
    name: "City Hall",
    description: "The council, the mayor and the budget.",
    approval: "queue",
    max_stories_per_day: 6,
    single_source_briefs: false,
  },
  {
    beat: "transit",
    name: "Transit",
    description: "",
    approval: "queue",
    max_stories_per_day: 4,
    single_source_briefs: true,
  },
];

/** The fixtures' evening, so "today" (UTC) is the day they were filed. */
export const NOW = new Date("2026-11-27T20:00:00Z");

/** Researched and outlined, waiting for Write article: a beat with auto-write off (ADR 0045). */
export const WAITING: StorySummary = {
  ...CLEAN,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1F",
  type: "breaking",
  status: "ready_to_write",
  headline: "The full council vote on the transit budget moves to March 12.",
  dek: null,
  created: "2026-11-27T19:30:00Z",
  outcome: null,
  claims: { pass: 0, needs_review: 0, fail: 0 },
  problems: [],
  needs_human: [],
};

/** Waiting since yesterday: its research is stale. */
export const STALE_WAITING: StorySummary = {
  ...WAITING,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1G",
  beat: "transit",
  type: "preview",
  headline: "Bus route 12 changes are up for a vote next week.",
  created: "2026-11-26T09:00:00Z",
};

const CLEAN_DETAIL = DETAILS[CLEAN.id] as StoryDetail;

DETAILS[WAITING.id] = {
  summary: WAITING,
  story: { claims: [] },
  body: "\n",
  sources: CLEAN_DETAIL.sources,
  events: [{ at: "2026-11-27T19:30:00Z", status: "ready_to_write", note: {} }],
  research: CLEAN_DETAIL.research,
  // The outline's need, answered from the database before anything was written
  data: CLEAN_DETAIL.data.filter((step) => step.kind === "researched"),
};

/** A person's own story (ADR 0046), queued for their approval: not fact-checked. */
export const YOURS: StorySummary = {
  ...WAITING,
  id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1H",
  status: "queued",
  author: "human",
  headline: "Transit vote moves to March 12, and riders want a say",
  dek: "The council's full vote is now in March.",
  claims: { pass: 0, needs_review: 2, fail: 0 },
};

DETAILS[YOURS.id] = {
  summary: YOURS,
  story: {
    claims: [
      { text: "The council's full vote is March 12", verdict: "needs_review", via: [] },
      { text: "Riders' groups asked for the delay", verdict: "needs_review", via: [] },
    ],
  },
  body: "The council's full vote on the transit budget is now March 12.\n\nRiders' groups asked for the delay, and they want a say at the hearing.\n",
  sources: CLEAN_DETAIL.sources,
  events: [{ at: "2026-11-27T19:50:00Z", status: "drafted_by_hand", note: {} }],
  research: CLEAN_DETAIL.research,
  data: [],
};

/** A committee vote checked against the beat's database, then read again by the verifier
 * (ADR 0071): what the verdict rests on, and the meanings of what it read. */
function committeeVote(kind: "checked" | "verified", at: string) {
  return [
    {
      kind,
      text: "The plan cleared the Budget and Finance Committee 7-2",
      label: "supported" as const,
      at,
      sql: "SELECT v.title, v.ayes, v.noes FROM votes v WHERE v.committee = 'Budget and Finance'",
      tries: [],
      why: "",
      answer: {
        id: "q_7a1c0e3b9d2f4e62",
        connection: "hall",
        sql: "SELECT v.title, v.ayes, v.noes FROM votes AS v WHERE v.committee = 'Budget and Finance' LIMIT 201",
        first_ran: "2026-11-27T18:01:00Z",
        last_ran: at,
        runs: 1,
        columns: ["votes.title", "votes.ayes", "votes.noes"],
        rows: [
          ["Library hours", "5", "4"],
          ["Transit budget", "7", "2"],
        ],
        more: 0,
        truncated: false,
        scope: "only rows where votes.committee = 'Budget and Finance'",
        as_checked: true,
        changed_since: false,
        meanings: [
          { column: "votes.title", meaning: "what was voted on", state: "confirmed" as const },
          { column: "votes.ayes", meaning: "members voting yes", state: "confirmed" as const },
          { column: "votes.noes", meaning: "members voting no", state: "inferred" as const },
        ],
      },
      span: "title: Transit budget; ayes: 7; noes: 2",
      rests_on: [2],
      read_rows: true,
    },
  ];
}

/** A published story's claims as the facts ledger holds them (ADR 0074): the date superseded by
 * a later story, the committee vote current with an earlier report on it, the riders' claim
 * retracted. */
export const NEWER = "st_01JD8K3Q5Z7X9V2B4N6M8P0R1J";
DETAILS[PUBLISHED.id] = {
  ...CLEAN_DETAIL,
  summary: PUBLISHED,
  story: { ...CLEAN_DETAIL.story, status: "published" },
  events: [{ at: "2026-11-27T08:02:00Z", status: "published", note: {} }],
  facts: [
    {
      position: 0,
      kind: "fact",
      entity: "event/transit-budget-vote",
      attribute: "date",
      value: "March 12",
      valid_at: "2026-11-24T14:00:00Z",
      state: "superseded",
      superseded_by: {
        story_id: NEWER,
        position: 0,
        kind: "fact",
        text: "The full council vote moves to March 19",
        value: "March 19",
        valid_at: "2026-11-28T09:00:00Z",
        state: "current",
      },
      retracted: null,
      history: [
        {
          story_id: NEWER,
          position: 0,
          kind: "fact",
          text: "The full council vote moves to March 19",
          value: "March 19",
          valid_at: "2026-11-28T09:00:00Z",
          state: "current",
        },
      ],
    },
    {
      position: 1,
      kind: "fact",
      entity: "event/transit-budget-vote",
      attribute: "committee_vote",
      value: "7-2",
      valid_at: "2026-11-24T16:00:00Z",
      state: "current",
      superseded_by: null,
      retracted: null,
      history: [
        {
          story_id: "st_01JD8K3Q5Z7X9V2B4N6M8P0R1K",
          position: 2,
          kind: "attributed",
          text: "A riders' group said the committee vote was 8-1",
          value: "8-1",
          valid_at: "2026-11-20T10:00:00Z",
          state: "current",
        },
      ],
    },
    {
      position: 2,
      kind: "attributed",
      entity: null,
      attribute: null,
      value: null,
      valid_at: "2026-11-24T16:00:00Z",
      state: "retracted",
      superseded_by: null,
      retracted: {
        at: "2026-11-27T15:00:00Z",
        by: "editor (web)",
        reason: "The Ledger corrected it",
      },
      history: [],
    },
  ],
};
