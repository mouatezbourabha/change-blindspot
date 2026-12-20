"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Explanation } from "@/components/explanation";
import { ImpactGraph } from "@/components/impact-graph";
import { Risk } from "@/components/risk";
import { Certainty, Empty, Panel } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { Affected, Dependency, ImpactReport, SimulationReport } from "@/lib/api";
import { place, plural, shortName } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t, tCode, tNumber } from "@/lib/i18n";

const PAGE = 25;

/** A list that shows its first rows, and the rest on demand. */
function Rows<T>({ items, empty, children }: { items: readonly T[]; empty: string; children: (item: T, i: number) => React.ReactNode }) {
  const [shown, setShown] = useState(PAGE);
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <>
      <ul className="divide-y divide-line">{items.slice(0, shown).map(children)}</ul>
      {items.length > shown && (
        <Button variant="outline" size="sm" className="mt-3" onClick={() => setShown(shown + 100)}>
          {t("Show more (")}{items.length - shown} {t("left)")}
        </Button>
      )}
    </>
  );
}

const Name = ({ id }: { id: string }) => (
  <Link href={`/explorer/?id=${encodeURIComponent(id)}`} className="code break-all hover:underline hover:underline-offset-4">
    {shortName(id)}
  </Link>
);

function Component({ a, chosen, onChoose }: { a: Affected; chosen: boolean; onChoose: (id: string) => void }) {
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-baseline gap-x-4">
        <button
          className={cn("code text-left break-all hover:underline hover:underline-offset-4", chosen && "text-origin")}
          aria-expanded={chosen}
          onClick={() => onChoose(chosen ? "" : a.id)}
        >
          {shortName(a.id)}
        </button>
        <span className="min-w-0 flex-1 truncate text-sm text-quiet">{a.file}</span>
        {a.is_changed && <span className="text-sm text-origin">{t("also changed")}</span>}
        <Certainty status={a.status} />
        <span className="w-14 text-right text-sm text-quiet">{plural(a.depth, "step")}</span>
      </div>
      {chosen && <Why a={a} />}
    </li>
  );
}

/** The chain of evidence, from the component back to the change. */
function Why({ a }: { a: Affected }) {
  const path: Dependency[] = [...a.path].reverse();
  return (
    <div className="mt-2 mb-1 rounded-md bg-raised px-3 py-2.5 text-sm">
      {a.from_base && <p className="mb-1 text-quiet">{t("Read in the old version, because the target no longer exists.")}</p>}
      <ol>
        {path.map((d) => (
          <li key={`${d.source}${d.target}`} className="flex flex-wrap items-baseline gap-x-2 py-0.5">
            <span className="code break-all">{shortName(d.source)}</span>
            <span className="text-quiet">
              {d.status === "potential" ? t("may call, through a base type,") : tCode(d.relation)}
            </span>
            <span className="code break-all">{shortName(d.target)}</span>
            <span className="code ml-auto text-quiet">{place(d.file, d.lines)}</span>
          </li>
        ))}
      </ol>
      <Link href={`/explorer/?id=${encodeURIComponent(a.id)}`} className="mt-1 inline-block text-quiet underline underline-offset-4 hover:text-ink">
        {t("Open in the explorer")}
      </Link>
    </div>
  );
}

