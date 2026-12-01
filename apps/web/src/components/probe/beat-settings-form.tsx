"use client";

import { type ReactNode, useEffect, useId, useState } from "react";
import { SectionHead } from "@/components/editorial";
import { FieldTextarea } from "@/components/field";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import type { BeatVoice, Voice } from "@/lib/api-types";
import {
  CHANNELS,
  type Channel,
  CUSTOM,
  DEFAULTS,
  DEPTHS,
  EVERY,
  KEPT,
  MAX_SAMPLES,
  MIN_SAMPLES,
  SIDES,
  type StepSettings,
  shown,
} from "@/lib/beat-settings";

/**
 * The beat's settings on step 1 of Add a beat (docs/beat-settings.md; ADR 0052): grouped, each
 * with its default already chosen. A form on the white page, never glass (style guide §5).
 * Only what the owner changes is theirs: the rest is worked out from the description, or keeps
 * its safe default.
 *
 * With `edit`, the same form changes a beat that exists (ADR 0067): the voice it has can be
 * kept, a voice from samples isn't offered (it needs a model call), and a setting the beat holds
 * in a form the form can't show is said to be kept as written, never shown as a default.
 */
export function BeatSettingsForm({
  settings,
  voices,
  disabled,
  onChange,
  edit,
}: {
  settings: StepSettings;
  voices: Voice[];
  disabled: boolean;
  onChange: (next: StepSettings) => void;
  /** The beat being changed: its voice, what it keeps as written, and its saved schedule. */
  edit?: { voice: BeatVoice; kept: string[]; schedule?: string };
}) {
  const kept = (key: keyof StepSettings) => edit?.kept.includes(key) ?? false;
  // A beat's own cron stays a choice, whatever is picked meanwhile.
  const own = edit?.schedule;
  const every =
    own && !EVERY.some((o) => o.value === own)
      ? [...EVERY, { value: own, label: `As set: ${own}` }]
      : EVERY;
  const set = <K extends keyof StepSettings>(key: K, value: StepSettings[K]) =>
    onChange({ ...settings, [key]: value });
  const voice = voices.find((v) => v.slug === shown(settings, "voice"));
  const channels = shown(settings, "publish");
  const here = useHere();
  return (
    <div className="flex flex-col gap-10">
      <Group label="Voice">
        <Row
          group
          label="How stories sound"
          help={
            edit
              ? "A preset replaces the beat's voice, rules and examples; its audience and editorial line stay."
              : "A preset is a whole voice, with its own rules and examples. Your own writing makes one from samples you paste. Left to the probe, the voice comes from your description."
          }
        >
          {(id) => (
            <RadioGroup
              aria-labelledby={`${id}-label`}
              aria-describedby={`${id}-help`}
              value={shown(settings, "voice")}
              onValueChange={(value) => set("voice", value)}
              disabled={disabled}
            >
              {!edit ? (
                <Choice id={`${id}-none`} value="" label="Let the probe decide" />
              ) : edit.voice.kind !== "preset" ? (
                <Choice id={`${id}-none`} value="" label={keepVoice(edit.voice, voices)} />
              ) : null}
              {offered(voices, edit?.voice).map((v) => (
                <Choice key={v.slug} id={`${id}-${v.slug}`} value={v.slug} label={v.name} />
              ))}
              {!edit ? (
                <Choice id={`${id}-custom`} value={CUSTOM} label="Your own writing" />
              ) : null}
            </RadioGroup>
          )}
        </Row>
        {shown(settings, "voice") === CUSTOM ? (
          <Samples
            samples={settings.voice_samples ?? []}
            disabled={disabled}
            onChange={(samples) => set("voice_samples", samples)}
          />
        ) : null}
        {voice ? (
          <p className="py-4 text-footnote text-muted-foreground">
            <span className="font-medium text-foreground">{voice.summary}</span>{" "}
            <span className="font-serif">For example: {voice.example}</span>
          </p>
        ) : null}
      </Group>

      <Group label="Angle">
        {kept("audience") ? (
          <Kept setting="audience" />
        ) : (
          <Row
            label="Who it's for"
            help={
              edit
                ? "Who the stories are for, in the beat's house style."
                : "Left empty, it's worked out from your description."
            }
          >
            {(id) => (
              <Input
                id={id}
                aria-describedby={`${id}-help`}
                value={settings.audience ?? ""}
                maxLength={300}
                placeholder="Readers who follow the council closely"
                onChange={(event) => set("audience", event.target.value)}
                disabled={disabled}
              />
            )}
          </Row>
        )}
        {kept("editorial_line") ? (
          <Kept setting="editorial_line" />
        ) : (
          <Row
            label="Editorial line"
            help="Your stance in your own words. Left empty, stories stay neutral. The fact-check is the same either way."
          >
            {(id) => (
              <FieldTextarea
                id={id}
                aria-describedby={`${id}-help`}
                value={settings.editorial_line ?? ""}
                maxLength={600}
                rows={2}
                placeholder="Neutral: report what happened and who said it."
                onChange={(event) => set("editorial_line", event.target.value)}
                disabled={disabled}
              />
            )}
          </Row>
        )}
      </Group>

      <Group label="Writing">
        <Toggle
          label="Write stories on their own"
          help="Off: each story stops after its research and outline, and waits for you."
          checked={shown(settings, "auto_write")}
          onChange={(checked) => set("auto_write", checked)}
          disabled={disabled}
        />
        <Toggle
          label="Take out AI tells"
          help="A line edit for drafts that read as machine-written, before the fact-check."
          checked={shown(settings, "humanize")}
          onChange={(checked) => set("humanize", checked)}
          disabled={disabled}
        />
        <Toggle
          label="Short stories from one outlet"
          help="One medium-trust outlet makes a brief that always waits for you."
          checked={shown(settings, "single_source_briefs")}
          onChange={(checked) => set("single_source_briefs", checked)}
          disabled={disabled}
        />
      </Group>

      <Group label="Research">
        <Row
          group
          label="How much research"
          help="Before a story is written. Deeper means more model calls and searches, inside the beat's budget."
        >
          {(id) => (
            <RadioGroup
              aria-labelledby={`${id}-label`}
              aria-describedby={`${id}-help`}
              value={shown(settings, "research_depth")}
              onValueChange={(value) =>
                set("research_depth", value as StepSettings["research_depth"])
              }
              disabled={disabled}
            >
              {DEPTHS.map((o) => (
                <Choice key={o.value} id={`${id}-${o.value}`} value={o.value} label={o.label} />
              ))}
            </RadioGroup>
          )}
        </Row>
        {shown(settings, "research_depth") === "deep" ? (
          <Row
            group
            label="Sides to look from"
            help="Whatever you choose, the research looks for the response of anyone a story makes a claim against."
          >
            {(id) => (
              <RadioGroup
                aria-labelledby={`${id}-label`}
                aria-describedby={`${id}-help`}
                value={shown(settings, "research_perspectives")}
                onValueChange={(value) =>
                  set("research_perspectives", value as StepSettings["research_perspectives"])
                }
                disabled={disabled}
              >
                {SIDES.map((o) => (
                  <Choice key={o.value} id={`${id}-${o.value}`} value={o.value} label={o.label} />
                ))}
              </RadioGroup>
            )}
          </Row>
        ) : null}
      </Group>

      <Group label="Cadence">
        {kept("schedule") ? (
          <Kept setting="schedule" />
        ) : (
          <Row group label="Look for news" help="How often a full sweep runs.">
            {(id) => (
              <RadioGroup
                aria-labelledby={`${id}-label`}
                aria-describedby={`${id}-help`}
                value={shown(settings, "schedule")}
                onValueChange={(value) => set("schedule", value)}
                disabled={disabled}
              >
                {every.map((o, i) => (
                  <Choice key={o.value} id={`${id}-every-${i}`} value={o.value} label={o.label} />
                ))}
              </RadioGroup>
            )}
          </Row>
        )}
        {kept("max_stories_per_day") ? (
          <Kept setting="max_stories_per_day" />
        ) : (
          <Row label="Stories a day" help="The most the desk writes in a day, 1 to 50.">
            {(id) => (
              <StoriesPerDay
                id={id}
                value={shown(settings, "max_stories_per_day")}
                disabled={disabled}
                onChange={(n) => set("max_stories_per_day", n)}
              />
            )}
          </Row>
        )}
        <Toggle
          label="Fast lane for breaking news"
          help="Checks the accounts you watch between sweeps."
          checked={shown(settings, "fast_lane")}
          onChange={(checked) => set("fast_lane", checked)}
          disabled={disabled}
        />
        {shown(settings, "fast_lane") ? (
          <Row group label="How often" help="Shorter catches news sooner and spends more X reads.">
            {(id) => (
              <RadioGroup
                aria-labelledby={`${id}-label`}
                aria-describedby={`${id}-help`}
                value={String(shown(settings, "fast_lane_minutes"))}
                onValueChange={(value) =>
                  set("fast_lane_minutes", Number(value) as StepSettings["fast_lane_minutes"])
                }
                disabled={disabled}
              >
                {[5, 15, 30].map((m) => (
                  <Choice
                    key={m}
                    id={`${id}-${m}`}
                    value={String(m)}
                    label={`Every ${m} minutes`}
                  />
                ))}
              </RadioGroup>
            )}
          </Row>
        ) : null}
        <Row
          label="Time zone"
          help="The schedule and quiet hours follow it. An IANA name, like Europe/London; UTC if left empty."
        >
          {(id) => (
            <div className="flex w-full flex-col gap-2">
              <Input
                id={id}
                aria-describedby={`${id}-help`}
                value={settings.timezone ?? ""}
                maxLength={64}
                autoCapitalize="off"
                autoCorrect="off"
                spellCheck={false}
                placeholder="UTC"
                onChange={(event) => set("timezone", event.target.value)}
                disabled={disabled}
              />
              {here && here !== (settings.timezone ?? "") ? (
                <div className="flex">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={disabled}
                    onClick={() => set("timezone", here)}
                  >
                    Use {here}
                  </Button>
                </div>
              ) : null}
            </div>
          )}
        </Row>
        <Toggle
          label="Quiet hours"
          help="No sweeps in this window, in the beat's time zone; one due inside it waits for the end."
          checked={settings.quiet_hours !== undefined}
          onChange={(checked) =>
            onChange(
              checked
                ? { ...settings, quiet_hours: DEFAULTS.quiet_hours }
                : { ...settings, quiet_hours: undefined },
            )
          }
          disabled={disabled}
        />
        {settings.quiet_hours ? (
          <Row label="From and to" help="It may run past midnight: from late evening to morning.">
            {(id) => (
              <div className="flex items-center gap-2">
                <Input
                  id={id}
                  type="time"
                  aria-label="Quiet from"
                  aria-describedby={`${id}-help`}
                  value={settings.quiet_hours?.start ?? ""}
                  onChange={(event) =>
                    set("quiet_hours", {
                      start: event.target.value,
                      end: settings.quiet_hours?.end ?? "",
                    })
                  }
                  disabled={disabled}
                />
                <span className="text-footnote text-muted-foreground">to</span>
                <Input
                  type="time"
                  aria-label="Quiet until"
                  aria-describedby={`${id}-help`}
                  value={settings.quiet_hours?.end ?? ""}
                  onChange={(event) =>
                    set("quiet_hours", {
                      start: settings.quiet_hours?.start ?? "",
                      end: event.target.value,
                    })
                  }
                  disabled={disabled}
                />
              </div>
            )}
          </Row>
        ) : null}
      </Group>

      <Group label="Publishing">
        <Row
          group
          label="Approval"
          help="Nothing publishes without passing the fact-check or your approval."
        >
          {(id) => (
            <RadioGroup
              aria-labelledby={`${id}-label`}
              aria-describedby={`${id}-help`}
              value={shown(settings, "approval")}
              onValueChange={(value) => set("approval", value as StepSettings["approval"])}
              disabled={disabled}
            >
              <Choice id={`${id}-queue`} value="queue" label="I approve everything" />
              <Choice
                id={`${id}-auto`}
                value="auto_after_checks"
                label="Publish clean stories, I approve the rest"
              />
            </RadioGroup>
          )}
        </Row>
        {shown(settings, "approval") === "auto_after_checks" ? (
          <Row
            group
            label="Breaking stories"
            help="They rest on the earliest reports, so by default they always wait for you, even when clean stories publish on their own."
          >
            {(id) => (
              <RadioGroup
                aria-labelledby={`${id}-label`}
                aria-describedby={`${id}-help`}
                value={shown(settings, "breaking_approval")}
                onValueChange={(value) =>
                  set("breaking_approval", value as StepSettings["breaking_approval"])
                }
                disabled={disabled}
              >
                <Choice id={`${id}-queue`} value="queue" label="Always wait for me" />
                <Choice id={`${id}-follow`} value="follow_beat" label="Follow the approval above" />
              </RadioGroup>
            )}
          </Row>
        ) : null}
        {kept("publish") ? (
          <Kept setting="publish" />
        ) : (
          <Row
            group
            label="Where approved stories go"
            help="Each channel needs its keys in Settings. At least one stays ticked."
          >
            {(id) => (
              <fieldset
                aria-labelledby={`${id}-label`}
                aria-describedby={`${id}-help`}
                className="flex flex-col gap-3"
              >
                {CHANNELS.map((c) => (
                  <div key={c.value} className="flex items-center gap-3">
                    <Checkbox
                      id={`${id}-${c.value}`}
                      checked={channels.includes(c.value)}
                      disabled={disabled || (channels.length === 1 && channels.includes(c.value))}
                      onCheckedChange={(checked) =>
                        set(
                          "publish",
                          checked
                            ? [...channels, c.value]
                            : channels.filter((x: Channel) => x !== c.value),
                        )
                      }
                    />
                    <label htmlFor={`${id}-${c.value}`} className="text-body">
                      {c.label}
                    </label>
                  </div>
                ))}
              </fieldset>
            )}
          </Row>
        )}
      </Group>
    </div>
  );
}

