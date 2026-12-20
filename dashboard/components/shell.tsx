"use client";

import { Clock, FlaskConical, FolderOpen, FolderTree, GitCompareArrows, LayoutList, Moon, Settings2, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { OpenRepository } from "@/components/open-repository";
import { RepositoryProvider } from "@/components/repository";
import { Signature } from "@/components/signature";
import { Failure, Loading } from "@/components/states";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { preferredLanguage, setLanguage, t } from "@/lib/i18n";

const PAGES = [
  { href: "/", label: "Overview", icon: LayoutList },
  { href: "/explorer/", label: "Explorer", icon: FolderTree },
  { href: "/impact/", label: "Impact", icon: GitCompareArrows },
  { href: "/simulator/", label: "Simulator", icon: FlaskConical },
  { href: "/history/", label: "History", icon: Clock },
  { href: "/settings/", label: "Settings", icon: Settings2 },
];

/** A change, and the part of its consequences that is out of sight. */
function Mark() {
  return (
    <svg viewBox="0 0 22 22" className="size-[22px] shrink-0" aria-hidden>
      <path d="M11 2a9 9 0 1 1-6.4 15.4L11 11z" fill="var(--ink)" />
      <path d="M11 2a9 9 0 0 0-6.4 15.4" fill="none" stroke="var(--control)" strokeWidth="1.6" strokeDasharray="2.6 2.4" />
      <circle cx="11" cy="11" r="2.8" fill="var(--origin)" stroke="var(--ground)" strokeWidth="1.4" />
    </svg>
  );
}

function ThemeToggle() {
  const [dark, setDark] = useState(true);
  useEffect(() => setDark(document.documentElement.classList.contains("dark")), []);
  const toggle = () => {
    document.documentElement.classList.toggle("dark", !dark);
    localStorage.setItem("theme", dark ? "light" : "dark");
    setDark(!dark);
  };
  const Icon = dark ? Sun : Moon;
  return (
    <button onClick={toggle} className="flex h-8 items-center gap-2.5 rounded-md px-2 text-sm text-quiet hover:text-ink">
      <Icon className="size-4" strokeWidth={1.6} />
      <span className="max-md:sr-only">{dark ? t("Light theme") : t("Dark theme")}</span>
    </button>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [choosing, setChoosing] = useState(false);
  // The pages are built in English. The language is known here, before anything is loaded.
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const language = preferredLanguage(localStorage.getItem("language"), navigator.language);
    setLanguage(language);
    document.documentElement.lang = language;
    setReady(true);
  }, []);
  if (!ready) return null;
  return (
    <RepositoryProvider>
      {({ data: settings, error, reload }) => {
        const repository = settings?.repository;
        const name = repository?.split(/[\\/]/).at(-1);
        return (
          <div className="md:grid md:min-h-dvh md:grid-cols-[216px_minmax(0,1fr)]">
            <aside className="flex items-center gap-3 border-line px-3 py-2.5 max-md:border-b md:sticky md:top-0 md:h-dvh md:flex-col md:items-stretch md:gap-0 md:border-r md:py-5">
              <Link href="/" className="flex items-center gap-2.5 px-2 font-semibold">
                <Mark />
                <span className="max-sm:sr-only">{t("Change Blindspot")}</span>
              </Link>
              <Dialog open={choosing} onOpenChange={setChoosing}>
                <DialogTrigger className="flex min-w-0 items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm text-quiet hover:bg-raised hover:text-ink md:mt-5">
                  <FolderOpen className="size-4 shrink-0" strokeWidth={1.6} />
                  <span className="truncate">{name ?? t("Open a repository")}</span>
                </DialogTrigger>
                <DialogContent>
                  <DialogHeader>
                    <DialogTitle>{t("Open a repository")}</DialogTitle>
                    <DialogDescription>
                      {t("A folder on this computer. It is read, never modified or uploaded.")}
                    </DialogDescription>
                  </DialogHeader>
                  <OpenRepository
                    onOpened={() => {
                      setChoosing(false);
                      reload();
                    }}
                  />
                </DialogContent>
              </Dialog>
              <nav
                aria-label={t("Pages")}
                className="max-md:fixed max-md:inset-x-0 max-md:bottom-0 max-md:z-20 max-md:flex max-md:justify-around max-md:border-t max-md:border-line max-md:bg-ground max-md:pb-1 md:mt-5 md:flex md:flex-col md:gap-0.5"
              >
                {PAGES.map(({ href, label, icon: Icon }) => {
                  const active = href === "/" ? path === "/" : path.startsWith(href.slice(0, -1));
                  return (
                    <Link
                      key={href}
                      href={href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md px-2 text-sm text-quiet hover:text-ink max-md:flex-col max-md:gap-1 max-md:py-2 max-md:text-[11px] md:h-8",
                        active && "font-medium text-ink md:bg-raised",
                      )}
                    >
                      <Icon className={cn("size-4", active && "text-origin")} strokeWidth={1.6} />
                      {t(label)}
                    </Link>
                  );
                })}
              </nav>
              <div className="ml-auto flex items-center gap-1 md:mt-auto md:ml-0 md:flex-col md:items-stretch md:gap-3">
                <ThemeToggle />
                <div className="border-line md:border-t md:pt-3">
                  <Signature />
                </div>
              </div>
            </aside>
            <main className="min-w-0 px-4 pt-6 pb-24 md:px-8 md:pt-7 md:pb-12">
              {error ? (
                <Failure error={error} retry={reload} />
              ) : !settings ? (
                <Loading label={t("Starting")} />
              ) : repository || path.startsWith("/settings") ? (
                // A new repository means new data everywhere.
                <div key={repository}>{children}</div>
              ) : (
                <div className="mx-auto max-w-xl pt-[12vh]">
                  <h1>{t("Which repository do you want to change?")}</h1>
                  <p className="mt-2 mb-6 text-quiet">
                    {t("Change Blindspot reads a Python, TypeScript or JavaScript project on this computer and shows what a change can affect, before you make it.")}
                  </p>
                  <OpenRepository onOpened={reload} />
                </div>
              )}
            </main>
          </div>
        );
      }}
    </RepositoryProvider>
  );
}
