/** One viewing session: the signaling socket plus the WebRTC connection. */

import { api, freshToken, type Permissions } from "./api";
import { Recorder, type Progress } from "./recorder";

export type Phase = "idle" | "connecting" | "waiting" | "live" | "reconnecting" | "ended";

export interface Monitor {
  index: number;
  name: string;
}

export interface Stats {
  latencyMs: number | null;
  width: number;
  height: number;
  fps: number;
  kbps: number;
  route: "direct" | "relay" | null;
}

export interface State {
  phase: Phase;
  message: string;
  permissions: Permissions;
  control: boolean;
  recording: Progress | null;
  monitors: Monitor[];
  monitor: number | null;
  stream: MediaStream | null;
  stats: Stats | null;
}

const NONE: Permissions = { viewing: false, recording: false, remote_control: false };

export const initialState: State = {
  phase: "idle",
  message: "",
  permissions: NONE,
  control: false,
  recording: null,
  monitors: [],
  monitor: null,
  stream: null,
  stats: null,
};

const END_REASONS: Record<string, string> = {
  rejected_by_device: "Your friend did not allow the connection.",
  consent_timeout: "Nobody answered the request in time.",
  stopped_by_device: "Your friend stopped sharing.",
  access_revoked: "Your friend removed your access.",
  device_disconnected: "The remote laptop went offline.",
  viewer_signed_in_elsewhere: "Your account signed in somewhere else.",
  max_duration: "The maximum session length was reached.",
  server_restarted: "The server restarted. Connect again.",
};

export class RemoteSession {
  state: State = initialState;
  private socket: WebSocket | null = null;
  private peer: RTCPeerConnection | null = null;
  private channel: RTCDataChannel | null = null;
  private sessionId: string | null = null;
  private iceServers: RTCIceServer[] = [];
  private recorder: Recorder | null = null;
  private ping = 0;
  private statsTimer = 0;
  private retries = 0;
  private closed = false;
  private lastBytes = { at: 0, bytes: 0 };
  private queue: Promise<unknown> = Promise.resolve();
  private quality = 1080;

  constructor(
    private deviceId: string,
    private deviceName: string,
    private userId: string,
    private onChange: (state: State) => void,
  ) {}

  private set(patch: Partial<State>) {
    this.state = { ...this.state, ...patch };
    this.onChange(this.state);
  }

  async connect(quality: number) {
    this.quality = quality;
    this.closed = false;
    this.set({ ...initialState, phase: "connecting", message: "Connecting to the server" });
    await this.openSocket();
  }

  private async openSocket() {
    let token: string;
    try {
      token = await freshToken();
    } catch {
      return this.finish("Please sign in again.");
    }
    if (this.closed) return;
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${scheme}://${location.host}/ws/signaling`);
    this.socket = socket;
    socket.onopen = () => this.send({ type: "auth", role: "viewer", access_token: token });
    // Handle messages strictly in order: candidates must not overtake their offer.
    socket.onmessage = (event) => {
      this.queue = this.queue.then(() => this.handle(JSON.parse(event.data))).catch((error) => console.error(error));
    };
    socket.onclose = (event) => this.socketClosed(socket, event.code);
    window.clearInterval(this.ping);
    this.ping = window.setInterval(() => this.send({ type: "ping" }), 20_000);
  }

  private socketClosed(socket: WebSocket, code: number) {
    if (socket !== this.socket || this.closed) return;
    this.socket = null;
    if (code === 4001) return this.finish("This session was opened in another tab.");
    if (!this.sessionId || this.retries >= 5) return this.finish("Lost the connection to the server.");
    this.set({ phase: "reconnecting", message: "Reconnecting", control: false });
    window.setTimeout(() => !this.closed && this.openSocket(), 1000 * 2 ** this.retries++);
  }

