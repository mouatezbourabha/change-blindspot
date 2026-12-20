"use client";

import { useEffect, useId, useState } from "react";
import { Input } from "@/components/ui/input";
import { useApi } from "@/hooks/use-api";
import type { SymbolMatch } from "@/lib/api";
import { shortName } from "@/lib/format";
import { t, tCode } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** A search field over the symbols and files of the repository, usable with the keyboard. */
export function SymbolPicker({
  id,
  onPick,
  files = true,
  symbols = true,
  placeholder = t("Name of a function, class or file"),
}: {
  id: string;
  onPick: (match: SymbolMatch) => void;
  files?: boolean;
  symbols?: boolean;
  placeholder?: string;
}) {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const list = useId();
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 150);
    return () => clearTimeout(timer);
  }, [text]);
  const { data, loading, error } = useApi<SymbolMatch[]>(
    query ? `/search?limit=30&q=${encodeURIComponent(query)}` : null,
  );
  const matches = (data ?? [])
    .filter((m) => (m.kind === "file" ? files : symbols))
    .slice(0, 10);
  const pick = (m: SymbolMatch | undefined) => {
    if (!m) return;
    onPick(m);
    setText("");
    setQuery("");
    setOpen(false);
  };
  const showing = open && query !== "";
  return (
    <div className="relative" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <Input
        id={id}
        role="combobox"
        aria-expanded={showing}
        aria-controls={list}
        aria-activedescendant={showing && matches[active] ? `${list}-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        value={text}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setText(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, matches.length - 1));
          else if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
          else if (e.key === "Enter" && showing) pick(matches[active]);
          else if (e.key === "Escape") setOpen(false);
          else return;
          e.preventDefault();
        }}
      />
      {showing && (
        <ul
          id={list}
          role="listbox"
          className="absolute z-30 mt-1 max-h-80 w-full min-w-72 overflow-auto rounded-md border border-input bg-surface p-1 shadow-lg"
        >
          {matches.map((m, i) => (
            <li
              key={m.id}
              id={`${list}-${i}`}
              role="option"
              aria-selected={i === active}
              tabIndex={-1}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(m)}
              className={cn("cursor-pointer rounded-sm px-2 py-1.5", i === active && "bg-raised")}
            >
              <span className="code block truncate">{shortName(m.id)}</span>
              <span className="block truncate text-xs text-quiet">
                {m.kind === "file" ? m.file : t("{0} in {1}", tCode(m.kind), `${m.file}:${m.line}`)}
              </span>
            </li>
          ))}
          {matches.length === 0 && (
            <li className="px-2 py-1.5 text-sm text-quiet">
              {error ? error.message : loading ? t("Searching…") : t("Nothing is called “{0}”.", query)}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
