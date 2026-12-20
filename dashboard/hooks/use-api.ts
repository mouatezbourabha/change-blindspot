"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, request } from "@/lib/api";

interface State<T> {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
}

/** Loads `path`, again whenever it changes. `null` loads nothing. */
export function useApi<T>(path: string | null) {
  const [state, setState] = useState<State<T>>({ data: undefined, error: undefined, loading: true });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (path === null) {
      setState({ data: undefined, error: undefined, loading: false });
      return;
    }
    let current = true;
    setState((s) => ({ ...s, error: undefined, loading: true }));
    request<T>(path).then(
      (data) => current && setState({ data, error: undefined, loading: false }),
      (error: ApiError) => current && setState({ data: undefined, error, loading: false }),
    );
    return () => {
      current = false;
    };
  }, [path, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { ...state, reload };
}

/** Runs one request at a time, started by the user. */
export function useAction<A extends unknown[], R>(run: (...args: A) => Promise<R>) {
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const start = async (...args: A): Promise<R | undefined> => {
    if (busy) return undefined;
    setBusy(true);
    setError(undefined);
    try {
      return await run(...args);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { start, busy, error };
}
