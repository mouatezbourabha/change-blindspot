"use client";

import { Trash2 } from "lucide-react";
import Link from "next/link";
import { riskTone } from "@/components/risk";
import type { AnalysisSummary } from "@/lib/api";
import { sentence, when } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

export const analysisLink = (a: Pick<AnalysisSummary, "id" | "kind">) =>
  `/${a.kind === "simulation" ? "simulator" : "impact"}/?id=${a.id}`;

export function Analyses({ items, onDelete }: { items: readonly AnalysisSummary[]; onDelete?: (id: string) => void }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[760px] text-left">
        <thead className="text-sm text-quiet">
          <tr className="[&>th]:pb-1.5 [&>th]:font-normal">
            <th>{t("Question")}</th>
            <th className="w-24 text-right">{t("Breaks")}</th>
            <th className="w-24 text-right">{t("Affected")}</th>
            <th className="w-20 text-right">{t("Tests")}</th>
            <th className="w-36 text-right">{t("Risk")}</th>
            <th className="w-36 text-right">{t("When")}</th>
            {onDelete && <th className="w-10"><span className="sr-only">{t("Delete")}</span></th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-line border-t border-line">
          {items.map((a) => (
            <tr key={a.id} className="[&>td]:py-2.5 [&>td]:align-baseline">
              <td className="max-w-0 pr-4">
                <Link href={analysisLink(a)} className="code block truncate hover:underline hover:underline-offset-4" title={a.title}>
                  {a.title}
                </Link>
                <span className="text-xs text-quiet">{a.kind === "simulation" ? t("Simulated change") : a.title.includes(" -> ") ? t("Git changes") : t("Any change of these")}</span>
              </td>
              <td className="text-right">
                {a.breaking == null ? <span className="text-quiet" title={t("Nothing was compiled")}>–</span> : <span className={cn(a.breaking > 0 && "text-breaks")}>{a.breaking}</span>}
              </td>
              <td className="text-right">{a.affected}</td>
              <td className="text-right">{a.tests}</td>
              <td className="text-right whitespace-nowrap">
                {a.score} <span className={cn("ml-1 text-sm", riskTone(a.category))}>{sentence(a.category)}</span>
              </td>
              <td className="text-right text-sm whitespace-nowrap text-quiet">{when(a.created_at)}</td>
              {onDelete && (
                <td className="text-right">
                  <button aria-label={t("Delete {0}", a.title)} onClick={() => onDelete(a.id)} className="rounded-md p-1 text-quiet hover:bg-raised hover:text-breaks">
                    <Trash2 className="size-4" strokeWidth={1.6} />
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
