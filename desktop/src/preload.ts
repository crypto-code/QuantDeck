/**
 * Minimal, typed bridge exposed to the web UI as `window.alphascope`.
 * Runs sandboxed with contextIsolation: only these whitelisted IPC calls cross over.
 */
import { contextBridge, ipcRenderer } from "electron";

const api = {
  isDesktop: true as const,
  openTicker: (symbol: string): Promise<boolean> => ipcRenderer.invoke("open-ticker", String(symbol)),
  notify: (title: string, body: string): Promise<void> =>
    ipcRenderer.invoke("notify", String(title).slice(0, 120), String(body).slice(0, 400)),
  backendStatus: (): Promise<Record<string, string>> => ipcRenderer.invoke("backend-status"),
  version: (): Promise<string> => ipcRenderer.invoke("app-version"),
};

contextBridge.exposeInMainWorld("alphascope", api);
