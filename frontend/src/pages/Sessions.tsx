import { useCallback } from "react";
import { Link } from "react-router-dom";

import { Badge, Loaded, PageTitle, when } from "../components/ui";
import { useLoad } from "../hooks/useLoad";
import { api } from "../services/api";

export function Sessions() {
  const load = useCallback(async () => {
    const [sessions, devices] = await Promise.all([api.sessions(), api.devices()]);
    const names = new Map(devices.map((d) => [d.id, d.device_name]));
    return sessions.map((s) => ({ ...s, name: names.get(s.device_id) ?? "Removed device" }));
  }, []);
  const { data, error, reload } = useLoad(load, 5000);

  return (
    <>
      <PageTitle title="Live Sessions" />
      <Loaded data={data} error={error} empty="No sessions yet.">
        {(sessions) => (
          <ul className="space-y-3">
            {sessions.map((s) => {
              const open = s.session_status === "active" || s.session_status === "pending_consent";
              return (
                <li key={s.id} className="card flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="font-medium">{s.name}</p>
                    <p className="text-sm text-slate-500">
                      {when(s.created_at)}
                      {s.ended_at && ` to ${when(s.ended_at)}`}
                      {s.end_reason && ` · ${s.end_reason.replaceAll("_", " ")}`}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge tone={open ? "green" : "grey"}>{s.session_status.replace("_", " ")}</Badge>
                    {open && (
                      <>
                        <Link className="btn" to={`/live/${s.device_id}`}>
                          Open
                        </Link>
                        <button className="btn btn-danger" onClick={() => api.endSession(s.id).then(reload)}>
                          End
                        </button>
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Loaded>
    </>
  );
}