export function Report({ impact, simulation }: { impact: ImpactReport; simulation?: SimulationReport | null }) {
  const [chosen, setChosen] = useState("");
  const [tab, setTab] = useState(
    simulation ? "errors" : impact.changes ? "changes" : "affected",
  );
  const components = impact.affected.filter((a) => !a.is_test);
  const tests = impact.affected.filter((a) => a.is_test);
  const errors = simulation?.errors ?? [];
  const outside = errors.filter((e) => !e.in_target);
  const advice = impact.tests_advice;
  const broken = useMemo(
    () => new Set([
      ...outside.map((e) => e.symbol ?? e.file),
      ...impact.broken_uses.map((b) => b.source),
    ]),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- derived from the report alone
    [impact, simulation],
  );
  const changes = impact.changes?.symbols ?? [];
  const choose = (id: string) => {
    if (id.startsWith("tests:")) return setTab("tests");
    setChosen(id);
    if (id && components.some((a) => a.id === id)) setTab("affected");
  };

  const tabs = [
    simulation && { id: "errors", label: "Breaks", count: outside.length },
    impact.changes && { id: "changes", label: "Changes", count: changes.length },
    { id: "affected", label: "Affected", count: components.length },
    { id: "tests", label: "Tests", count: tests.length },
    simulation && { id: "accepted", label: "Still compiles", count: simulation.unflagged_uses.length },
    impact.broken_uses.length > 0 && { id: "broken", label: "Missing", count: impact.broken_uses.length },
    impact.possible_callers.length > 0 && { id: "unresolved", label: "Unknown", count: impact.possible_callers.length },
  ].filter((x) => !!x);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 space-y-6">
        {impact.targets.length > 0 && (
          <ImpactGraph targets={impact.targets} affected={impact.affected} broken={broken} chosen={chosen} onChoose={choose} />
        )}
        <Tabs value={tab} onValueChange={setTab} className="gap-0">
          <div className="overflow-x-auto border-b border-line">
            <TabsList variant="line" className="h-10 gap-5 p-0">
              {tabs.map((tab) => (
                <TabsTrigger
                  key={tab.id}
                  value={tab.id}
                  className="flex-none px-0 text-quiet after:bottom-0! after:h-px! after:bg-origin! data-[state=active]:text-ink"
                >
                  {t(tab.label)} <span className="text-quiet">{tab.count}</span>
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
          <TabsContent value="errors" className="pt-2">
            <Rows items={outside} empty={t("The compiler accepts every use that it can check.")}>
              {(e, i) => (
                <li key={i} className="py-2.5">
                  <div className="flex flex-wrap justify-between gap-x-4">
                    <Name id={e.symbol ?? e.file} />
                    <span className="code text-quiet">{place(e.file, [e.line])}</span>
                  </div>
                  <p className="mt-0.5 max-w-[90ch] text-sm break-words text-breaks">{e.message}</p>
                </li>
              )}
            </Rows>
            {errors.length > outside.length && (
              <p className="mt-3 text-sm text-quiet">
                {plural(errors.length - outside.length, "more error")} {t("inside the changed symbol, whose body you would adapt anyway.")}
              </p>
            )}
            {(simulation?.orphaned ?? []).length > 0 && (
              <p className="mt-3 text-sm">
                {t("Used by nothing else afterwards:")}{" "}
                {simulation?.orphaned.map((id) => <span key={id} className="mr-3 inline-block"><Name id={id} /></span>)}
              </p>
            )}
          </TabsContent>
          <TabsContent value="changes" className="pt-2">
            <Rows items={changes} empty={t("No symbol differs between these versions.")}>
              {(c) => (
                <li key={`${c.kind}${c.id}`} className="py-2.5">
                  <div className="flex flex-wrap items-baseline gap-x-4">
                    <span className="w-16 text-sm text-quiet">{tCode(c.kind)}</span>
                    {c.kind === "removed" ? <span className="code break-all">{shortName(c.id)}</span> : <Name id={c.id} />}
                    <span className="min-w-0 flex-1 truncate text-sm text-quiet">{c.file}</span>
                    {c.incompatible && <span className="text-sm text-breaks">{t("incompatible")}</span>}
                  </div>
                  {c.before !== c.after && (
                    <pre className="code mt-1.5 overflow-x-auto rounded-md bg-raised px-3 py-2">
                      {`- ${c.before}\n+ ${c.after}`}
                    </pre>
                  )}
                  {(c.details ?? []).length > 0 && <p className="mt-1 text-sm">{c.details?.join(", ")}</p>}
                </li>
              )}
            </Rows>
            {(impact.changes?.files ?? []).some((f) => f.cosmetic) && (
              <p className="mt-3 text-sm text-quiet">
                {plural((impact.changes?.files ?? []).filter((f) => f.cosmetic).length, "other file")} {t("changed only in comments, layout or order.")}
              </p>
            )}
          </TabsContent>
          <TabsContent value="affected" className="pt-2">
            <Rows items={components} empty={t("Nothing outside tests depends on this change.")}>
              {(a) => <Component key={a.id} a={a} chosen={a.id === chosen} onChoose={setChosen} />}
            </Rows>
          </TabsContent>
          <TabsContent value="tests" className="pt-2">
            <Rows items={tests} empty={t("No test can reach this change.")}>
              {(a) => <Component key={a.id} a={a} chosen={a.id === chosen} onChoose={setChosen} />}
            </Rows>
            {advice && advice.missing.length > 0 && (
              <div className="mt-6">
                <h2>{t("Not covered")}</h2>
                <ul className="mt-1 divide-y divide-line">
                  {advice.missing.map((m) => (
                    <li key={m.symbol} className="flex flex-wrap items-baseline gap-x-4 py-2">
                      <Name id={m.symbol} />
                      <span className="text-sm text-quiet">{m.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {advice && advice.scenarios.length > 0 && (
              <div className="mt-6">
                <h2>{t("Cases worth testing")}</h2>
                <ul className="mt-1 divide-y divide-line">
                  {advice.scenarios.map((s) => (
                    <li key={s.title + s.symbol} className="py-2">
                      <p>{s.title.replaceAll("`", "")}</p>
                      <p className="text-sm text-quiet">{s.reason} <span className="code">{s.evidence}</span></p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </TabsContent>
          <TabsContent value="accepted" className="pt-2">
            <p className="py-2 text-sm text-quiet">
              {t("Direct uses without a compiler error. Their behaviour may still differ: read them.")}
            </p>
            <Rows items={simulation?.unflagged_uses ?? []} empty={t("Every direct use is rejected by the compiler.")}>
              {(d) => (
                <li key={`${d.source}${d.relation}${d.target}`} className="flex flex-wrap items-baseline justify-between gap-x-4 py-2">
                  <Name id={d.source} />
                  <span className="text-sm text-quiet">{tCode(d.relation)} {shortName(d.target)}</span>
                  <span className="code text-quiet">{place(d.file, d.lines)}</span>
                </li>
              )}
            </Rows>
          </TabsContent>
          <TabsContent value="broken" className="pt-2">
            <p className="py-2 text-sm text-quiet">{t("Unchanged code that used something which no longer exists.")}</p>
            <Rows items={impact.broken_uses} empty="">
              {(b) => (
                <li key={`${b.source}${b.missing}${b.relation}`} className="flex flex-wrap items-baseline justify-between gap-x-4 py-2">
                  <Name id={b.source} />
                  <span className="text-sm text-breaks">{tCode(b.relation)} {shortName(b.missing)}</span>
                  <span className="code text-quiet">{place(b.file, b.lines)}</span>
                </li>
              )}
            </Rows>
          </TabsContent>
          <TabsContent value="unresolved" className="pt-2">
            <p className="py-2 text-sm text-quiet">
              {t("Calls of the same name whose target the compiler cannot tell. They may, or may not, be concerned.")}
            </p>
            <Rows items={impact.possible_callers} empty="">
              {(c) => (
                <li key={`${c.file}${c.line}${c.name}`} className="flex flex-wrap justify-between gap-x-4 py-2">
                  <span className="code">{c.name}</span>
                  <span className="text-sm text-quiet">{tCode(c.reason)}</span>
                  <span className="code text-quiet">{place(c.file, [c.line])}</span>
                </li>
              )}
            </Rows>
          </TabsContent>
        </Tabs>
      </div>
      <div className="min-w-0 space-y-6">
        {impact.risk && <Panel title={t("Risk")}><Risk risk={impact.risk} /></Panel>}
        {impact.risk && impact.risk.recommendations.length > 0 && (
          <Panel title={t("Next steps")}>
            <ol className="list-decimal space-y-2 pl-4 text-sm break-words marker:text-quiet">
              {impact.risk.recommendations.map((r) => <li key={r}>{r}</li>)}
            </ol>
          </Panel>
        )}
        <Panel title={t("Explanation")}><Explanation key={impact.analysis_id} analysis={simulation?.analysis_id ?? impact.analysis_id} /></Panel>
        <Panel title={t("What is not known")}>
          <ul className="space-y-2 text-sm text-quiet">
            {[...new Set([...(simulation?.limitations ?? []), ...(impact.risk?.missing_information ?? [])])].map((text) => <li key={text}>{text}</li>)}
          </ul>
        </Panel>
      </div>
    </div>
  );
}

/** One sentence that answers the question of the page. */
export function verdict(impact: ImpactReport, simulation?: SimulationReport | null): string {
  const { direct, indirect, tests } = impact.stats;
  if (!impact.targets.length) {
    return impact.changes?.files.length
      ? t("Nothing that other code depends on has changed.")
      : t("There is no difference between these versions.");
  }
  const reach = direct + indirect === 0
    ? t("Nothing in the repository depends on this change.")
    : [
        t(
          direct === 1
            ? "{0} depends directly on what changed, and {1} indirectly."
            : "{0} depend directly on what changed, and {1} indirectly.",
          plural(direct, "component"),
          tNumber(indirect),
        ),
        tests === 0
          ? t("No test can reach it.")
          : t(tests === 1 ? "{0} reaches it." : "{0} can reach it.", plural(tests, "test")),
      ].join(" ");
  if (!simulation) return reach;
  const broken = simulation.errors.filter((e) => !e.in_target);
  const files = new Set(broken.map((e) => e.file)).size;
  return broken.length
    ? `${t(broken.length === 1 ? "{0} in {1} would stop compiling." : "{0} in {1} would no longer compile.", plural(broken.length, "place"), plural(files, "file"))} ${reach}`
    : `${t("Everything would still compile.")} ${reach}`;
}
