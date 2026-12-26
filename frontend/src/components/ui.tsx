import type { ReactNode } from "react";

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-semibold">{title}</h1>
      {children}
    </header>
  );
}

/** Loading, error and empty states in one place. */
export function Loaded<T>({
  data,
  error,
  empty,
  children,
}: {
  data: T[] | null;
  error: string;
  empty: string;
  children: (items: T[]) => ReactNode;
}) {
  if (error)
    return (
      <p role="alert" className="card text-red-700">
        {error}
      </p>
    );
  if (!data) return <p className="card text-slate-500">Loading…</p>;
  if (!data.length) return <p className="card text-slate-500">{empty}</p>;
  return <>{children(data)}</>;
}

export function Badge({ tone = "grey", children }: { tone?: "green" | "grey" | "red" | "blue"; children: ReactNode }) {
  const colors = {
    green: "bg-emerald-50 text-emerald-700",
    grey: "bg-slate-100 text-slate-600",
    red: "bg-red-50 text-red-700",
    blue: "bg-blue-50 text-accent",
  };
  return <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${colors[tone]}`}>{children}</span>;
}

export const when = (value: string | null) => (value ? new Date(value).toLocaleString() : "—");

export const size = (bytes: number | null) =>
  bytes === null ? "—" : bytes < 1_048_576 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / 1_048_576).toFixed(1)} MB`;

export const duration = (seconds: number) =>
  `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
