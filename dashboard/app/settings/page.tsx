"use client";

import { useState } from "react";
import { OpenRepository } from "@/components/open-repository";
import { useRepository } from "@/components/repository";
import { Failure, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useAction, useApi } from "@/hooks/use-api";
import { request, type Health, type Settings } from "@/lib/api";

const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

function Section({ id, title, note, children }: { id?: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section id={id} className="grid gap-x-10 gap-y-4 border-t border-line py-7 lg:grid-cols-[240px_minmax(0,560px)]">
      <div>
        <h2>{title}</h2>
        <p className="mt-1 text-sm text-quiet">{note}</p>
      </div>
      <div className="space-y-5">{children}</div>
    </section>
  );
}

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <Label htmlFor={id}>{label}</Label>
      <div className="mt-2">{children}</div>
      {hint && <p className="mt-1.5 text-sm text-quiet">{hint}</p>}
    </div>
  );
}

function Toggle({ id, label, hint, checked, onChange }: { id: string; label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-start justify-between gap-6">
      <div>
        <Label htmlFor={id}>{label}</Label>
        <p className="mt-1 text-sm text-quiet">{hint}</p>
      </div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
    </div>
  );
}

function Form({ settings, health, onSaved }: { settings: Settings; health: Health | undefined; onSaved: () => void }) {
  const [draft, setDraft] = useState(settings);
  const [exclude, setExclude] = useState(settings.exclude.join("\n"));
  const [critical, setCritical] = useState(settings.critical_paths.join("\n"));
  const [saved, setSaved] = useState(false);
  const { start, busy, error } = useAction((s: Settings) => request<Settings>("/settings", "PUT", s));
  const ai = draft.ai;
  const set = (change: Partial<Settings>) => {
    setSaved(false);
    setDraft({ ...draft, ...change });
  };
  const setAi = (change: Partial<Settings["ai"]>) => set({ ai: { ...ai, ...change } });
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        if (await start({ ...draft, exclude: lines(exclude), critical_paths: lines(critical) })) {
          setSaved(true);
          onSaved();
        }
      }}
    >
      <Section title="Analysis" note="What is read, and how far dependencies are followed.">
        <Field id="exclude" label="Leave out" hint="One pattern per line, written as in .gitignore. Installed packages and build output are always left out.">
          <Textarea id="exclude" className="code min-h-20" value={exclude} onChange={(e) => { setSaved(false); setExclude(e.target.value); }} placeholder={"examples/\n*.stories.tsx"} spellCheck={false} />
        </Field>
        <Toggle id="gitignore" label="Follow .gitignore" hint="Files that Git ignores are not analysed." checked={draft.respect_gitignore} onChange={(v) => set({ respect_gitignore: v })} />
        <div className="grid gap-5 sm:grid-cols-2">
          <Field id="depth" label="Steps to follow" hint="Longest chain of dependencies, from 1 to 50.">
            <Input id="depth" type="number" min={1} max={50} required value={draft.limits.max_depth} onChange={(e) => set({ limits: { ...draft.limits, max_depth: e.target.valueAsNumber || 1 } })} />
          </Field>
          <Field id="results" label="Components to keep" hint="For each changed symbol.">
            <Input id="results" type="number" min={1} max={100000} required value={draft.limits.max_results} onChange={(e) => set({ limits: { ...draft.limits, max_results: e.target.valueAsNumber || 1 } })} />
          </Field>
        </div>
        <Field id="critical" label="Critical modules" hint="Where a defect is costly. Changes that touch them score higher.">
          <Textarea id="critical" className="code min-h-20" value={critical} onChange={(e) => { setSaved(false); setCritical(e.target.value); }} placeholder={"src/billing/\nsrc/auth/"} spellCheck={false} />
        </Field>
      </Section>

      <Section id="explanations" title="Explanations by Claude" note="Optional. Everything else works without them, and without an account.">
        <Toggle id="ai" label="Allow explanations" hint="Each one is a request to the Claude API, billed to your account. You see what would be sent, then decide." checked={draft.ai_enabled} onChange={(v) => set({ ai_enabled: v })} />
        <Field id="privacy" label="What may be sent" hint="Source code is never sent.">
          <Select value={ai.privacy} onValueChange={(v) => setAi({ privacy: v as typeof ai.privacy })}>
            <SelectTrigger id="privacy" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="names">Names, paths, signatures and compiler messages</SelectItem>
              <SelectItem value="anonymous">Placeholders instead of names and paths</SelectItem>
            </SelectContent>
          </Select>
        </Field>
        <div className="grid gap-5 sm:grid-cols-3">
          <Field id="model" label="Model">
            <Input id="model" className="code" required value={ai.model} onChange={(e) => setAi({ model: e.target.value })} spellCheck={false} />
          </Field>
          <Field id="effort" label="Effort">
            <Select value={ai.effort} onValueChange={(v) => setAi({ effort: v as typeof ai.effort })}>
              <SelectTrigger id="effort" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="low">Low</SelectItem>
                <SelectItem value="medium">Medium</SelectItem>
                <SelectItem value="high">High</SelectItem>
              </SelectContent>
            </Select>
          </Field>
          <Field id="language" label="Language">
            <Input id="language" required value={ai.language} onChange={(e) => setAi({ language: e.target.value })} />
          </Field>
        </div>
        <p className="text-sm text-quiet">
          {health && !health.ai_client_installed
            ? "The Claude client is not installed. The README says how."
            : health?.ai_key_present
              ? "Credentials were found where this server was started."
              : "No key was found where this server was started. Set ANTHROPIC_API_KEY in that terminal, or sign in with the ant command. This page never asks for a key."}
        </p>
      </Section>

      <div className="sticky bottom-0 flex items-center gap-4 border-t border-line bg-ground py-4 max-md:bottom-14">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save settings"}</Button>
        <p role="status" className="text-sm text-quiet">{saved && "Saved. The next analysis uses them."}</p>
        {error && <Failure error={error} className="flex-1" />}
      </div>
    </form>
  );
}

export default function SettingsPage() {
  const { settings, reload } = useRepository();
  const { data: health } = useApi<Health>("/health");
  if (!settings) return <Loading label="Opening the settings" />;
  return (
    <>
      <h1>Settings</h1>
      <p className="mt-1 mb-7 text-quiet">Kept on this computer, for every repository you open here.</p>
      <Section title="Repository" note="Read only. Nothing is uploaded.">
        {settings.repository && <p className="code break-all">{settings.repository}</p>}
        <OpenRepository onOpened={reload} />
      </Section>
      <Form settings={settings} health={health} onSaved={reload} />
      {health && (
        <p className="border-t border-line pt-5 text-sm text-quiet">
          Change Blindspot {health.version}, TypeScript {health.typescript ?? "missing"}, Node.js{" "}
          {health.node ?? "missing"}. {health.problem}
        </p>
      )}
    </>
  );
}
