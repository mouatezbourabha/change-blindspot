"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Analyses } from "@/components/analyses";
import { Empty, Failure, Loading, Panel } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useAction, useApi } from "@/hooks/use-api";
import { request, type ImpactReport, type Overview } from "@/lib/api";
import { place, plural, shortName } from "@/lib/format";

const explore = (id: string) => `/explorer/?id=${encodeURIComponent(id)}`;

export default function OverviewPage() {
  const { data, error, reload } = useApi<Overview>("/overview");
  const router = useRouter();
  const analyse = useAction(() => request<ImpactReport>("/impact", "POST", {}));
  if (error) return <Failure error={error} retry={reload} />;
  if (!data) return <Loading label="Reading the repository" />;

  const { stats, hotspots } = data;
  const untested = hotspots.filter((h) => !h.tested).length;
  const most = Math.max(...hotspots.map((h) => h.uses), 1);
  const figures: [string, number, string][] = [
    ["Files", stats.files, `${stats.test_files} with tests`],
    ["Symbols", stats.symbols, `${(stats.symbols_by_kind.function ?? 0).toLocaleString("en")} functions`],
    ["Relations", stats.dependencies, `${(stats.dependencies_by_relation.calls ?? 0).toLocaleString("en")} calls`],
    ["Unknown calls", stats.unresolved_calls, "listed, never guessed"],
  ];
  return (
    <>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1>{data.name}</h1>
          <p className="mt-1 text-quiet">
            {hotspots.length === 0
              ? "No function is used by another one yet."
              : stats.test_files === 0
                ? "No test was found in this repository."
                : untested
                  ? `No test reaches ${untested} of the ${hotspots.length} most used functions.`
                  : `Tests reach all of the ${hotspots.length} most used functions.`}
          </p>
        </div>
        <Button
          disabled={analyse.busy}
          onClick={async () => {
            const report = await analyse.start();
            if (report) router.push(`/impact/?id=${report.analysis_id}`);
          }}
        >
          {analyse.busy ? "Comparing with HEAD…" : "Analyse my uncommitted changes"}
        </Button>
      </header>
      {analyse.error && <Failure error={analyse.error} className="mt-4" />}

      <dl className="mt-6 grid grid-cols-2 gap-y-5 border-y border-line py-4 md:grid-cols-4">
        {figures.map(([label, value, note]) => (
          <div key={label}>
            <dt className="text-sm text-quiet">{label}</dt>
            <dd className="mt-0.5 text-xl font-medium">{value.toLocaleString("en")}</dd>
            <dd className="text-sm text-quiet">{note}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-6 grid items-start gap-6 xl:grid-cols-2">
        <Panel title="Most used functions" aside="symbols that use them">
          {hotspots.length ? (
            <ul className="space-y-3 pt-1">
              {hotspots.map((h) => (
                <li key={h.id}>
                  <div className="flex items-baseline gap-4">
                    <Link href={explore(h.id)} className="code min-w-0 flex-1 truncate hover:underline hover:underline-offset-4" title={h.id}>
                      {shortName(h.id)}
                    </Link>
                    <span className={h.tested ? "text-sm text-covered" : "text-sm text-breaks"}>
                      {h.tested ? "tested" : "no test"}
                    </span>
                    <span className="w-8 text-right">{h.uses}</span>
                  </div>
                  <div className="mt-1 h-1.5 rounded-full bg-raised">
                    <div
                      className={h.tested ? "h-1.5 rounded-full bg-quiet" : "h-1.5 rounded-full bg-breaks"}
                      style={{ width: `${(100 * h.uses) / most}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>Functions appear here once others call them.</Empty>
          )}
        </Panel>
        <Panel title="Worth knowing before a change">
          {data.findings.length ? (
            <ul className="divide-y divide-line">
              {data.findings.map((f) => (
                <li key={`${f.kind}${f.file}${f.line}${f.title}`} className="py-2.5 first:pt-1">
                  <p className="break-words">{f.title}</p>
                  <p className="text-sm break-words text-quiet">{f.detail}</p>
                  {f.file && (
                    <Link href={explore(f.symbol ?? f.file)} className="code text-quiet break-all hover:text-ink hover:underline hover:underline-offset-4">
                      {place(f.file, f.line ? [f.line] : [])}
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <Empty>No import cycle, unresolved import or parse error.</Empty>
          )}
        </Panel>
      </div>

      <section className="mt-8">
        <div className="mb-3 flex items-baseline justify-between">
          <h2>Recent analyses</h2>
          {data.analyses.length > 0 && <Link href="/history/" className="text-sm text-quiet hover:text-ink">View all</Link>}
        </div>
        {data.analyses.length ? <Analyses items={data.analyses} /> : (
          <Empty>
            None yet. Analyse your uncommitted changes, or{" "}
            <Link href="/simulator/" className="text-ink underline underline-offset-4">simulate a change</Link>.
          </Empty>
        )}
      </section>
      {data.warnings.length > 0 && (
        <p className="mt-8 max-w-[80ch] text-sm text-quiet">
          {plural(data.warnings.length, "note")} on this scan: {data.warnings.map((w) => w.message).join(" ")}
        </p>
      )}
    </>
  );
}
