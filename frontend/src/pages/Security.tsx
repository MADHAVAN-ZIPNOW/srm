import { Loaded, PageTitle, when } from "../components/ui";
import { useLoad } from "../hooks/useLoad";
import { api } from "../services/api";

export function Security() {
  const { data, error } = useLoad(api.auditLogs, 10000);
  return (
    <>
      <PageTitle title="Security" />
      <p className="mb-4 text-sm text-slate-500">
        Sign-ins, pairing, permission changes, sessions, control and recordings for your account and devices.
      </p>
      <Loaded data={data} error={error} empty="Nothing recorded yet.">
        {(entries) => (
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">When</th>
                  <th className="px-4 py-3 font-medium">What happened</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.id} className="border-b border-slate-100 last:border-0">
                    <td className="px-4 py-2 whitespace-nowrap">{when(entry.timestamp)}</td>
                    <td className="px-4 py-2">{entry.action.replaceAll(".", " · ").replaceAll("_", " ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
    </>
  );
}
