"use client";

import Link from "next/link";
import { useState } from "react";
import { useRepository } from "@/components/repository";
import { Failure, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useAction } from "@/hooks/use-api";
import { request, type ExplanationContext, type ExplanationResult } from "@/lib/api";
import { t } from "@/lib/i18n";

const SECTIONS = [
  ["summary", "Summary"],
  ["important_paths", "Important paths"],
  ["architecture", "Architecture"],
  ["uncertainty", "Uncertainty"],
  ["tests", "Tests"],
  ["steps", "Suggested order"],
] as const;

/** Claude's explanation. What would be sent is shown first, and nothing is sent without a click. */
export function Explanation({ analysis }: { analysis: string }) {
  const { settings } = useRepository();
  const [context, setContext] = useState<ExplanationContext>();
  const [result, setResult] = useState<ExplanationResult>();
  const preview = useAction(() => request<ExplanationContext>(`/analyses/${analysis}/context`));
  const explain = useAction(() =>
    request<ExplanationResult>(`/analyses/${analysis}/explanation`, "POST"),
  );

  if (!settings?.ai_enabled) {
    return (
      <p className="text-sm text-quiet">
        {t("Claude can explain this report from its facts, never from your source code. It is turned off.")}{" "}
        <Link href="/settings/#explanations" className="text-ink underline underline-offset-4">
          {t("Open the settings")}
        </Link>
      </p>
    );
  }
  if (explain.busy) return <Loading label={t("Claude is reading the facts")} />;
  if (result?.explanation) {
    const facts = new Map(result.context.evidence.map((e) => [e.id, e.text]));
    return (
      <div className="space-y-5">
        {SECTIONS.map(([key, title]) => {
          const statements = result.explanation?.[key] ?? [];
          return statements.length ? (
            <div key={key}>
              <h3 className="text-sm font-medium text-quiet">{t(title)}</h3>
              <ul className="mt-1.5 space-y-2">
                {statements.map((s) => (
                  <li key={s.text} className="max-w-[75ch]">
                    {s.text}{" "}
                    {s.basis === "hypothesis" ? (
                      <span className="text-sm text-caution">{t("Hypothesis")}</span>
                    ) : (
                      <span className="code text-quiet">
                        {s.evidence.map((id) => (
                          <abbr key={id} title={facts.get(id)} className="mr-1 no-underline">{id}</abbr>
                        ))}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ) : null;
        })}
        <p className="text-sm text-quiet">
          {t("Written by")} {result.model} {t("from")} {result.context.evidence.length} {t("facts. References were checked, the reasoning was not.")}
          {(result.rejected ?? []).length > 0 &&
            ` ${t("{0} statements were removed because they mentioned something unknown.", (result.rejected ?? []).length)}`}
        </p>
      </div>
    );
  }
  return (
    <div>
      {result && <p role="alert" className="mb-3 text-sm">{t("No explanation:")} {result.message}</p>}
      {(preview.error ?? explain.error) && (
        <Failure error={(preview.error ?? explain.error)!} className="mb-3" />
      )}
      {context ? (
        <>
          <p className="text-sm">
            {t("These")} {context.evidence.length} {t("facts would be sent to the Claude API, with fixed instructions and nothing else.")}
          </p>
          <ol className="my-3 max-h-64 overflow-auto rounded-md border border-line bg-ground p-3">
            {context.evidence.map((e) => (
              <li key={e.id} className="code break-words">
                <span className="text-quiet">{e.id} {e.kind}</span> {e.text}
              </li>
            ))}
          </ol>
          <Button size="sm" onClick={async () => setResult(await explain.start())}>
            {t("Send and explain")}
          </Button>
        </>
      ) : (
        <Button
          variant="outline"
          size="sm"
          disabled={preview.busy}
          onClick={async () => setContext(await preview.start())}
        >
          {t("Show what Claude would receive")}
        </Button>
      )}
    </div>
  );
}
