"use client";

import { useState } from "react";
import { Dot, SectionHead } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import type {
  ClaudeCodeStatus,
  ConnectionCheck,
  SettingField,
  SettingGroup,
} from "@/lib/api-types";
import {
  type Backend,
  backendOf,
  changes,
  type Drafts,
  isShown,
  missingModelNames,
  placeholderOf,
  startOf,
} from "@/lib/settings";

function FieldRow({
  field,
  backend,
  draft,
  busy,
  onDraft,
  onClear,
}: {
  field: SettingField;
  backend: Backend;
  draft: string | undefined;
  busy: boolean;
  onDraft: (value: string) => void;
  onClear: () => void;
}) {
  const id = `setting-${field.key}`;
  const helpId = `${id}-help`;
  return (
    <div className="hairline grid grid-cols-1 gap-3 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,22rem)] md:gap-10">
      <div className="flex min-w-0 flex-col gap-1">
        {field.kind === "choice" ? (
          <span id={id} className="text-body font-medium">
            {field.label}
          </span>
        ) : (
          <label htmlFor={id} className="text-body font-medium">
            {field.label}
          </label>
        )}
        <p id={helpId} className="text-footnote text-muted-foreground">
          {field.help}
        </p>
        {field.source === "environment" ? (
          <p className="text-footnote text-status-review-text">
            Set by your environment, which wins over what you save here.
          </p>
        ) : null}
      </div>
      <div className="flex min-w-0 items-center gap-3">
        {field.kind === "choice" ? (
          <RadioGroup
            aria-labelledby={id}
            aria-describedby={helpId}
            value={draft ?? field.value ?? field.options?.[0]?.value ?? ""}
            onValueChange={onDraft}
            disabled={busy}
          >
            {(field.options ?? []).map((option) => (
              <div key={option.value} className="flex items-center gap-3">
                <RadioGroupItem id={`${id}-${option.value}`} value={option.value} />
                <label htmlFor={`${id}-${option.value}`} className="text-body">
                  {option.label}
                </label>
              </div>
            ))}
          </RadioGroup>
        ) : (
          <Input
            id={id}
            aria-describedby={helpId}
            type={field.secret ? "password" : field.kind === "url" ? "url" : "text"}
            autoComplete={field.secret ? "new-password" : "off"}
            spellCheck={false}
            maxLength={2048}
            value={draft ?? startOf(field)}
            placeholder={placeholderOf(field, backend)}
            onChange={(event) => onDraft(event.target.value)}
            disabled={busy}
          />
        )}
        {field.secret && field.source === "saved" ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={onClear}
            aria-label={`Clear ${field.label}`}
          >
            Clear
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** The Model section's line on Claude Code: found, or how to get it. */
function ClaudeCodeLine({ status }: { status: ClaudeCodeStatus }) {
  return (
    <p className="flex items-start gap-2 text-footnote">
      <Dot tone={status.installed ? "verified" : "review"} className="mt-1.5" />
      {status.installed ? (
        <span>
          Claude Code is installed
          {status.path ? <span className="text-muted-foreground"> at {status.path}</span> : null}.
          It runs on your own login: if it isn't logged in, run{" "}
          <code className="rounded bg-muted px-1">claude</code> in a terminal once.
        </span>
      ) : (
        <span>
          Claude Code isn't installed. Get it from{" "}
          <a
            href="https://claude.com/claude-code"
            target="_blank"
            rel="noreferrer"
            className="text-pane-accent-text underline-offset-4 hover:underline"
          >
            claude.com/claude-code
          </a>
          , run <code className="rounded bg-muted px-1">claude</code> once to log in, then restart
          the desk. Or choose An API key.
        </span>
      )}
    </p>
  );
}

/**
 * One group of settings under a section rule (§10): a row per setting, and one Save for the
 * section that sends only what changed. The Model section also shows Claude Code's status and
 * a connection test.
 */
export function SettingsSection({
  group,
  claudeCode,
  onSave,
  onTest,
}: {
  group: SettingGroup;
  claudeCode: ClaudeCodeStatus;
  onSave: (values: Drafts, done: string) => Promise<string | null>;
  onTest?: () => Promise<ConnectionCheck>;
}) {
  const [drafts, setDrafts] = useState<Drafts>({});
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<ConnectionCheck | null>(null);
  const backend = backendOf(group.fields, drafts);
  const pending = changes(group.fields, drafts, backend);
  const dirty = Object.keys(pending).length > 0;
  const isModel = group.id === "model";
  const missing = isModel && backend === "litellm" ? missingModelNames(group.fields, drafts) : [];

  async function save(values: Drafts, done: string) {
    setBusy(true);
    setProblem(null);
    const failure = await onSave(values, done);
    setBusy(false);
    if (failure === null) {
      setDrafts({});
      setResult(null);
    } else {
      setProblem(failure);
    }
  }

  async function test() {
    if (!onTest) return;
    setTesting(true);
    setResult(null);
    try {
      setResult(await onTest());
    } catch (failure) {
      setResult({ ok: false, message: failure instanceof Error ? failure.message : "Failed." });
    } finally {
      setTesting(false);
    }
  }

  return (
    <section aria-labelledby={`settings-${group.id}`} className="mt-10 first:mt-7">
      <SectionHead id={`settings-${group.id}`} label={group.label} />
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (dirty && !busy) save(pending, `${group.label} saved.`);
        }}
      >
        {group.fields
          .filter((field) => isShown(field, backend))
          .map((field) => (
            <FieldRow
              key={field.key}
              field={field}
              backend={backend}
              draft={drafts[field.key]}
              busy={busy}
              onDraft={(value) => setDrafts((all) => ({ ...all, [field.key]: value }))}
              onClear={() => save({ [field.key]: "" }, `${field.label} cleared.`)}
            />
          ))}
        {isModel && backend === "claude_code" ? (
          <div className="hairline py-4">
            <ClaudeCodeLine status={claudeCode} />
          </div>
        ) : null}
        {missing.length > 0 ? (
          <p className="pt-4 text-footnote text-status-review-text">
            An API key also needs: {missing.join(", ")}.
          </p>
        ) : null}
        {problem ? (
          <p role="alert" className="pt-4 text-footnote text-status-blocked-text">
            {problem}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-3 pt-5">
          <Button type="submit" variant="prominent" disabled={!dirty || busy}>
            {busy ? "Saving…" : `Save ${group.label.toLowerCase()}`}
          </Button>
          {isModel && onTest ? (
            <Button
              type="button"
              variant="default"
              disabled={testing || busy || dirty}
              onClick={test}
            >
              {testing ? "Testing…" : "Test connection"}
            </Button>
          ) : null}
          {isModel && dirty ? (
            <span className="text-footnote text-muted-foreground">
              Save to test these settings.
            </span>
          ) : null}
        </div>
        {result ? (
          <p
            role="status"
            className={`flex items-start gap-2 pt-4 text-footnote ${
              result.ok ? "text-status-verified-text" : "text-status-blocked-text"
            }`}
          >
            <Dot tone={result.ok ? "verified" : "blocked"} className="mt-1.5" />
            <span>{result.message}</span>
          </p>
        ) : null}
        {testing ? (
          <p role="status" className="pt-4 text-footnote text-muted-foreground">
            Sending the small model one tiny task…
          </p>
        ) : null}
      </form>
    </section>
  );
}