/** The presets to offer: the beat's own preset always among them, even if the list didn't load. */
function offered(voices: Voice[], voice?: BeatVoice): { slug: string; name: string }[] {
  const own = voice?.kind === "preset" ? voice.preset : null;
  return own && !voices.some((v) => v.slug === own)
    ? [...voices, { slug: own, name: own }]
    : voices;
}

/** The voice the beat has, when it isn't a preset as it is: kept unless a preset is chosen. */
function keepVoice(voice: BeatVoice, voices: Voice[]): string {
  const name = voices.find((v) => v.slug === voice.preset)?.name ?? voice.preset;
  if (voice.kind === "edited") return `Keep ${name}, as edited`;
  if (voice.kind === "custom") return "Keep the voice from your samples";
  return "Keep the beat's own voice";
}

/** A setting the beat holds in a form this form can't show, such as a long line written by hand
 * (ADR 0067): kept exactly as it is, never shown as a default it doesn't have. */
function Kept({ setting }: { setting: keyof typeof KEPT }) {
  return (
    <Row
      group
      label={KEPT[setting] ?? setting}
      help="Written by hand in the beat's files, in a form this page can't show, so it's kept as it is."
    >
      {() => <span className="text-body text-muted-foreground">Kept as written</span>}
    </Row>
  );
}

