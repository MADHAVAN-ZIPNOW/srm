import { useCallback, useEffect, useState } from "react";

/** Loads data for a page, with loading and error states, optionally refreshing on a timer. */
export function useLoad<T>(load: () => Promise<T>, everyMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");

  const reload = useCallback(
    () =>
      load()
        .then((value) => {
          setData(value);
          setError("");
        })
        .catch((problem: Error) => setError(problem.message)),
    [load],
  );

  useEffect(() => {
    void reload();
    if (!everyMs) return;
    const timer = setInterval(reload, everyMs);
    return () => clearInterval(timer);
  }, [reload, everyMs]);

  return { data, error, reload };
}
