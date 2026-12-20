"use client";

import { X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Report, verdict } from "@/components/report";
import { Empty, Failure, Loading, Panel } from "@/components/states";
import { SymbolPicker } from "@/components/symbol-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAction, useApi } from "@/hooks/use-api";
import { request, type AnalysisResponse, type NodeDetails, type Scenario, type SimulationReport } from "@/lib/api";
import { place, shortName, when } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t, tCode } from "@/lib/i18n";
import { signatureOf } from "@/lib/signature";

type Kind = Scenario["kind"];
const KINDS: { kind: Kind; label: string; title: string; field?: string; example?: string; python?: string }[] = [
  { kind: "delete", label: "Delete it", title: "Delete {0}?" },
  { kind: "rename", label: "Rename it", title: "Rename {0}", field: "New name", example: "taxFor", python: "tax_for" },
  { kind: "signature", label: "Change its signature", title: "Change the signature of {0}", field: "New signature", example: "(amount: number, rate: number): number", python: "(amount: float, rate: float) -> float" },
  { kind: "return_type", label: "Change its return type", title: "Change the return type of {0}", field: "New return type", example: "Promise<void>", python: "int | None" },
  { kind: "remove_import", label: "Remove an import", title: "Remove an import from {0}", field: "Module, as written in the file", example: "./tax", python: "shop.tax" },
];

/** The current declaration, as a starting point for the new one. */
function Current({ id, onUse }: { id: string; onUse: (signature: string) => void }) {
  const { data } = useApi<NodeDetails>(`/node?id=${encodeURIComponent(id)}`);
  const s = data?.symbol;
  if (!s || !["function", "method", "constructor"].includes(s.kind)) return null;
  const signature = signatureOf(s);
  return (
    <p className="mt-2 text-sm text-quiet">
      {t("Now")} <span className="code break-all text-ink">{signature}</span>{" "}
      <button type="button" className="underline underline-offset-4 hover:text-ink" onClick={() => onUse(signature)}>{t("Edit this")}</button>
    </p>
  );
}

/** Who uses the target today, next to the form that would change it. */
function UsedToday({ id }: { id: string }) {
  const { data } = useApi<NodeDetails>(`/node?id=${encodeURIComponent(id)}`);
  if (!data) return null;
  return (
    <Panel title={t("Used today by")} aside={data.used_by.length}>
      {data.used_by.length ? (
        <ul className="divide-y divide-line">
          {data.used_by.slice(0, 12).map((l) => (
            <li key={`${l.id}${l.relation}`} className="py-2">
              <div className="flex justify-between gap-4">
                <span className="code truncate" title={l.id}>{shortName(l.id)}</span>
                <span className="text-sm whitespace-nowrap text-quiet">{tCode(l.relation)}</span>
              </div>
              <p className="code truncate text-quiet">{place(l.file, l.lines)}</p>
            </li>
          ))}
        </ul>
      ) : <Empty>{t("Nothing in the repository uses it directly.")}</Empty>}
      {data.used_by.length > 12 && <p className="pt-2 text-sm text-quiet">{t("And")} {data.used_by.length - 12} {t("more.")}</p>}
    </Panel>
  );
}