export function Group({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <SectionHead id={id} label={label} />
      {children}
    </section>
  );
}

/** A setting as a ruled row: its label and one line of help, then its control (as Settings).
 * The control takes the row's id; a group of choices is named by the label's id. */
export function Row({
  label,
  help,
  group = false,
  children,
}: {
  label: string;
  help: string;
  /** a group of choices: named by its label's id, with no single control to point at */
  group?: boolean;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  const Label = group ? "span" : "label";
  return (
    <div className="hairline grid grid-cols-1 gap-3 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,20rem)] md:gap-10">
      <div className="flex min-w-0 flex-col gap-1">
        <Label
          htmlFor={group ? undefined : id}
          id={`${id}-label`}
          className="text-body font-medium"
        >
          {label}
        </Label>
        <p id={`${id}-help`} className="text-footnote text-muted-foreground">
          {help}
        </p>
      </div>
      <div className="flex min-w-0 items-center">{children(id)}</div>
    </div>
  );
}

function Toggle({
  label,
  help,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  help: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <Row label={label} help={help}>
      {(id) => (
        <Checkbox
          id={id}
          checked={checked}
          onCheckedChange={(value) => onChange(value === true)}
          disabled={disabled}
        />
      )}
    </Row>
  );
}

export function Choice({ id, value, label }: { id: string; value: string; label: string }) {
  return (
    <div className="flex items-center gap-3">
      <RadioGroupItem id={id} value={value} />
      <label htmlFor={id} className="text-body">
        {label}
      </label>
    </div>
  );
}

/** A number box that keeps whatever is typed, so a digit can be deleted or added; a whole number
 * from 1 to 50 becomes the setting, and leaving the box shows the setting again. */
function StoriesPerDay({
  id,
  value,
  disabled,
  onChange,
}: {
  id: string;
  value: number;
  disabled: boolean;
  onChange: (n: number) => void;
}) {
  const [text, setText] = useState(String(value));
  return (
    <Input
      id={id}
      aria-describedby={`${id}-help`}
      type="number"
      inputMode="numeric"
      min={1}
      max={50}
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        const n = Number(event.target.value);
        if (event.target.value !== "" && Number.isInteger(n) && n >= 1 && n <= 50) onChange(n);
      }}
      onBlur={() => setText(String(value))}
      disabled={disabled}
    />
  );
}