  private send(message: object) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(message));
  }

  private sendForSession(message: Record<string, unknown>) {
    if (this.sessionId) this.send({ ...message, session_id: this.sessionId });
  }

  private async handle(message: any) {
    if (this.closed) return;
    if (message.type === "auth-ok") {
      this.retries = 0;
      if (!this.sessionId) return this.requestSession();
      if (!message.active_session_ids.includes(this.sessionId)) return this.finish("The session has ended.");
      return;
    }
    if (message.type === "error") {
      this.set({ message: message.detail });
      return;
    }
    if (message.session_id && message.session_id !== this.sessionId) return;
    switch (message.type) {
      case "session-started":
      case "session-resumed":
        this.iceServers = message.ice_servers;
        this.set({
          permissions: message.permissions,
          message: "Allowed. Starting video",
          control: false,
        });
        break;
      case "offer":
        await this.answer(message.sdp);
        break;
      case "permissions-changed":
        this.set({
          permissions: message.permissions,
          control: this.state.control && message.permissions.remote_control,
        });
        break;
      case "control":
        this.set({ control: message.enabled });
        break;
      case "recording-started":
        this.startRecorder(message.recording_id);
        break;
      case "recording-stopped":
        await this.stopRecorder();
        break;
      case "peer-disconnected":
        this.set({ phase: "reconnecting", message: "The remote laptop is reconnecting", control: false });
        break;
      case "session-ended":
        this.finish(END_REASONS[message.reason] ?? "The session has ended.");
        break;
    }
  }

  private async requestSession() {
    try {
      const session = await api.createSession(this.deviceId);
      this.sessionId = session.id;
      this.set({ phase: "waiting", message: "Waiting for your friend to click Allow" });
    } catch (error) {
      this.finish((error as Error).message);
    }
  }

  private async answer(sdp: string) {
    this.closePeer();
    const peer = new RTCPeerConnection({ iceServers: this.iceServers });
    this.peer = peer;
    let answered = false;
    const early: (RTCIceCandidateInit | null)[] = [];
    peer.onicecandidate = (event) => {
      const candidate = event.candidate?.toJSON() ?? null;
      if (answered) this.sendForSession({ type: "ice-candidate", candidate });
      else early.push(candidate);
    };
    peer.ontrack = (event) => this.set({ stream: event.streams[0] ?? new MediaStream([event.track]) });
    peer.ondatachannel = (event) => {
      this.channel = event.channel;
      event.channel.onopen = () => this.sendForSession({ type: "quality-request", max_height: this.quality });
      event.channel.onmessage = (incoming) => {
        const data = JSON.parse(incoming.data);
        if (data.t === "monitors") this.set({ monitors: data.list, monitor: data.current });
      };
    };
    peer.onconnectionstatechange = () => {
      if (peer !== this.peer) return;
      if (peer.connectionState === "connected") {
        this.set({ phase: "live", message: "" });
        this.startStats();
      } else if (peer.connectionState === "disconnected") {
        this.set({ phase: "reconnecting", message: "The video connection is interrupted", control: false });
      } else if (peer.connectionState === "failed") {
        this.set({ phase: "reconnecting", message: "Retrying the video connection", control: false });
        this.sendForSession({ type: "request-offer" });
      }
    };
    await peer.setRemoteDescription({ type: "offer", sdp });
    await peer.setLocalDescription(await peer.createAnswer());
    this.sendForSession({ type: "answer", sdp: peer.localDescription!.sdp });
    answered = true;
    early.forEach((candidate) => this.sendForSession({ type: "ice-candidate", candidate }));
  }

  private startStats() {
    window.clearInterval(this.statsTimer);
    this.statsTimer = window.setInterval(async () => {
      if (!this.peer) return;
      const report = await this.peer.getStats();
      const stats: Stats = { latencyMs: null, width: 0, height: 0, fps: 0, kbps: 0, route: null };
      report.forEach((entry) => {
        if (entry.type === "inbound-rtp" && entry.kind === "video") {
          stats.width = entry.frameWidth ?? 0;
          stats.height = entry.frameHeight ?? 0;
          stats.fps = Math.round(entry.framesPerSecond ?? 0);
          const now = performance.now();
          if (this.lastBytes.at) {
            stats.kbps = Math.max(
              0,
              Math.round(((entry.bytesReceived - this.lastBytes.bytes) * 8) / (now - this.lastBytes.at)),
            );
          }
          this.lastBytes = { at: now, bytes: entry.bytesReceived };
        }
        if (entry.type === "candidate-pair" && entry.nominated && entry.state === "succeeded") {
          if (entry.currentRoundTripTime !== undefined) {
            stats.latencyMs = Math.round(entry.currentRoundTripTime * 1000);
          }
          const local = report.get(entry.localCandidateId);
          stats.route = local?.candidateType === "relay" ? "relay" : "direct";
        }
      });
      this.set({ stats });
    }, 1000);
  }

  private startRecorder(id: string) {
    if (!this.state.stream) return this.sendForSession({ type: "stop-recording" });
    try {
      this.recorder = new Recorder(
        this.state.stream,
        id,
        this.userId,
        this.deviceName,
        (recording) => this.recorder && this.set({ recording }),
        (message) => {
          this.set({ message });
          this.sendForSession({ type: "stop-recording" });
        },
      );
      this.set({ recording: { seconds: 0, size: 0 } });
    } catch (error) {
      this.set({ message: (error as Error).message });
      this.sendForSession({ type: "stop-recording" });
    }
  }

  private async stopRecorder() {
    const recorder = this.recorder;
    this.recorder = null;
    if (!recorder) return;
    this.set({ recording: null });
    const name = await recorder.stop();
    this.set({ message: `Saved ${name}` });
  }

  setControl(enabled: boolean) {
    if (!enabled) this.input({ t: "release" });
    this.sendForSession({ type: "control", enabled });
  }

  toggleRecording() {
    this.sendForSession({ type: this.state.recording ? "stop-recording" : "start-recording" });
  }

  setQuality(maxHeight: number) {
    this.quality = maxHeight;
    this.sendForSession({ type: "quality-request", max_height: maxHeight });
  }

  selectMonitor(index: number) {
    this.input({ t: "select-monitor", index });
  }

  input(message: object) {
    if (this.channel?.readyState === "open") this.channel.send(JSON.stringify(message));
  }

  disconnect() {
    this.sendForSession({ type: "stop-session" });
    this.finish("Disconnected.");
  }

  private closePeer() {
    window.clearInterval(this.statsTimer);
    this.lastBytes = { at: 0, bytes: 0 };
    this.channel = null;
    this.peer?.close();
    this.peer = null;
  }

  private finish(message: string) {
    if (this.closed) return;
    this.closed = true;
    void this.stopRecorder();
    this.closePeer();
    window.clearInterval(this.ping);
    this.socket?.close();
    this.socket = null;
    this.sessionId = null;
    this.set({ phase: "ended", message, control: false, stream: null, stats: null, monitors: [] });
  }
}
