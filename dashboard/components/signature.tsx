import { t } from "@/lib/i18n";

const AUTHOR = "Mouatez Bourabha";

/** The signature of the author. The portfolio opens on a click, and nothing is loaded from it. */
export function Signature() {
  return (
    <a
      href="https://mouatezbourabha.netlify.app"
      target="_blank"
      rel="noreferrer"
      aria-label={t("Made by {0}, opens the portfolio", AUTHOR)}
      className="group flex items-center gap-3 rounded-md px-2 py-1.5 hover:bg-raised"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- a small static file */}
      <img src="/logo-mb.svg" alt="" width={40} height={28} className="h-7 w-10 shrink-0 object-contain" />
      <span className="leading-tight max-md:sr-only">
        <span className="block text-xs text-quiet">{t("Made by")}</span>
        <span className="block text-sm">{AUTHOR}</span>
      </span>
    </a>
  );
}
