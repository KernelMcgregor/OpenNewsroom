"use client";

import { type ReactNode, useEffect, useId, useState } from "react";
import { FieldTextarea } from "@/components/field";
import { Choice, Group, Row } from "@/components/probe/beat-settings-form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RadioGroup } from "@/components/ui/radio-group";
import type { BeatEntity } from "@/lib/api-types";
import { type Details, entityId, items, TRUSTS, type Trust } from "@/lib/beat-details";

/**
 * The rest of a beat on its settings page (ADR 0067): what it's called, what counts as news,
 * where it looks, who it's about and what it may spend. A form on the white page, never glass
 * (style guide §5), in the same ruled rows as the settings. Recorded posts and document folders
 * are files, kept by the engine; an entity's link to its fact row travels with it unseen.
 */
export function BeatDetailsForm({
  details,
  known,
  disabled,
  onChange,
}: {
  details: Details;
  /** The entity ids the beat was read with: theirs are kept as they are, whatever the name. */
  known: string[];
  disabled: boolean;
  onChange: (next: Details) => void;
}) {
  const set = (patch: Partial<Details>) => onChange({ ...details, ...patch });
  const sources = details.sources;
  const watch = sources.x_watchlist ?? [];
  const feeds = sources.rss ?? [];
  const seeds = sources.search_seeds ?? [];
  return (
    <div className="flex flex-col gap-10">
      <Group label="The beat">
        <Row label="Beat name" help="How the desk shows the beat.">
          {(id) => (
            <Input
              id={id}
              aria-describedby={`${id}-help`}
              value={details.name}
              maxLength={80}
              onChange={(event) => set({ name: event.target.value })}
              disabled={disabled}
            />
          )}
        </Row>
        <Row label="Description" help="One line on what it covers.">
          {(id) => (
            <FieldTextarea
              id={id}
              aria-describedby={`${id}-help`}
              value={details.description}
              maxLength={500}
              rows={2}
              onChange={(event) => set({ description: event.target.value })}
              disabled={disabled}
            />
          )}
        </Row>
        <Block
          label="What counts as news"
          help="Scope, what's out, the rules and the story types: the desk reads this before every story. Markdown."
        >
          {(id) => (
            <FieldTextarea
              id={id}
              aria-describedby={`${id}-help`}
              value={details.news}
              rows={12}
              onChange={(event) => set({ news: event.target.value })}
              disabled={disabled}
            />
          )}
        </Block>
      </Group>

      <Group label="Sources">
        <Block
          group
          label="X accounts to watch"
          help="Trust decides what counts as a second source: high only for accounts whose word you'd print."
        >
          {() => (
            <List
              add="Add an account"
              disabled={disabled}
              onAdd={() =>
                set({
                  sources: { ...sources, x_watchlist: [...watch, { handle: "", trust: "medium" }] },
                })
              }
            >
              {watch.map((w, i) => (
                <Line
                  // biome-ignore lint/suspicious/noArrayIndexKey: rows are positions while typed
                  key={i}
                  remove={`Remove ${w.handle || "this account"}`}
                  disabled={disabled}
                  onRemove={() =>
                    set({ sources: { ...sources, x_watchlist: watch.filter((_, j) => j !== i) } })
                  }
                >
                  <Input
                    aria-label="Account to watch"
                    value={w.handle}
                    placeholder="@handle"
                    autoCapitalize="off"
                    spellCheck={false}
                    onChange={(event) =>
                      set({
                        sources: {
                          ...sources,
                          x_watchlist: watch.map((x, j) =>
                            j === i ? { ...x, handle: event.target.value } : x,
                          ),
                        },
                      })
                    }
                    disabled={disabled}
                  />
                  <TrustChoice
                    of={w.handle || "this account"}
                    value={w.trust}
                    disabled={disabled}
                    onChange={(trust) =>
                      set({
                        sources: {
                          ...sources,
                          x_watchlist: watch.map((x, j) => (j === i ? { ...x, trust } : x)),
                        },
                      })
                    }
                  />
                </Line>
              ))}
            </List>
          )}
        </Block>
        <Block group label="Feeds" help="RSS or Atom feeds, read on every sweep.">
          {() => (
            <List
              add="Add a feed"
              disabled={disabled}
              onAdd={() =>
                set({ sources: { ...sources, rss: [...feeds, { url: "", trust: "medium" }] } })
              }
            >
              {feeds.map((f, i) => (
                <Line
                  // biome-ignore lint/suspicious/noArrayIndexKey: rows are positions while typed
                  key={i}
                  remove={`Remove ${f.url || "this feed"}`}
                  disabled={disabled}
                  onRemove={() =>
                    set({ sources: { ...sources, rss: feeds.filter((_, j) => j !== i) } })
                  }
                >
                  <Input
                    aria-label="Feed address"
                    value={f.url}
                    placeholder="https://"
                    type="url"
                    onChange={(event) =>
                      set({
                        sources: {
                          ...sources,
                          rss: feeds.map((x, j) =>
                            j === i ? { ...x, url: event.target.value } : x,
                          ),
                        },
                      })
                    }
                    disabled={disabled}
                  />
                  <TrustChoice
                    of={f.url || "this feed"}
                    value={f.trust}
                    disabled={disabled}
                    onChange={(trust) =>
                      set({
                        sources: {
                          ...sources,
                          rss: feeds.map((x, j) => (j === i ? { ...x, trust } : x)),
                        },
                      })
                    }
                  />
                </Line>
              ))}
            </List>
          )}
        </Block>
        <Block
          group
          label="Search terms"
          help="Searched on every full sweep, inside the search budget."
        >
          {() => (
            <List
              add="Add a search term"
              disabled={disabled}
              onAdd={() => set({ sources: { ...sources, search_seeds: [...seeds, ""] } })}
            >
              {seeds.map((s, i) => (
                <Line
                  // biome-ignore lint/suspicious/noArrayIndexKey: rows are positions while typed
                  key={i}
                  remove={`Remove ${s || "this search term"}`}
                  disabled={disabled}
                  onRemove={() =>
                    set({ sources: { ...sources, search_seeds: seeds.filter((_, j) => j !== i) } })
                  }
                >
                  <Input
                    aria-label="Search term"
                    value={s}
                    onChange={(event) =>
                      set({
                        sources: {
                          ...sources,
                          search_seeds: seeds.map((x, j) => (j === i ? event.target.value : x)),
                        },
                      })
                    }
                    disabled={disabled}
                  />
                </Line>
              ))}
            </List>
          )}
        </Block>
      </Group>

      <Group label="Who and what it covers">
        <Block
          group
          label="People, organisations and events"
          help="Names and aliases find them in what the desk reads, and tie stories about them together. Keep aliases distinctive: a bare common word matches too much."
        >
          {() => (
            <List
              add="Add one"
              disabled={disabled}
              onAdd={() => set({ entities: [...details.entities, { id: "", name: "" }] })}
            >
              {details.entities.map((e, i) => (
                <EntityRow
                  // biome-ignore lint/suspicious/noArrayIndexKey: rows are positions while typed
                  key={i}
                  entity={e}
                  added={!known.includes(e.id)}
                  disabled={disabled}
                  onChange={(next) =>
                    set({ entities: details.entities.map((x, j) => (j === i ? next : x)) })
                  }
                  onRemove={() => set({ entities: details.entities.filter((_, j) => j !== i) })}
                />
              ))}
            </List>
          )}
        </Block>
      </Group>

      <Group label="Budgets">
        <Row label="X reads a day" help="Posts read from X a day. About $0.005 each.">
          {(id) => (
            <Amount
              id={id}
              value={details.budget.x_reads_per_day}
              disabled={disabled}
              onChange={(n) => set({ budget: { ...details.budget, x_reads_per_day: n } })}
            />
          )}
        </Row>
        <Row label="Model dollars a day" help="What the beat may spend on model calls a day.">
          {(id) => (
            <Amount
              id={id}
              value={details.budget.llm_usd_per_day}
              decimals
              disabled={disabled}
              onChange={(n) => set({ budget: { ...details.budget, llm_usd_per_day: n } })}
            />
          )}
        </Row>
        <Row label="Web searches a day" help="0 turns web search off for this beat.">
          {(id) => (
            <Amount
              id={id}
              value={details.budget.searches_per_day ?? 0}
              disabled={disabled}
              onChange={(n) => set({ budget: { ...details.budget, searches_per_day: n } })}
            />
          )}
        </Row>
      </Group>
    </div>
  );
}

