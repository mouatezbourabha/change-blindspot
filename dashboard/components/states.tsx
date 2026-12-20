"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import type { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { t, tCode } from "@/lib/i18n";

/** Says what is going on, and for how long: a first scan of a large repository takes a while. */
export function Loading({ label }: { label: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <div role="status" className="py-10 text-quiet">
      <p className="text-ink">{label}…</p>
      {seconds >= 2 && <p className="text-sm">{seconds} s</p>}
      {seconds >= 8 && (
        <p className="mt-1 max-w-md text-sm">
          {t("The first scan of a large repository can take a minute. It is reused until a file changes.")}
        </p>
      )}
    </div>
  );
}

export function Failure({
  error,
  retry,
  className,
}: {
  error: ApiError;
  retry?: () => void;
  className?: string;
}) {
  return (
    <div role="alert" className={cn("rounded-md bg-breaks/10 px-3 py-2.5", className)}>
      <p className="text-sm whitespace-pre-wrap">{error.message}</p>
      {retry && (
        <Button variant="outline" size="sm" className="mt-2" onClick={retry}>
          {t("Try again")}
        </Button>
      )}
    </div>
  );
}

export const Empty = ({ children }: { children: React.ReactNode }) => (
  <p className="py-3 text-sm text-quiet">{children}</p>
);

export function Panel({
  title,
  aside,
  children,
  className,
}: {
  title: string;
  aside?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("min-w-0 rounded-lg border border-line bg-surface px-5 py-4", className)}>
      <div className="mb-2 flex min-h-7 items-center justify-between gap-4">
        <h2>{title}</h2>
        {aside && <div className="text-sm text-quiet">{aside}</div>}
      </div>
      {children}
    </section>
  );
}

/** One dot per kind of certainty. The word is always there too. */
export function Certainty({ status }: { status: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm whitespace-nowrap text-quiet">
      <span
        aria-hidden
        className={cn(
          "size-2 rounded-full border border-quiet",
          status === "confirmed" ? "bg-quiet" : "border-dashed",
        )}
      />
      {tCode(status)}
    </span>
  );
}
