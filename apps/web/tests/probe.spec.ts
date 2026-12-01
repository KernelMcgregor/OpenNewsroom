import { expect, type Page, test } from "@playwright/test";
import type { Voice } from "../src/lib/api-types";
import type { Probe, ProbeExample, ProbeSetting, ProbeSlot } from "../src/lib/probe-types";
import { API, mockApi, shoot } from "./mock-api";

/** A made-up beat: a local cycling club's racing calendar. */
function slots(confirmed: string[] = []): ProbeSlot[] {
  const slot = (name: string, label: string, sentences: string[], required = true) => ({
    name,
    label,
    required,
    state: confirmed.includes(name) ? "confirmed" : sentences.length ? "inferred" : "empty",
    confidence: sentences.length ? 0.6 : 0,
    sentences,
  });
  return [
    slot("name_pitch", "Name and pitch", [
      "Hill Club Racing: the club's races, results and riders.",
    ]),
    slot("scope_in", "Covers", ["Club races and time trials."]),
    slot("scope_out", "Leaves out", []),
    slot("sources", "Sources", ["The club's own account, at medium trust."]),
    slot("editorial_line", "Editorial line", [], false),
  ] as ProbeSlot[];
}

const EXAMPLES: ProbeExample[] = [
  {
    id: "ex1",
    kind: "real",
    headline: "Club hill climb moves to Sunday",
    source: "@HillClub",
    url: "https://x.com/HillClub/status/1",
    published_at: "2026-11-27T09:00:00Z",
    excerpt: "The hill climb moves to Sunday because of the forecast.",
    reaction: null,
    reasons: [],
  },
  {
    id: "ex2",
    kind: "hypothetical",
    headline: "A new frame sponsor for the club team",
    source: null,
    url: null,
    published_at: null,
    excerpt: null,
    reaction: null,
    reasons: [],
  },
];

const SETTINGS: ProbeSetting[] = [
  { name: "voice", sentence: "The voice comes from the description and answers.", chosen: false },
  {
    name: "auto_write",
    sentence: "Stories are written as soon as they're researched.",
    chosen: false,
  },
  {
    name: "humanize",
    sentence: "Drafts with AI tells get a line edit before checking.",
    chosen: false,
  },
  {
    name: "research",
    sentence: "A story with only one outlet, none high trust, may get one search for a second.",
    chosen: false,
  },
  { name: "approval", sentence: "Every story waits for your approval.", chosen: false },
  { name: "publish", sentence: "Approved stories go to the site.", chosen: false },
];

const VOICES: Voice[] = [
  {
    slug: "wire",
    name: "Wire",
    summary: "Plain, fast, third person.",
    example: "The club moved its hill climb to Sunday after a poor forecast, the secretary said.",
    point_of_view: "third",
    opinion: "none",
    version: "aaaaaaaaaaaa",
  },
];