/** A setting too wide for a row's control column: its label and help, then the control below. */
function Block({
  label,
  help,
  group = false,
  children,
}: {
  label: string;
  help: string;
  /** a list of controls: a group named by the label, with no single control to point at */
  group?: boolean;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  const Label = group ? "span" : "label";
  return (
    <div className="hairline flex flex-col gap-3 py-4">
      <div className="flex flex-col gap-1">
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
      {group ? (
        <fieldset aria-labelledby={`${id}-label`} aria-describedby={`${id}-help`}>
          {children(id)}
        </fieldset>
      ) : (
        children(id)
      )}
    </div>
  );
}

function List({
  add,
  disabled,
  onAdd,
  children,
}: {
  add: string;
  disabled: boolean;
  onAdd: () => void;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3">
      {children}
      <div className="flex">
        <Button type="button" size="sm" variant="ghost" disabled={disabled} onClick={onAdd}>
          {add}
        </Button>
      </div>
    </div>
  );
}

function Line({
  remove,
  disabled,
  onRemove,
  children,
}: {
  remove: string;
  disabled: boolean;
  onRemove: () => void;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-center sm:gap-4">
        {children}
      </div>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        aria-label={remove}
        disabled={disabled}
        onClick={onRemove}
      >
        Remove
      </Button>
    </div>
  );
}

function TrustChoice({
  of,
  value,
  disabled,
  onChange,
}: {
  of: string;
  value: Trust;
  disabled: boolean;
  onChange: (trust: Trust) => void;
}) {
  const id = useId();
  return (
    <RadioGroup
      aria-label={`Trust in ${of}`}
      value={value}
      onValueChange={(v) => onChange(v as Trust)}
      disabled={disabled}
      className="flex shrink-0 flex-row gap-4"
    >
      {TRUSTS.map((t) => (
        <Choice key={t.value} id={`${id}-${t.value}`} value={t.value} label={t.label} />
      ))}
    </RadioGroup>
  );
}

/** One entity: its name, id, aliases and handles. Lists are typed comma-separated and kept as
 * typed until the box is left, so a comma can be typed before the next name. */
function EntityRow({
  entity,
  added,
  disabled,
  onChange,
  onRemove,
}: {
  entity: BeatEntity;
  /** added on this page: its id follows its name until set by hand. An entity the beat has
   * keeps its id, since stories, threads and memory refer to it. */
  added: boolean;
  disabled: boolean;
  onChange: (next: BeatEntity) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const [aliases, setAliases] = useState((entity.aliases ?? []).join(", "));
  const [handles, setHandles] = useState((entity.x_handles ?? []).join(", "));
  // Put back from outside (Undo changes, a save): show the entity's lists as they now are.
  useEffect(() => {
    setAliases((typed) =>
      same(typed, entity.aliases) ? typed : (entity.aliases ?? []).join(", "),
    );
  }, [entity.aliases]);
  useEffect(() => {
    setHandles((typed) =>
      same(typed, entity.x_handles) ? typed : (entity.x_handles ?? []).join(", "),
    );
  }, [entity.x_handles]);
  const label = entity.name || entity.id || "this one";
  return (
    <fieldset aria-label={label} className="hairline grid grid-cols-1 gap-3 pb-4 sm:grid-cols-2">
      <Field id={`${id}-name`} label="Name">
        <Input
          id={`${id}-name`}
          value={entity.name}
          onChange={(event) => {
            const name = event.target.value;
            // A new one's id follows its name until it's set by hand.
            const auto =
              added && (entity.id === "" || entity.id === entityId(kindOf(entity.id), entity.name));
            onChange({
              ...entity,
              name,
              ...(auto ? { id: entityId(kindOf(entity.id), name) } : {}),
            });
          }}
          disabled={disabled}
        />
      </Field>
      <Field id={`${id}-id`} label="Id (kind/name)">
        <Input
          id={`${id}-id`}
          value={entity.id}
          placeholder="person/maria-alvarez"
          autoCapitalize="off"
          spellCheck={false}
          onChange={(event) => onChange({ ...entity, id: event.target.value })}
          disabled={disabled}
        />
      </Field>
      <Field id={`${id}-aliases`} label="Also called">
        <Input
          id={`${id}-aliases`}
          value={aliases}
          placeholder="Comma-separated"
          onChange={(event) => {
            setAliases(event.target.value);
            onChange({ ...entity, aliases: items(event.target.value) });
          }}
          onBlur={() => setAliases((entity.aliases ?? []).join(", "))}
          disabled={disabled}
        />
      </Field>
      <Field id={`${id}-handles`} label="X handles">
        <Input
          id={`${id}-handles`}
          value={handles}
          placeholder="@handle, comma-separated"
          autoCapitalize="off"
          spellCheck={false}
          onChange={(event) => {
            setHandles(event.target.value);
            onChange({ ...entity, x_handles: items(event.target.value) });
          }}
          onBlur={() => setHandles((entity.x_handles ?? []).join(", "))}
          disabled={disabled}
        />
      </Field>
      <div className="flex sm:col-span-2">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-label={`Remove ${label}`}
          disabled={disabled}
          onClick={onRemove}
        >
          Remove
        </Button>
      </div>
    </fieldset>
  );
}

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-footnote text-muted-foreground">
        {label}
      </label>
      {children}
    </div>
  );
}