function Question({ initial }: { initial: string }) {
  const router = useRouter();
  const [target, setTarget] = useState(initial);
  const [kind, setKind] = useState<Kind>("rename");
  const [value, setValue] = useState("");
  const chosen = KINDS.find((k) => k.kind === kind)!;
  const isFile = target !== "" && !target.includes("#");
  const fits = (k: Kind) => target === "" || (k === "remove_import") === isFile;
  const { start, busy, error } = useAction((s: Scenario) => request<SimulationReport>("/simulate", "POST", s));
  const submit = async () => {
    const text = value.trim();
    const report = await start({
      kind,
      target,
      new_name: kind === "rename" ? text : null,
      signature: kind === "signature" ? text : null,
      return_type: kind === "return_type" ? text : null,
      specifier: kind === "remove_import" ? text : null,
    });
    if (report) router.push(`/simulator/?id=${report.analysis_id}`);
  };
  const pick = (id: string) => {
    setTarget(id);
    setKind(id.includes("#") ? (kind === "remove_import" ? "rename" : kind) : "remove_import");
  };
  return (
    <div className="grid items-start gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_minmax(0,420px)]">
    <form
      className="min-w-0"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Label htmlFor="target">{t("What to change")}</Label>
      {target ? (
        <div className="mt-2 flex items-center gap-2 rounded-md bg-raised py-2 pr-2 pl-3">
          <div className="min-w-0 flex-1">
            <p className="code truncate text-origin">{shortName(target)}</p>
            <p className="truncate text-xs text-quiet">{target}</p>
          </div>
          <button type="button" aria-label={t("Choose something else")} onClick={() => setTarget("")} className="rounded-sm p-1 text-quiet hover:text-ink">
            <X className="size-4" />
          </button>
        </div>
      ) : (
        <div className="mt-2"><SymbolPicker id="target" onPick={(m) => pick(m.id)} /></div>
      )}
      <fieldset className="mt-6">
        <legend className="text-sm font-medium">{t("How")}</legend>
        <div className="mt-2 grid gap-x-6 sm:grid-cols-2">
          {KINDS.map((k) => (
            <label key={k.kind} className={cn("flex h-9 cursor-pointer items-center gap-2.5", !fits(k.kind) && "cursor-default text-quiet/60")}>
              <input type="radio" name="kind" checked={kind === k.kind} disabled={!fits(k.kind)} onChange={() => { setKind(k.kind); setValue(""); }} className="size-4 accent-[var(--origin)]" />
              {t(k.label)}
            </label>
          ))}
        </div>
      </fieldset>
      {chosen.field && (
        <div className="mt-5">
          <Label htmlFor="value">{t(chosen.field)}</Label>
          <Input id="value" className="code mt-2" value={value} onChange={(e) => setValue(e.target.value)} placeholder={target.includes(".py") ? (chosen.python ?? chosen.example) : chosen.example} spellCheck={false} autoComplete="off" />
          {kind === "signature" && target && <Current key={target} id={target} onUse={setValue} />}
        </div>
      )}
      <Button type="submit" className="mt-6" disabled={busy || !target || !fits(kind) || (!!chosen.field && !value.trim())}>
        {busy ? t("Compiling…") : t("See what would break")}
      </Button>
      {error && <Failure error={error} className="mt-4" />}
      {busy && <Loading label={t("Applying the change in memory and compiling")} />}
    </form>
    {target && <UsedToday key={target} id={target} />}
    </div>
  );
}

function Result({ id }: { id: string }) {
  const router = useRouter();
  const { data, error, reload } = useApi<AnalysisResponse>(`/analyses/${id}`);
  if (error) return <Failure error={error} retry={reload} />;
  if (!data) return <Loading label={t("Opening the simulation")} />;
  const report = data.simulation;
  if (!report) return <p>{t("This analysis is not a simulation.")}</p>;
  const s = report.scenario;
  const value = s.new_name ?? s.signature ?? s.return_type ?? s.specifier;
  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-[80ch]">
          <h1>{t(KINDS.find((k) => k.kind === s.kind)?.title ?? "", shortName(report.target))}</h1>
          {value && <p className="code mt-1 break-all text-origin">{value}</p>}
          <p className="mt-1">{verdict(report.impact, report)}</p>
          <p className="mt-0.5 text-sm text-quiet">
            {t("Compiled in memory")} {when(data.created_at).toLowerCase()}, {report.files_checked} {t("files checked. No file was changed and nothing was executed.")}
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => router.push(`/simulator/?target=${encodeURIComponent(report.target)}`)}>{t("Try another change")}</Button>
        </div>
      </header>
      <Report impact={report.impact} simulation={report} />
    </>
  );
}

function Page() {
  const parameters = useSearchParams();
  const id = parameters.get("id");
  const target = parameters.get("target") ?? "";
  if (id) return <Result key={id} id={id} />;
  return (
    <>
      <h1>{t("What would break if…")}</h1>
      <p className="mt-1 mb-6 text-quiet">{t("The change is applied in memory and compiled. Your files are not touched.")}</p>
      <Question key={target} initial={target} />
    </>
  );
}

export default function SimulatorPage() {
  return <Suspense><Page /></Suspense>;
}