async function mockProbe(page: Page) {
  await mockApi(page, []);
  const sent: { path: string; body: unknown }[] = [];
  let probe: Probe = {
    id: "pr_1",
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    status: "asking",
    asked: 0,
    max_questions: 8,
    answered: [],
    question: {
      id: "q1",
      slot: "scope_out",
      mode: "open",
      text: "What should this beat never cover?",
      chips: ["Pro racing", "Gear reviews"],
    },
    slots: slots(),
    settings: SETTINGS,
    publishes_alone: false,
    examples: [],
    beat: null,
    problems: [],
  };
  await page.route(`${API}/voices`, (route) => route.fulfill({ json: VOICES }));
  await page.route(`${API}/probes**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST") {
      sent.push({ path, body: request.postDataJSON() });
      if (path === "/api/probes") {
        // The owner's step-1 choices, said back as the API would (ADR 0053).
        const chosen = (request.postDataJSON() as { settings?: { approval?: string } }).settings;
        if (chosen?.approval === "auto_after_checks") {
          probe = {
            ...probe,
            publishes_alone: true,
            settings: probe.settings.map((s) =>
              s.name === "approval"
                ? {
                    ...s,
                    chosen: true,
                    sentence:
                      "Clean, well-sourced stories publish on their own; you approve the rest.",
                  }
                : s,
            ),
          };
        }
      } else if (path.endsWith("/answers")) {
        const said = request.postDataJSON() as { answer: string };
        probe = {
          ...probe,
          answered: [
            ...probe.answered,
            { question: probe.question?.text ?? "", answer: said.answer },
          ],
          asked: probe.asked + 1,
          question: {
            id: "q2",
            slot: "sources",
            mode: "confirm",
            text: "Is the club's account the one to trust on results?",
            chips: ["Yes", "Only the results page"],
          },
          slots: probe.slots.map((s) =>
            s.name === "scope_out" ? { ...s, state: "asked", sentences: ["Pro racing."] } : s,
          ),
        };
      } else if (path.endsWith("/enough")) {
        // Questions end in example stories; reacting ends in the playback.
        probe =
          probe.status === "asking"
            ? { ...probe, status: "reacting", question: null, examples: EXAMPLES }
            : { ...probe, status: "playback" };
      } else if (path.endsWith("/reactions")) {
        const body = request.postDataJSON() as {
          example_id: string;
          reaction: string;
          reasons: string[];
        };
        probe = {
          ...probe,
          examples: probe.examples.map((e) =>
            e.id === body.example_id
              ? { ...e, reaction: body.reaction as "cover", reasons: body.reasons }
              : e,
          ),
        };
      } else if (path.endsWith("/edits")) {
        probe = {
          ...probe,
          slots: probe.slots.map((s) =>
            s.name === "scope_in"
              ? {
                  ...s,
                  state: "confirmed",
                  sentences: ["Club races, time trials and the hill climb."],
                }
              : s,
          ),
        };
      } else if (path.endsWith("/confirm")) {
        probe = { ...probe, status: "confirmed", beat: "hill-club-racing" };
      }
    }
    return route.fulfill({ json: probe });
  });
  return sent;
}

test("adding a beat: name it, answer, play back, confirm", async ({ page }) => {
  test.slow(); // the whole flow, four steps and two dozen actions; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Add a beat" }).click();
  await expect(page.getByRole("heading", { name: "Add a beat", level: 1 })).toBeVisible();
  const start = page.getByRole("button", { name: "Start" });
  await expect(start).toBeDisabled();
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await shoot(page, "probe-name");
  await start.click();
  await expect(page).toHaveURL(/\/beats\/new\?probe=pr_1/);
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  await expect(page.getByText("Question 1", { exact: true })).toBeVisible();
  await expect(page.getByText(/of about/)).toHaveCount(0);
  // What the beat has become so far fills the rail beside it; a guess is marked as one.
  const understood = page.getByRole("region", { name: "What I understand" });
  await expect(understood).toContainText("Club races and time trials.");
  await expect(understood.getByText("(a guess)").first()).toBeAttached();
  await expect(page.getByText("Choose all that apply.")).toBeVisible();
  await shoot(page, "probe-question");
  const answer = page.getByRole("button", { name: "Answer", exact: true });
  await expect(answer).toBeDisabled();
  await page.getByText("Pro racing", { exact: true }).click();
  await expect(page.getByRole("checkbox", { name: "Pro racing" })).toBeChecked();
  await answer.click();
  await expect(page.getByText("Is the club's account the one to trust on results?")).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Yes" })).not.toBeChecked();
  // What was asked and answered stays on the page.
  const answers = page.getByRole("region", { name: "Your answers" });
  await expect(answers).toContainText("What should this beat never cover?");
  await expect(answers).toContainText("Pro racing");
  await page.getByLabel("In your own words").fill("Yes, and the results page");
  await page.getByRole("button", { name: "Answer", exact: true }).click();
  await page.getByRole("button", { name: /That's enough/ }).click();
  // Example stories: a real one and a labelled hypothetical, never presented as news.
  await expect(page.getByRole("heading", { name: "Would you cover these?" })).toBeVisible();
  await expect(page.getByText("Hypothetical, not news")).toBeVisible();
  await page.getByRole("button", { name: "Cover it" }).first().click();
  await page.getByRole("button", { name: "Right people" }).click();
  await shoot(page, "probe-react");
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText("1 of 2")).toBeVisible();
  await page.getByRole("button", { name: "That's enough" }).click();
  await expect(page.getByRole("heading", { name: "Here's what I understood" })).toBeVisible();
  await page.getByRole("button", { name: "Edit Covers" }).click();
  await page.getByLabel("Correct Covers").fill("Club races, time trials and the hill climb.");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Club races, time trials and the hill climb.")).toBeVisible();
  await shoot(page, "probe-playback");
  await page.getByRole("button", { name: "Confirm and create the beat" }).click();
  await expect(page.getByRole("heading", { name: "Ready" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open Hill Club Racing" })).toHaveAttribute(
    "href",
    "/?beat=hill-club-racing",
  );
  expect(sent.map((s) => s.path)).toEqual([
    "/api/probes",
    "/api/probes/pr_1/answers",
    "/api/probes/pr_1/answers",
    "/api/probes/pr_1/enough",
    "/api/probes/pr_1/reactions",
    "/api/probes/pr_1/enough",
    "/api/probes/pr_1/edits",
    "/api/probes/pr_1/confirm",
  ]);
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
  });
  expect(sent[1]?.body).toEqual({ question_id: "q1", answer: "Pro racing" });
  expect(sent[4]?.body).toEqual({
    example_id: "ex1",
    reaction: "cover",
    reasons: ["Right people"],
  });
  expect(sent[6]?.body).toEqual({
    slot: "scope_in",
    text: "Club races, time trials and the hill climb.",
  });
});

test("a probe picks up where it was after a reload", async ({ page }) => {
  await mockProbe(page);
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
});

test("when the model can't be reached, the page says so and keeps what was typed", async ({
  page,
}) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  await mockApi(page, []);
  await page.route(`${API}/probes`, (route) =>
    route.fulfill({ status: 502, json: { detail: "The model didn't answer: try again." } }),
  );
  await page.goto("/beats/new");
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("The model didn't answer: try again.")).toBeVisible();
  await expect(page.getByLabel("Name it")).toHaveValue("Hill Club Racing");
});

test("Add a beat works at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockProbe(page);
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(overflow).toBe(false);
  await shoot(page, "probe-phone");
});

test("a probe whose first question failed can ask again", async ({ page }) => {
  await mockApi(page, []);
  const failed = {
    id: "pr_2",
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    status: "asking",
    asked: 0,
    max_questions: 8,
    question: null,
    answered: [],
    examples: [],
    slots: slots(),
    settings: SETTINGS,
    publishes_alone: false,
    beat: null,
    problems: ["The model couldn't write the first question; try again."],
  };
  await page.route(`${API}/probes/pr_2**`, (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          json: {
            ...failed,
            problems: [],
            question: { id: "q1", slot: "scope_out", mode: "open", text: "What's out?", chips: [] },
          },
        })
      : route.fulfill({ json: failed }),
  );
  await page.goto("/beats/new?probe=pr_2");
  await expect(page.getByText("couldn't write the first question")).toBeVisible();
  await page.getByRole("button", { name: "Ask again" }).click();
  await expect(page.getByText("What's out?")).toBeVisible();
});

test("a failed edit keeps the owner's text, and problems say to confirm again", async ({
  page,
}) => {
  await mockProbe(page);
  await page.goto("/beats/new?probe=pr_1");
  await page.getByRole("button", { name: /That's enough/ }).click();
  await page.getByRole("button", { name: "That's enough" }).click();
  await page.route(`${API}/probes/pr_1/edits`, (route) =>
    route.fulfill({ status: 502, json: { detail: "The model couldn't answer." } }),
  );
  await page.getByRole("button", { name: "Edit Covers" }).click();
  await page.getByLabel("Correct Covers").fill("Club races and the hill climb.");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("The model couldn't answer.")).toBeVisible();
  await expect(page.getByLabel("Correct Covers")).toHaveValue("Club races and the hill climb.");
  await page.route(`${API}/probes/pr_1/confirm`, (route) =>
    route.fulfill({
      json: {
        id: "pr_1",
        name: "Hill Club Racing",
        description: "Our cycling club's racing.",
        status: "playback",
        asked: 1,
        max_questions: 8,
        question: null,
        answered: [],
        examples: [],
        slots: slots(),
        settings: SETTINGS,
        publishes_alone: false,
        beat: null,
        problems: ["audience_voice: required slot is empty"],
      },
    }),
  );
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Confirm and create the beat" }).click();
  await expect(page.getByText("Not ready yet: fix these, then confirm again")).toBeVisible();
  await expect(page.getByText("audience_voice: required slot is empty")).toBeVisible();
});

test("ticked lines and your own words go together, and the wait is visible", async ({ page }) => {
  const sent = await mockProbe(page);
  await page.route(`${API}/probes/pr_1/answers`, async (route) => {
    sent.push({ path: "/api/probes/pr_1/answers", body: route.request().postDataJSON() });
    await new Promise((done) => setTimeout(done, 1500)); // a model takes a while
    await route.fulfill({ status: 502, json: { detail: "The model couldn't answer." } });
  });
  await page.goto("/beats/new?probe=pr_1");
  await page.getByText("Pro racing", { exact: true }).click();
  await page.getByText("Gear reviews", { exact: true }).click();
  await page.getByLabel("In your own words").fill("and club politics");
  await page.getByRole("button", { name: "Answer", exact: true }).click();
  const working = page.getByRole("status").filter({ hasText: "writing the next question" });
  await expect(working).toBeVisible();
  await expect(working).toContainText(/\ds/);
  await shoot(page, "probe-working");
  await expect(page.getByText("The model couldn't answer.")).toBeVisible();
  expect(sent.at(-1)?.body).toEqual({
    question_id: "q1",
    answer: "Pro racing; Gear reviews; and club politics",
  });
});

test("step 1's settings start at their defaults, and only what you change is sent", async ({
  page,
}) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/beats/new");
  const form = page.getByRole("region", { name: "Voice" });
  await expect(form.getByRole("radio", { name: "Let the probe decide" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Write stories on their own" })).toBeChecked();
  await expect(page.getByRole("radio", { name: "I approve everything" })).toBeChecked();
  // The site is always somewhere to go: its box can't be cleared while it's the only one.
  await expect(page.getByRole("checkbox", { name: "The site" })).toBeDisabled();
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await form.getByRole("radio", { name: "Wire" }).click();
  await expect(form).toContainText("the secretary said");
  await page.getByLabel("Who it's for").fill("  Club members  ");
  // The number can be typed over a digit at a time; out of range, the last good one stands.
  const perDay = page.getByLabel("Stories a day");
  await perDay.press("Backspace");
  await expect(perDay).toHaveValue("");
  await perDay.pressSequentially("12");
  await perDay.press("0");
  await perDay.blur();
  await expect(perDay).toHaveValue("12");
  await page.getByRole("checkbox", { name: "Write stories on their own" }).click();
  await page.getByRole("radio", { name: "Publish clean stories, I approve the rest" }).click();
  await page.getByRole("checkbox", { name: "An X thread" }).click();
  await shoot(page, "probe-name-settings");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    settings: {
      voice: "wire",
      audience: "Club members",
      auto_write: false,
      max_stories_per_day: 12,
      approval: "auto_after_checks",
      publish: ["site_markdown", "x_thread"],
    },
  });
  // The rail says each setting, and marks the ones left at their default.
  const understood = page.getByRole("region", { name: "What I understand" });
  await expect(understood).toContainText("publish on their own");
  await expect(understood).toContainText("Approved stories go to the site. (default)");
  // The playback says them too, and its footer follows the approval choice.
  await page.getByRole("button", { name: /That's enough/ }).click();
  await page.getByRole("button", { name: "That's enough" }).click();
  const settings = page.getByRole("region", { name: "Settings" });
  await expect(settings).toContainText("publish on their own");
  await expect(page.getByText("Every story still waits for you to approve it.")).toHaveCount(0);
  await expect(
    page
      .getByText("Clean, well-sourced stories publish on their own; you approve the rest.")
      .last(),
  ).toBeVisible();
  await shoot(page, "probe-playback-settings");
  // The beat's last screen says the same.
  await page.getByRole("button", { name: "Confirm and create the beat" }).click();
  await expect(page.getByRole("heading", { name: "Ready" })).toBeVisible();
  await expect(page.getByText("any that don't publish on their own")).toBeVisible();
  await expect(page.getByText("each one waits for you in Needs you")).toHaveCount(0);
});

test("without the voice presets, step 1 still starts", async ({ page }) => {
  await mockProbe(page);
  await page.route(`${API}/voices`, (route) => route.fulfill({ status: 500, json: {} }));
  await page.goto("/beats/new");
  await expect(page.getByRole("radio", { name: "Let the probe decide" })).toBeChecked();
  await expect(page.getByRole("radio", { name: "Wire" })).toHaveCount(0);
});

const LONG_SAMPLE =
  "I went to the hearing expecting a fight, and I got one. The council spent two hours on a " +
  "bike lane that costs less than the coffee budget. That tells you something about priorities.";

const OTHER_SAMPLE =
  "The library board will meet on Tuesday to vote on a new branch schedule, according to its " +
  "agenda. The change would cut Sunday hours at two branches, the board said in a notice.";

test("your own writing: pasted samples are sent instead of a preset", async ({ page }) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/beats/new");
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await page.getByRole("radio", { name: "Your own writing" }).click();
  const start = page.getByRole("button", { name: "Start" });
  await expect(start).toBeDisabled();
  await expect(page.getByText("Paste at least 2 samples of writing.")).toBeVisible();
  await page.getByRole("textbox", { name: "Sample 1" }).fill(LONG_SAMPLE);
  await page.getByRole("textbox", { name: "Sample 2" }).fill("A short one.");
  await expect(page.getByText(/about 60 words between them/)).toBeVisible();
  await page.getByRole("button", { name: "Add another sample" }).click();
  await page.getByRole("textbox", { name: "Sample 3" }).fill(OTHER_SAMPLE);
  await page.getByRole("button", { name: "Remove sample 2" }).click();
  await expect(page.getByRole("textbox", { name: "Sample 3" })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Sample 2" })).toHaveValue(OTHER_SAMPLE);
  await expect(start).toBeEnabled();
  await shoot(page, "probe-name-samples");
  await start.click();
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    settings: { voice_samples: [LONG_SAMPLE, OTHER_SAMPLE] }, // the short one removed
  });
});

test("a voice question takes exactly one of its choices", async ({ page }) => {
  const sent = await mockProbe(page);
  const choice = {
    id: "pr_3",
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    status: "asking",
    asked: 0,
    max_questions: 8,
    answered: [],
    question: {
      id: "q1",
      slot: "audience_voice",
      mode: "choice",
      text: 'Your samples use "I" in some places and not others. Should stories be written in the first person or the third?',
      chips: ["First person", "Third person"],
    },
    slots: slots(),
    settings: SETTINGS,
    publishes_alone: false,
    examples: [],
    beat: null,
    problems: [],
  };
  await page.route(`${API}/probes/pr_3**`, (route) => {
    if (route.request().method() === "POST") {
      sent.push({ path: "/api/probes/pr_3/answers", body: route.request().postDataJSON() });
    }
    return route.fulfill({ json: choice });
  });
  await page.goto("/beats/new?probe=pr_3");
  await expect(page.getByText("Choose one.")).toBeVisible();
  await expect(page.getByLabel("In your own words")).toHaveCount(0);
  await page.getByText("First person", { exact: true }).click();
  await page.getByText("Third person", { exact: true }).click();
  await expect(page.getByRole("radio", { name: "First person" })).not.toBeChecked();
  await expect(page.getByRole("radio", { name: "Third person" })).toBeChecked();
  await shoot(page, "probe-voice-choice");
  await page.getByRole("button", { name: "Answer", exact: true }).click();
  await expect.poll(() => sent.at(-1)?.body).toEqual({ question_id: "q1", answer: "Third person" });
});

test("research depth on step 1: the sides appear at Deep and both are sent", async ({ page }) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/beats/new");
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await expect(page.getByRole("radio", { name: /Standard/ })).toBeChecked();
  await expect(page.getByText("Sides to look from")).toHaveCount(0);
  await page.getByRole("radio", { name: /Deep/ }).click();
  await page.getByRole("radio", { name: "The sides our line cares about first" }).click();
  await shoot(page, "probe-name-research");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    settings: { research_depth: "deep", research_perspectives: "lean_to_line" },
  });
});

test("breaking stories' approval shows only when clean stories publish alone", async ({ page }) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/beats/new");
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await expect(page.getByText("Breaking stories", { exact: true })).toHaveCount(0);
  await page.getByRole("radio", { name: "Publish clean stories, I approve the rest" }).click();
  await expect(page.getByRole("radio", { name: "Always wait for me" })).toBeChecked();
  await page.getByRole("radio", { name: "Follow the approval above" }).click();
  await shoot(page, "probe-name-breaking");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    settings: { approval: "auto_after_checks", breaking_approval: "follow_beat" },
  });
});

test("the cadence on step 1: interval, time zone and quiet hours", async ({ page }) => {
  test.slow(); // step 1 is a long form; tight under parallel workers
  const sent = await mockProbe(page);
  await page.goto("/beats/new");
  await page.getByLabel("Name it").fill("Hill Club Racing");
  await page.getByLabel("Describe your beat in your own words").fill("Our cycling club's racing.");
  await expect(page.getByRole("radio", { name: "Every 5 minutes" })).toHaveCount(0);
  await page.getByRole("checkbox", { name: "Fast lane for breaking news" }).click();
  await page.getByRole("radio", { name: "Every 5 minutes" }).click();
  await page.getByLabel("Time zone").fill("Europe/London");
  await page.getByRole("checkbox", { name: "Quiet hours" }).click();
  await expect(page.getByLabel("Quiet from")).toHaveValue("23:00");
  await page.getByLabel("Quiet until").fill("06:30");
  await shoot(page, "probe-name-cadence");
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("What should this beat never cover?")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    name: "Hill Club Racing",
    description: "Our cycling club's racing.",
    settings: {
      fast_lane: true,
      fast_lane_minutes: 5,
      timezone: "Europe/London",
      quiet_hours: { start: "23:00", end: "06:30" },
    },
  });
});