/** Whether what's typed reads as this list. */
function same(typed: string, list: string[] | undefined): boolean {
  return items(typed).join("\n") === (list ?? []).join("\n");
}

/** The kind part of an id, "person" by default for a new one. */
function kindOf(id: string): string {
  return id.split("/")[0] || "person";
}

/** A number box that keeps whatever is typed; a valid amount becomes the value, and leaving the
 * box shows the value again. */
function Amount({
  id,
  value,
  decimals = false,
  disabled,
  onChange,
}: {
  id: string;
  value: number;
  decimals?: boolean;
  disabled: boolean;
  onChange: (n: number) => void;
}) {
  const [text, setText] = useState(String(value));
  // Put back from outside (Undo changes, a save, a reload): show the amount as it now is.
  useEffect(() => {
    setText((typed) => (Number(typed) === value && typed !== "" ? typed : String(value)));
  }, [value]);
  return (
    <Input
      id={id}
      aria-describedby={`${id}-help`}
      type="number"
      inputMode={decimals ? "decimal" : "numeric"}
      min={0}
      step={decimals ? "any" : "1"}
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        const n = event.target.value === "" ? Number.NaN : Number(event.target.value);
        // A bad amount goes up too, so the form says so and holds Save, never saving the old one.
        onChange(n >= 0 && (decimals || Number.isInteger(n)) ? n : Number.NaN);
      }}
      disabled={disabled}
    />
  );
}