/** A custom voice's samples (ADR 0057): 2 to 5 pieces of writing the owner likes, pasted. */
function Samples({
  samples,
  disabled,
  onChange,
}: {
  samples: string[];
  disabled: boolean;
  onChange: (samples: string[]) => void;
}) {
  const boxes =
    samples.length >= MIN_SAMPLES ? samples : [...samples, "", ""].slice(0, MIN_SAMPLES);
  const put = (i: number, text: string) => onChange(boxes.map((s, j) => (j === i ? text : s)));
  const id = useId();
  return (
    <div className="hairline flex flex-col gap-4 py-4">
      <p id={`${id}-hint`} className="text-footnote text-muted-foreground">
        Paste {MIN_SAMPLES} to {MAX_SAMPLES} pieces of writing you like: your own, or your
        outlet&apos;s. They show the voice and are never a source, and the fact-check stops a story
        that copies six words in a row from them.
      </p>
      {boxes.map((text, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the boxes are positions, not items
        <div key={i} className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <label htmlFor={`${id}-${i}`} className="text-body font-medium">
              Sample {i + 1}
            </label>
            {boxes.length > MIN_SAMPLES ? (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={disabled}
                aria-label={`Remove sample ${i + 1}`}
                onClick={() => onChange(boxes.filter((_, j) => j !== i))}
              >
                Remove
              </Button>
            ) : null}
          </div>
          <FieldTextarea
            id={`${id}-${i}`}
            aria-describedby={`${id}-hint`}
            value={text}
            rows={4}
            disabled={disabled}
            onChange={(event) => put(i, event.target.value)}
          />
        </div>
      ))}
      {boxes.length < MAX_SAMPLES ? (
        <div className="flex">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={disabled}
            onClick={() => onChange([...boxes, ""])}
          >
            Add another sample
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** This computer's time zone, offered on step 1 (ADR 0066); read once on the client. */
function useHere(): string {
  const [here, setHere] = useState("");
  useEffect(() => {
    try {
      setHere(Intl.DateTimeFormat().resolvedOptions().timeZone ?? "");
    } catch {
      setHere("");
    }
  }, []);
  return here;
}
