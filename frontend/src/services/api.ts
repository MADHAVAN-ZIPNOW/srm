/** REST calls. The access token lives only in memory; the refresh token is an HttpOnly cookie. */

export interface User {
  id: string;
  username: string;
  email: string;
}

export interface Permissions {
  viewing: boolean;
  recording: boolean;
  remote_control: boolean;
}

export interface Viewer {
  id: string;
  username: string;
  email: string;
  approval_status: string;
  viewing_permission: boolean;
  recording_permission: boolean;
  remote_control_permission: boolean;
}

export interface Device {
  id: string;
  device_name: string;
  operating_system: string;
  status: "online" | "offline";
  last_seen: string | null;
  is_owner: boolean;
  my_access: string | null;
  my_permissions: Permissions | null;
  authorized_viewers: Viewer[];
}

export interface Session {
  id: string;
  device_id: string;
  session_status: string;
  started_at: string | null;
  ended_at: string | null;
  end_reason: string | null;
  created_at: string;
}

export interface Recording {
  id: string;
  sharing_session_id: string;
  recording_status: string;
  started_at: string;
  ended_at: string | null;
  file_path: string | null;
  file_size: number | null;
}

export interface AuditEntry {
  id: string;
  action: string;
  timestamp: string;
  device_id: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onSignedOut: () => void = () => {};

export const setSignedOutHandler = (handler: () => void) => {
  onSignedOut = handler;
};

async function doRefresh(): Promise<boolean> {
  const response = await fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!response.ok) {
    accessToken = null;
    return false;
  }
  accessToken = (await response.json()).access_token;
  return true;
}

/** One refresh at a time, across tabs too: a token used twice ends the whole login. */
export function refresh(): Promise<boolean> {
  refreshing ??= (
    navigator.locks ? navigator.locks.request("rd-refresh", doRefresh) : doRefresh()
  ).finally(() => {
    refreshing = null;
  });
  return refreshing;
}

export async function freshToken(): Promise<string> {
  if (!(await refresh()) || !accessToken) {
    onSignedOut();
    throw new ApiError(401, "Please sign in again");
  }
  return accessToken;
}

async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401 && !retried && !path.startsWith("/auth/log")) {
    if (await refresh()) return request(method, path, body, true);
    onSignedOut();
  }
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    const message = Array.isArray(detail)
      ? detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join("; ")
      : (detail ?? "Something went wrong");
    throw new ApiError(response.status, message);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  async login(email: string, password: string) {
    const tokens = await request<{ access_token: string }>("POST", "/auth/login", { email, password });
    accessToken = tokens.access_token;
  },
  register: (username: string, email: string, password: string) =>
    request("POST", "/auth/register", { username, email, password }),
  async logout() {
    await request("POST", "/auth/logout").finally(() => {
      accessToken = null;
    });
  },
  me: () => request<User>("GET", "/auth/me"),
  devices: () => request<Device[]>("GET", "/devices"),
  removeDevice: (id: string) => request<void>("DELETE", `/devices/${id}`),
  removeViewer: (deviceId: string, viewerId: string) =>
    request<void>("DELETE", `/devices/${deviceId}/viewers/${viewerId}`),
  claim: (code: string) =>
    request<{ device_name: string; approval_status: string }>("POST", "/pairing/claim", { code }),
  createSession: (deviceId: string) => request<Session>("POST", "/sessions", { device_id: deviceId }),
  sessions: () => request<Session[]>("GET", "/sessions"),
  endSession: (id: string) => request<void>("POST", `/sessions/${id}/end`),
  recordings: () => request<Recording[]>("GET", "/recordings"),
  saveRecordingFile: (id: string, file_name: string, file_size: number) =>
    request<Recording>("PUT", `/recordings/${id}/file`, { file_name, file_size }),
  auditLogs: () => request<AuditEntry[]>("GET", "/audit-logs"),
};
