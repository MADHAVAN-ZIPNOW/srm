import { Keyboard, Maximize, MousePointer2, PlugZap, Square, Circle, Unplug } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";

import { Badge, duration, PageTitle, size } from "../components/ui";
import { useAuth } from "../hooks/useAuth";
import { useLoad } from "../hooks/useLoad";
import { useRemoteInput } from "../hooks/useRemoteInput";
import { api } from "../services/api";
import { initialState, RemoteSession, type State } from "../services/remoteSession";

// Shortcuts your own computer would normally keep for itself.
const SHORTCUTS: [string, [string, string][]][] = [
  ["Alt+Tab", [["AltLeft", "Alt"], ["Tab", "Tab"]]],
  ["Win", [["MetaLeft", "Meta"]]],
  ["Win+E", [["MetaLeft", "Meta"], ["KeyE", "e"]]],
  ["Win+D", [["MetaLeft", "Meta"], ["KeyD", "d"]]],
  ["Alt+F4", [["AltLeft", "Alt"], ["F4", "F4"]]],
  ["Esc", [["Escape", "Escape"]]],
  ["Ctrl+Shift+Esc", [["ControlLeft", "Control"], ["ShiftLeft", "Shift"], ["Escape", "Escape"]]],
];

export function LiveViewer() {
  const { deviceId = "" } = useParams();
  const { user } = useAuth();
  const { data: devices } = useLoad(api.devices, 5000);
  const device = devices?.find((d) => d.id === deviceId);
  const [state, setState] = useState<State>(initialState);
  const [quality, setQuality] = useState(() => Number(localStorage.getItem("rd-quality") ?? 1080));
  const session = useRef<RemoteSession | null>(null);
  const surface = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);

  const send = useCallback((message: object) => session.current?.input(message), []);
  useRemoteInput(surface, video, state.control, send);

  useEffect(() => {
    if (video.current && video.current.srcObject !== state.stream) video.current.srcObject = state.stream;
  }, [state.stream]);

  // Leaving the page ends the session.
  useEffect(() => () => session.current?.disconnect(), [deviceId]);
  useEffect(() => {
    const leave = (event: BeforeUnloadEvent) => {
      if (state.recording) event.preventDefault();
    };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [state.recording]);

  const busy = !["idle", "ended"].includes(state.phase);
  const live = state.phase === "live";

  function connect() {
    session.current?.disconnect();
    session.current = new RemoteSession(deviceId, device!.device_name, user!.id, setState);
    void session.current.connect(quality);
  }

  async function fullscreen() {
    await surface.current?.requestFullscreen();
    // Chrome and Edge only: lets Alt+Tab, Windows and Esc reach the remote laptop. Hold Esc to leave.
    await (navigator as any).keyboard?.lock?.().catch(() => {});
    surface.current?.focus();
  }

  function shortcut(keys: [string, string][]) {
    keys.forEach(([code, key]) => send({ t: "key", a: "down", code, key }));
    [...keys].reverse().forEach(([code, key]) => send({ t: "key", a: "up", code, key }));
    surface.current?.focus();
  }

  return (
    <>
      <PageTitle title={device?.device_name ?? "Live desktop"}>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={live ? "green" : state.phase === "reconnecting" ? "red" : "grey"}>
            {live ? "Connected" : state.phase === "idle" ? "Not connected" : state.phase}
          </Badge>
          {state.stats && (
            <span className="text-sm text-slate-500" data-testid="stats">
              {state.stats.width}×{state.stats.height} · {state.stats.fps} fps · {state.stats.kbps} kbps ·{" "}
              {state.stats.latencyMs ?? "–"} ms · {state.stats.route ?? "…"}
            </span>
          )}
        </div>
      </PageTitle>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        {busy ? (
          <button className="btn btn-danger" onClick={() => session.current?.disconnect()}>
            <Unplug size={16} aria-hidden /> Disconnect
          </button>
        ) : (
          <button className="btn btn-primary" onClick={connect} disabled={device?.status !== "online"}>
            <PlugZap size={16} aria-hidden /> Connect
          </button>
        )}
        <button className="btn" onClick={fullscreen} disabled={!live}>
          <Maximize size={16} aria-hidden /> Fullscreen
        </button>
        <label className="flex items-center gap-2 text-sm">
          Resolution
          <select
            className="field w-auto"
            value={quality}
            onChange={(e) => {
              const value = Number(e.target.value);
              setQuality(value);
              localStorage.setItem("rd-quality", String(value));
              session.current?.setQuality(value);
            }}
          >
            <option value={480}>480p</option>
            <option value={720}>720p</option>
            <option value={1080}>1080p</option>
            <option value={2160}>Native</option>
          </select>
        </label>
        {state.monitors.length > 1 && (
          <label className="flex items-center gap-2 text-sm">
            Monitor
            <select
              className="field w-auto"
              value={state.monitor ?? undefined}
              onChange={(e) => session.current?.selectMonitor(Number(e.target.value))}
            >
              {state.monitors.map((m) => (
                <option key={m.index} value={m.index}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2" role="toolbar" aria-label="Control and recording">
        <button
          className={`btn ${state.control ? "btn-on" : ""}`}
          aria-pressed={state.control}
          disabled={!live || !state.permissions.remote_control}
          onClick={() => session.current?.setControl(!state.control)}
        >
          <MousePointer2 size={16} aria-hidden />
          <Keyboard size={16} aria-hidden />
          {state.control ? "Control is on" : "Control mouse and keyboard"}
        </button>
        <button
          className={`btn ${state.recording ? "btn-danger" : ""}`}
          disabled={!live || !state.permissions.recording}
          onClick={() => session.current?.toggleRecording()}
        >
          {state.recording ? <Square size={16} aria-hidden /> : <Circle size={16} aria-hidden />}
          {state.recording ? "Stop recording" : "Start recording"}
        </button>
        {state.recording && (
          <span className="text-sm font-medium text-red-700" role="status">
            ● {duration(state.recording.seconds)} · {size(state.recording.size)}
          </span>
        )}
        {busy && (
          <span className="text-xs text-slate-500">
            Allowed: view {state.permissions.viewing ? "✓" : "✗"} · record {state.permissions.recording ? "✓" : "✗"} ·
            control {state.permissions.remote_control ? "✓" : "✗"}
          </span>
        )}
      </div>

      {state.control && (
        <div className="mb-3 flex flex-wrap gap-2">
          {SHORTCUTS.map(([label, keys]) => (
            <button key={label} className="btn min-w-11 text-xs" onClick={() => shortcut(keys)}>
              {label}
            </button>
          ))}
        </div>
      )}

      {state.message && (
        <p role="status" className="mb-3 text-sm">
          {state.message}
        </p>
      )}

      <div
        ref={surface}
        tabIndex={0}
        aria-label="Remote desktop"
        className={`relative flex h-[70vh] items-center justify-center overflow-hidden rounded-xl bg-slate-900 ${
          state.control ? "cursor-none touch-none ring-2 ring-accent" : ""
        }`}
      >
        <video ref={video} autoPlay playsInline muted className="h-full w-full object-contain" />
        {!state.stream && (
          <p className="absolute text-sm text-slate-300">
            {busy ? state.message || "Waiting for video" : "The remote screen appears here"}
          </p>
        )}
      </div>
    </>
  );
}
