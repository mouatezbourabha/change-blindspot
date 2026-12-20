"use client";

import { useState } from "react";
import { useRepository } from "@/components/repository";
import { Failure } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAction } from "@/hooks/use-api";
import { request, type Settings } from "@/lib/api";
import { t } from "@/lib/i18n";

export function OpenRepository({ onOpened }: { onOpened: () => void }) {
  const { settings } = useRepository();
  const [path, setPath] = useState("");
  const { start, busy, error } = useAction((p: string) =>
    request<Settings>("/repository", "POST", { path: p }),
  );
  const open = async (p: string) => {
    if (await start(p)) onOpened();
  };
  const others = (settings?.recent ?? []).filter((r) => r !== settings?.repository);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void open(path.trim().replace(/^"|"$/g, ""));
      }}
    >
      <Label htmlFor="repository-path">{t("Folder")}</Label>
      <div className="mt-2 flex gap-2">
        <Input
          id="repository-path"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="C:\projects\my-app"
          className="code"
          autoComplete="off"
          spellCheck={false}
          required
        />
        <Button type="submit" disabled={busy || !path.trim()}>
          {t("Open")}
        </Button>
      </div>
      {error && <Failure error={error} className="mt-3" />}
      {others.length > 0 && (
        <div className="mt-5">
          <p className="text-sm text-quiet">{t("Opened before")}</p>
          <ul className="mt-1">
            {others.map((r) => (
              <li key={r}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void open(r)}
                  className="code w-full truncate rounded-md px-2 py-1.5 text-left hover:bg-raised"
                >
                  {r}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}
