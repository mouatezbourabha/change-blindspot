"use client";

import Link from "next/link";
import { useState } from "react";
import { Analyses } from "@/components/analyses";
import { Empty, Failure, Loading } from "@/components/states";
import { Input } from "@/components/ui/input";
import { useAction, useApi } from "@/hooks/use-api";
import { request, type AnalysisSummary } from "@/lib/api";
import { plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

const FILTERS = [["all", "All"], ["impact", "Impact"], ["simulation", "Simulations"]] as const;

export default function HistoryPage() {
  const { data, error, reload } = useApi<AnalysisSummary[]>("/analyses");
  const [kind, setKind] = useState<(typeof FILTERS)[number][0]>("all");
  const [text, setText] = useState("");
  const remove = useAction((id: string) => request<void>(`/analyses/${id}`, "DELETE"));
  if (error) return <Failure error={error} retry={reload} />;
  if (!data) return <Loading label={t("Opening the history")} />;
  const shown = data.filter(
    (a) => (kind === "all" || a.kind === kind) && a.title.toLowerCase().includes(text.trim().toLowerCase()),
  );
  return (
    <>
      <h1>{t("History")}</h1>
      <p className="mt-1 text-quiet">
        {plural(data.length, "analysis", "analyses")} {t("of this repository, from here, the command line and Claude Code. Stored on this computer only.")}
      </p>
      {data.length === 0 ? (
        <Empty>
          <Link href="/simulator/" className="text-ink underline underline-offset-4">{t("Simulate a change")}</Link> {t("to start.")}
        </Empty>
      ) : (
        <>
          <div className="mt-6 mb-5 flex flex-wrap items-end justify-between gap-4">
            <div role="group" aria-label={t("Kind")} className="flex gap-6 border-b border-line">
              {FILTERS.map(([value, label]) => (
                <button key={value} aria-pressed={kind === value} onClick={() => setKind(value)} className={cn("-mb-px border-b pb-2", kind === value ? "border-origin" : "border-transparent text-quiet hover:text-ink")}>
                  {t(label)}
                </button>
              ))}
            </div>
            <div className="w-64">
              <label htmlFor="history-filter" className="sr-only">{t("Filter by name")}</label>
              <Input id="history-filter" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("Filter by name")} />
            </div>
          </div>
          {remove.error && <Failure error={remove.error} className="mb-4" />}
          {shown.length ? (
            <Analyses
              items={shown}
              onDelete={async (id) => {
                await remove.start(id);
                reload();
              }}
            />
          ) : <Empty>{t("No analysis matches.")}</Empty>}
        </>
      )}
    </>
  );
}
