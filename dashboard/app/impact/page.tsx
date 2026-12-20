"use client";

import { X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Report, verdict } from "@/components/report";
import { Failure, Loading } from "@/components/states";
import { SymbolPicker } from "@/components/symbol-picker";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAction, useApi } from "@/hooks/use-api";
import { request, type AnalysisResponse, type ImpactReport, type ImpactRequest } from "@/lib/api";
import { shortName, when } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

function Question({ initial }: { initial: string[] }) {
  const router = useRouter();
  const [mode, setMode] = useState<"git" | "symbols">(initial.length ? "symbols" : "git");
  const [symbols, setSymbols] = useState(initial);
  const [base, setBase] = useState("");
  const [head, setHead] = useState("");
  const [mergeBase, setMergeBase] = useState(false);
  const { start, busy, error } = useAction((body: ImpactRequest) => request<ImpactReport>("/impact", "POST", body));
  const submit = async () => {
    const report = await start(
      mode === "symbols"
        ? { symbols, from_merge_base: false }
        : { symbols: [], base: base.trim() || null, head: head.trim() || null, from_merge_base: mergeBase },
    );
    if (report) router.push(`/impact/?id=${report.analysis_id}`);
  };
  return (
    <form
      className="max-w-2xl"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <fieldset className="flex gap-6 border-b border-line">
        <legend className="sr-only">{t("What to analyse")}</legend>
        {([["git", "Changes in Git"], ["symbols", "Symbols or files"]] as const).map(([value, label]) => (
          <label key={value} className={cn("cursor-pointer border-b pb-2 has-focus-visible:outline-2", mode === value ? "border-origin" : "border-transparent text-quiet hover:text-ink")}>
            <input type="radio" name="mode" value={value} checked={mode === value} onChange={() => setMode(value)} className="sr-only" />
            {t(label)}
          </label>
        ))}
      </fieldset>
      {mode === "git" ? (
        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <div>
            <Label htmlFor="base">{t("Old version")}</Label>
            <Input id="base" className="code mt-2" value={base} onChange={(e) => setBase(e.target.value)} placeholder={t("HEAD")} spellCheck={false} />
            <p className="mt-1.5 text-sm text-quiet">{t("A commit, a branch or a tag.")}</p>
          </div>
          <div>
            <Label htmlFor="head">{t("New version")}</Label>
            <Input id="head" className="code mt-2" value={head} onChange={(e) => setHead(e.target.value)} placeholder={t("Files on disk")} spellCheck={false} />
            <p className="mt-1.5 text-sm text-quiet">{t("Empty: your files, uncommitted work included.")}</p>
          </div>
          <Label className="flex items-center gap-2.5 font-normal sm:col-span-2">
            <Checkbox checked={mergeBase} onCheckedChange={(c) => setMergeBase(c === true)} />
            {t("Start where the two versions diverged, as a pull request does")}
          </Label>
        </div>
      ) : (
        <div className="mt-5">
          <Label htmlFor="symbols">{t("What would change")}</Label>
          <div className="mt-2">
            <SymbolPicker id="symbols" onPick={(m) => setSymbols((s) => [...new Set([...s, m.id])])} />
          </div>
          {symbols.length > 0 && (
            <ul className="mt-3 flex flex-wrap gap-2">
              {symbols.map((s) => (
                <li key={s} className="code flex items-center gap-1 rounded-md bg-raised py-1 pr-1 pl-2.5" title={s}>
                  {shortName(s)}
                  <button type="button" aria-label={t("Remove {0}", shortName(s))} onClick={() => setSymbols(symbols.filter((x) => x !== s))} className="rounded-sm p-0.5 text-quiet hover:text-ink">
                    <X className="size-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <Button type="submit" className="mt-6" disabled={busy || (mode === "symbols" && !symbols.length)}>
        {busy ? t("Analysing…") : t("Find what is affected")}
      </Button>
      {error && <Failure error={error} className="mt-4" />}
      {busy && <Loading label={t("Comparing and following dependencies")} />}
    </form>
  );
}

function Result({ id }: { id: string }) {
  const router = useRouter();
  const { data, error, reload } = useApi<AnalysisResponse>(`/analyses/${id}`);
  if (error) return <Failure error={error} retry={reload} />;
  if (!data) return <Loading label={t("Opening the analysis")} />;
  const impact = data.impact ?? data.simulation?.impact;
  if (!impact) return null;
  const title = impact.changes
    ? `${impact.changes.base.label} → ${impact.changes.head.label}`
    : impact.targets.map(shortName).join(", ");
  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-[80ch]">
          <h1>{title}</h1>
          <p className="mt-1">{verdict(impact)}</p>
          <p className="mt-0.5 text-sm text-quiet">{t("Analysed")} {when(data.created_at).toLowerCase()}</p>
        </div>
        <Button variant="outline" onClick={() => router.push("/impact/")}>{t("New analysis")}</Button>
      </header>
      <Report impact={impact} />
    </>
  );
}

function Page() {
  const parameters = useSearchParams();
  const id = parameters.get("id");
  const symbol = parameters.get("symbol");
  if (id) return <Result key={id} id={id} />;
  return (
    <>
      <h1>{t("What can this change affect?")}</h1>
      <p className="mt-1 mb-6 text-quiet">{t("Compare two versions, or name what you are about to change.")}</p>
      <Question key={symbol} initial={symbol ? [symbol] : []} />
    </>
  );
}

export default function ImpactPage() {
  return <Suspense><Page /></Suspense>;
}
