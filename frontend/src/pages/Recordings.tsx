import { Download, Play, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Badge, duration, Loaded, PageTitle, size, when } from "../components/ui";
import { useAuth } from "../hooks/useAuth";
import { useLoad } from "../hooks/useLoad";
import { api, type Recording } from "../services/api";
import { download, fileName, recordingsStore, type LocalRecording } from "../services/recordingsStore";

interface Row {
  id: string;
  startedAt: string;
  local?: LocalRecording;
  server?: Recording;
}

export function Recordings() {
  const { user } = useAuth();
  const [playing, setPlaying] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [local, server] = await Promise.all([recordingsStore.list(user!.id), api.recordings()]);
    const rows = new Map<string, Row>(server.map((r) => [r.id, { id: r.id, startedAt: r.started_at, server: r }]));
    for (const item of local) {
      rows.set(item.id, { ...(rows.get(item.id) ?? { id: item.id, startedAt: item.startedAt }), local: item });
    }
    return [...rows.values()].sort((a, b) => b.startedAt.localeCompare(a.startedAt));
  }, [user]);
  const { data, error, reload } = useLoad(load);

  useEffect(
    () => () => {
      if (playing) URL.revokeObjectURL(playing);
    },
    [playing],
  );

  return (
    <>
      <PageTitle title="Recordings" />
      <p className="mb-4 text-sm text-slate-500">
        Video is stored only in this browser and your Downloads folder. The server keeps the time and size.
      </p>
      {playing && <video src={playing} controls autoPlay className="mb-4 max-h-[60vh] w-full rounded-xl bg-black" />}
      <Loaded data={data} error={error} empty="No recordings yet.">
        {(rows) => (
          <ul className="space-y-3">
            {rows.map(({ id, startedAt, local, server }) => (
              <li key={id} className="card flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-medium">{local ? fileName(local) : (server?.file_path ?? "Recording")}</p>
                  <p className="text-sm text-slate-500">
                    {when(startedAt)}
                    {local && ` · ${duration(local.seconds)}`} · {size(local?.size ?? server?.file_size ?? null)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {server && <Badge>{server.recording_status}</Badge>}
                  {local && !local.complete && server?.recording_status !== "recording" && (
                    <Badge tone="red">Recovered after an interruption</Badge>
                  )}
                  {local ? (
                    <>
                      <button
                        className="btn"
                        onClick={async () => setPlaying(URL.createObjectURL(await recordingsStore.blob(local)))}
                      >
                        <Play size={16} aria-hidden /> Play
                      </button>
                      <button
                        className="btn"
                        onClick={async () => download(await recordingsStore.blob(local), fileName(local))}
                      >
                        <Download size={16} aria-hidden /> Download
                      </button>
                      <button
                        className="btn"
                        aria-label="Delete from this browser"
                        onClick={async () => {
                          if (!confirm("Delete this recording from the browser?")) return;
                          setPlaying(null);
                          await recordingsStore.remove(id);
                          await reload();
                        }}
                      >
                        <Trash2 size={16} aria-hidden />
                      </button>
                    </>
                  ) : (
                    <span className="text-sm text-slate-500">File is not in this browser</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </>
  );
}
