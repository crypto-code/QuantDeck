const TOKEN_KEY = "alphascope.token";

let accessToken: string | null = localStorage.getItem(TOKEN_KEY);
let refreshing: Promise<boolean> | null = null;

/**
 * Cross-window auth sync. Desktop ticker windows (and browser tabs) share one refresh cookie
 * that rotates on every use, so token changes and logout are broadcast to every window and
 * refreshes are serialized with a Web Lock (see refreshToken).
 */
type AuthMessage = { type: "token"; token: string } | { type: "logout" };
const channel: BroadcastChannel | null =
  typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("alphascope.auth") : null;

channel?.addEventListener("message", (event: MessageEvent<AuthMessage>) => {
  const msg = event.data;
  if (msg?.type === "token" && typeof msg.token === "string") {
    accessToken = msg.token;
  } else if (msg?.type === "logout") {
    accessToken = null;
    window.dispatchEvent(new CustomEvent("alphascope:logout-sync"));
  }
});

export function getToken(): string | null {
  return accessToken;
}

export function setToken(token: string | null, broadcast = true): void {
  accessToken = token;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
  if (broadcast) channel?.postMessage(token ? { type: "token", token } : { type: "logout" });
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

async function doRefresh(): Promise<boolean> {
  try {
    const res = await fetch("/api/auth/refresh", { method: "POST", credentials: "include" });
    if (!res.ok) return false;
    const data = await res.json();
    setToken(data.access_token);
    return true;
  } catch {
    return false;
  }
}

/**
 * Refresh the access token. `stale` is the token that just got a 401: after taking the
 * cross-window lock we re-check storage, and if another window already refreshed we adopt
 * its token instead of spending (and revoking) the rotated refresh cookie again.
 */
export function refreshToken(stale: string | null = accessToken): Promise<boolean> {
  if (!refreshing) {
    const run = async () => {
      const current = localStorage.getItem(TOKEN_KEY);
      if (current && current !== stale) {
        setToken(current, false);
        return true;
      }
      return doRefresh();
    };
    const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
    refreshing = (locks ? locks.request("alphascope.refresh", run) : run()).finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  retry = true,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const sent = accessToken;
  if (sent) headers.set("Authorization", `Bearer ${sent}`);

  let res: Response;
  try {
    res = await fetch(path, { ...init, headers, credentials: "include" });
  } catch (err) {
    throw new ApiError(0, `Network error: ${(err as Error).message}`);
  }

  if (res.status === 401 && retry) {
    const ok = await refreshToken(sent);
    if (ok) return request<T>(path, init, false);
    setToken(null);
    window.dispatchEvent(new CustomEvent("alphascope:unauthorized"));
  }

  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? body;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** Build an SSE URL with the JWT as a query param (EventSource can't send Authorization headers). */
export function sseUrl(path: string): string {
  const token = getToken();
  return token ? `${path}?token=${encodeURIComponent(token)}` : path;
}

export function wsUrl(path: string, params: Record<string, string | undefined> = {}): string {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const token = getToken();
  if (token) search.set("token", token);
  const query = search.toString();
  return `${protocol}://${window.location.host}${path}${query ? `?${query}` : ""}`;
}

/** Authenticated file download (e.g. CSV exports) — plain <a href> can't send the bearer token. */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const sent = accessToken;
  const doFetch = () =>
    fetch(path, {
      credentials: "include",
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    });
  let res = await doFetch();
  if (res.status === 401 && (await refreshToken(sent))) res = await doFetch();
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? body;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
