import type { RiskReport } from "@/lib/api";
import { sentence } from "@/lib/format";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

export const riskTone = (category: string) =>
  category === "low" ? "text-covered" : category === "moderate" ? "text-caution" : "text-breaks";

/** The score, and the points that make it up: the bar is the sum, not a decoration. */
export function Risk({ risk }: { risk: RiskReport }) {
  return (
    <div>
      <p className="flex items-baseline gap-2">
        <span className="text-[34px] leading-none font-semibold">{risk.score}</span>
        <span className="text-quiet">{t("of 100")}</span>
        <span className={cn("ml-auto font-medium", riskTone(risk.category))}>{sentence(risk.category)}</span>
      </p>
      <ul className="mt-4 space-y-2.5">
        {risk.factors.map((f) => (
          <li key={f.name}>
            <details className="group">
              <summary className="list-none [&::-webkit-details-marker]:hidden">
                <span className="flex justify-between gap-3 text-sm">
                  <span className={cn(f.points === 0 && "text-quiet")}>{sentence(f.name)}</span>
                  <span className="text-quiet">
                    <span className="text-ink">{f.points}</span> / {f.maximum}
                  </span>
                </span>
                <span className="mt-1 block h-1 rounded-full bg-raised">
                  <span
                    className="block h-1 rounded-full bg-ink"
                    style={{ width: `${f.maximum ? (100 * f.points) / f.maximum : 0}%` }}
                  />
                </span>
              </summary>
              <p className="mt-1.5 text-sm text-quiet">{f.summary}</p>
              {(f.evidence ?? []).map((e) => (
                <p key={e} className="mt-1 text-xs break-words text-quiet">{e}</p>
              ))}
            </details>
          </li>
        ))}
      </ul>
      <p className="mt-4 text-sm text-quiet">
        {t("A heuristic to decide what to look at first, not the probability of a bug. Select a factor for its evidence.")}
      </p>
    </div>
  );
}
