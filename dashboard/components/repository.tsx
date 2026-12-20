"use client";

import { createContext, useContext } from "react";
import { useApi } from "@/hooks/use-api";
import type { Settings } from "@/lib/api";

interface Repository {
  settings: Settings | undefined;
  reload: () => void;
}
const Context = createContext<Repository>({ settings: undefined, reload: () => {} });

/** Shares the settings, which hold the open repository, with every page. */
export function RepositoryProvider({
  children,
}: {
  children: (state: ReturnType<typeof useApi<Settings>>) => React.ReactNode;
}) {
  const state = useApi<Settings>("/settings");
  return (
    <Context value={{ settings: state.data, reload: state.reload }}>{children(state)}</Context>
  );
}
export const useRepository = () => useContext(Context);
