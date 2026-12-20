"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Certainty, Empty, Failure, Loading } from "@/components/states";
import { SymbolPicker } from "@/components/symbol-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/hooks/use-api";
import type { Explorer, Link as Relation, NodeDetails } from "@/lib/api";
import { fileOf, place, plural, sentence, shortName } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t, tCode } from "@/lib/i18n";
import { isCallable, signatureOf } from "@/lib/signature";

const open = (id: string) => `/explorer/?id=${encodeURIComponent(id)}`;

/** Files by folder. A folder opens by itself when it holds the current file. */
function Tree({ files, current }: { files: Explorer["files"]; current: string }) {
  const [filter, setFilter] = useState("");
  const folders = useMemo(() => {
    const found = new Map<string, Explorer["files"]>();
    const text = filter.trim().toLowerCase();
    for (const f of files) {
      if (text && !f.path.toLowerCase().includes(text)) continue;
      const folder = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : ".";
      found.set(folder, [...(found.get(folder) ?? []), f]);
    }
    return [...found].sort(([a], [b]) => a.localeCompare(b));
  }, [files, filter]);
  const few = folders.length <= 12 || filter.trim() !== "";
  return (
    <div>
      <label htmlFor="filter" className="sr-only">{t("Filter files")}</label>
      <Input id="filter" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t("Filter files")} spellCheck={false} />
      <div className="mt-3 max-h-[calc(100dvh-190px)] overflow-auto max-lg:max-h-64">
        {folders.map(([folder, inside]) => (
          <details key={`${folder}${few}${inside.some((f) => f.path === current)}`} open={few || inside.some((f) => f.path === current)} className="mb-1.5">
            <summary className="truncate rounded-md px-1.5 py-1 text-sm text-quiet hover:text-ink" title={folder}>
              {folder === "." ? t("Root") : folder} <span className="opacity-70">{inside.length}</span>
            </summary>
            <ul>
              {inside.map((f) => (
                <li key={f.path}>
                  <Link
                    href={open(f.path)}
                    aria-current={f.path === current ? "true" : undefined}
                    className={cn("code flex justify-between gap-3 rounded-md py-1 pr-2 pl-5 hover:bg-raised", f.path === current && "bg-raised text-origin")}
                  >
                    <span className="truncate">{shortName(f.path)}</span>
                    <span className="text-quiet" title={plural(f.symbols, "symbol")}>{f.symbols}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </details>
        ))}
        {folders.length === 0 && <Empty>{t("No file matches “")}{filter}”.</Empty>}
      </div>
    </div>
  );
}

function Relations({ title, links, empty }: { title: string; links: readonly Relation[]; empty: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? links : links.slice(0, 15);
  return (
    <section>
      <h2>{title} <span className="font-normal text-quiet">{links.length}</span></h2>
      {links.length ? (
        <ul className="mt-1.5 divide-y divide-line border-t border-line">
          {shown.map((l) => (
            <li key={`${l.id}${l.relation}`} className="py-2">
              <div className="flex items-baseline justify-between gap-3">
                <Link href={open(l.id)} className="code min-w-0 truncate hover:underline hover:underline-offset-4" title={l.id}>{shortName(l.id)}</Link>
                {l.status === "potential" ? <Certainty status={l.status} /> : <span className="text-sm whitespace-nowrap text-quiet">{tCode(l.relation)}</span>}
              </div>
              <p className="code truncate text-quiet" title={place(l.file, l.lines)}>{place(l.file, l.lines)}</p>
            </li>
          ))}
        </ul>
      ) : <Empty>{empty}</Empty>}
      {links.length > shown.length && (
        <Button variant="outline" size="sm" className="mt-2" onClick={() => setAll(true)}>{t("Show all")} {links.length}</Button>
      )}
    </section>
  );
}

function Details({ id }: { id: string }) {
  const { data, error } = useApi<NodeDetails>(`/node?id=${encodeURIComponent(id)}`);
  if (error) return <Failure error={error} />;
  if (!data) return <Loading label={t("Opening")} />;
  const s = data.symbol;
  const callable = s && isCallable(s);
  const flags = s
    ? [s.is_async && t("async"), s.is_static && t("static"), s.is_abstract && t("without a body"), s.is_local && t("local"),
       (s.overloads ?? 0) > 0 && plural(s.overloads ?? 0, "overload")].filter(Boolean)
    : [];
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="code text-lg! leading-snug break-all">{shortName(data.id)}</p>
          <p className="mt-0.5 text-sm break-all text-quiet">
            {s ? (
              <>
                {sentence(s.kind)} {t("in")} <Link href={open(data.file)} className="underline underline-offset-4 hover:text-ink">{data.file}</Link>{t(", lines")} {s.start_line} {t("to")} {s.end_line}
                {flags.length > 0 && `, ${flags.join(", ")}`}
              </>
            ) : data.id}
          </p>
          {s && (s.export_names ?? []).length > 0 && <p className="text-sm text-quiet">{t("Exported as")} {s.export_names?.join(", ")}</p>}
        </div>
        {s?.kind !== "test" && (
          <div className="flex gap-2">
            <Button asChild variant="outline"><Link href={`/impact/?symbol=${encodeURIComponent(data.id)}`}>{t("Impact")}</Link></Button>
            <Button asChild><Link href={`/simulator/?target=${encodeURIComponent(data.id)}`}>{t("Simulate a change")}</Link></Button>
          </div>
        )}
      </div>
      {callable && (
        <pre className="code mt-4 overflow-x-auto rounded-md bg-raised px-3 py-2.5">
          {signatureOf(s)}
          {s.return_type_source === "inferred" && <span className="text-quiet">  {t("inferred by TypeScript")}</span>}
        </pre>
      )}
      <div className="mt-6 grid gap-x-8 gap-y-7 lg:grid-cols-2">
        <Relations title={t("Used by")} links={data.used_by} empty={s ? t("Nothing in the repository uses it directly.") : t("No file imports it.")} />
        <Relations title={t("Uses")} links={data.uses} empty={t("It uses nothing else in the repository.")} />
        {data.members.length > 0 && (
          <section className="lg:col-span-2">
            <h2>{s ? t("Contains") : t("Declares")} <span className="font-normal text-quiet">{data.members.length}</span></h2>
            <ul className="mt-1.5 grid gap-x-8 border-t border-line sm:grid-cols-2">
              {data.members.map((m) => (
                <li key={m.id} className="flex items-baseline justify-between gap-3 border-b border-line py-1.5">
                  <Link href={open(m.id)} className="code min-w-0 truncate hover:underline hover:underline-offset-4">{shortName(m.id)}</Link>
                  <span className="text-sm whitespace-nowrap text-quiet">{tCode(m.kind)}{t(", line")} {m.line}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {data.possible_callers.length > 0 && (
          <section className="lg:col-span-2">
            <h2>{t("Unknown calls with the same name")} <span className="font-normal text-quiet">{data.possible_callers.length}</span></h2>
            <p className="text-sm text-quiet">{t("The compiler cannot tell whether they run this one.")}</p>
            <ul className="code mt-1.5 columns-1 gap-8 text-quiet sm:columns-2">
              {data.possible_callers.slice(0, 20).map((c) => <li key={`${c.file}${c.line}`} className="truncate py-0.5">{place(c.file, [c.line])}</li>)}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

function Page() {
  const router = useRouter();
  const id = useSearchParams().get("id") ?? "";
  const { data, error, reload } = useApi<Explorer>("/explorer");
  if (error) return <Failure error={error} retry={reload} />;
  if (!data) return <Loading label={t("Reading the repository")} />;
  return (
    <>
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1>{t("Explorer")}</h1>
        <div className="w-full max-w-md">
          <label htmlFor="find" className="sr-only">{t("Find a symbol or a file")}</label>
          <SymbolPicker id="find" onPick={(m) => router.push(open(m.id))} placeholder={t("Find a symbol or a file")} />
        </div>
      </header>
      <div className="grid gap-8 lg:grid-cols-[250px_minmax(0,1fr)]">
        <Tree files={data.files} current={fileOf(id)} />
        {id ? <Details key={id} id={id} /> : (
          <section>
            <h2>{t("Import cycles")} <span className="font-normal text-quiet">{data.cycles.length}</span></h2>
            <p className="text-sm text-quiet">{t("Files that import each other, directly or not. A change in one can come back to it.")}</p>
            {data.cycles.length ? (
              <ul className="mt-2 divide-y divide-line border-t border-line">
                {data.cycles.map((c) => (
                  <li key={c.files.join()} className="py-2.5">
                    <p>{plural(c.files.length, "file")}</p>
                    {c.example.map((d) => (
                      <p key={d.source} className="code break-all text-quiet">
                        <Link href={open(d.source)} className="hover:text-ink hover:underline hover:underline-offset-4">{place(d.source, d.lines.slice(0, 1))}</Link> {t("imports")} {d.target}
                      </p>
                    ))}
                  </li>
                ))}
              </ul>
            ) : <Empty>{t("None. Select a file to see what it declares and who uses it.")}</Empty>}
          </section>
        )}
      </div>
    </>
  );
}

export default function ExplorerPage() {
  return <Suspense><Page /></Suspense>;
}
