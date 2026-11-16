/**
 * Window management: main window with persisted bounds, chromeless ticker windows,
 * hardened webPreferences and external-link handling.
 */
import fs from "node:fs";
import path from "node:path";
import { app, BrowserWindow, Rectangle, screen, shell } from "electron";

const SYMBOL_RE = /^[A-Z0-9][A-Z0-9.\-^=]{0,14}$/;

interface WindowState {
  main?: Rectangle & { maximized?: boolean };
  tickers?: string[]; // ticker windows open at quit, restored on next launch
}

function stateFile(): string {
  return path.join(app.getPath("userData"), "window-state.json");
}

function loadState(): WindowState {
  try {
    return JSON.parse(fs.readFileSync(stateFile(), "utf8"));
  } catch {
    return {};
  }
}

function saveState(state: WindowState): void {
  try {
    fs.writeFileSync(stateFile(), JSON.stringify(state));
  } catch {
    /* best effort */
  }
}

/** Keep restored bounds on a visible display. */
function visible(bounds?: Rectangle): Rectangle | undefined {
  if (!bounds) return undefined;
  const area = screen.getDisplayMatching(bounds).workArea;
  const overlaps =
    bounds.x < area.x + area.width && bounds.x + bounds.width > area.x &&
    bounds.y < area.y + area.height && bounds.y + bounds.height > area.y;
  return overlaps ? bounds : undefined;
}

export function normalizeSymbol(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const s = raw.trim().toUpperCase();
  return SYMBOL_RE.test(s) ? s : null;
}

export class WindowManager {
  main: BrowserWindow | null = null;
  private tickers = new Map<string, BrowserWindow>();
  private state = loadState();
  private quitting = false;

  constructor(private origin: string, private readonly preload: string) {}

  setOrigin(origin: string): void {
    this.origin = origin;
  }

  markQuitting(): void {
    this.quitting = true;
    this.state.tickers = [...this.tickers.keys()];
    saveState(this.state);
  }

  private isAppUrl(url: string): boolean {
    try {
      return new URL(url).origin === this.origin;
    } catch {
      return false;
    }
  }

  private harden(win: BrowserWindow): void {
    const contents = win.webContents;
    // Links to other origins open in the system browser; app links stay in-app.
    contents.setWindowOpenHandler(({ url }) => {
      if (this.isAppUrl(url)) {
        const m = new URL(url).pathname.match(/^\/ticker\/([^/]+)/);
        const sym = m ? normalizeSymbol(decodeURIComponent(m[1])) : null;
        if (sym) this.openTicker(sym);
        return { action: "deny" };
      }
      if (/^https?:\/\//.test(url)) void shell.openExternal(url);
      return { action: "deny" };
    });
    contents.on("will-navigate", (event, url) => {
      if (!this.isAppUrl(url)) {
        event.preventDefault();
        if (/^https?:\/\//.test(url)) void shell.openExternal(url);
      }
    });
    contents.on("will-attach-webview", (event) => event.preventDefault());
  }

  private webPreferences(): Electron.WebPreferences {
    return {
      preload: this.preload,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false,
    };
  }

  createMain(): BrowserWindow {
    if (this.main && !this.main.isDestroyed()) {
      this.focusMain();
      return this.main;
    }
    const saved = visible(this.state.main);
    const win = new BrowserWindow({
      width: saved?.width ?? 1440,
      height: saved?.height ?? 900,
      x: saved?.x,
      y: saved?.y,
      minWidth: 960,
      minHeight: 600,
      backgroundColor: "#070b11",
      title: "AlphaScope",
      show: false,
      webPreferences: this.webPreferences(),
    });
    if (this.state.main?.maximized) win.maximize();
    this.harden(win);
    win.once("ready-to-show", () => win.show());
    const persist = () => {
      if (win.isDestroyed()) return;
      this.state.main = { ...win.getNormalBounds(), maximized: win.isMaximized() };
      saveState(this.state);
    };
    win.on("resized", persist);
    win.on("moved", persist);
    win.on("close", (event) => {
      persist();
      // macOS: closing the main window hides it (app stays in the dock/tray).
      if (process.platform === "darwin" && !this.quitting) {
        event.preventDefault();
        win.hide();
      }
    });
    win.on("closed", () => {
      this.main = null;
    });
    void win.loadURL(`${this.origin}/`);
    this.main = win;
    return win;
  }

  focusMain(): void {
    const win = this.main;
    if (!win || win.isDestroyed()) {
      this.createMain();
      return;
    }
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  }

  openTicker(symbol: string): BrowserWindow | null {
    const sym = normalizeSymbol(symbol);
    if (!sym) return null;
    const existing = this.tickers.get(sym);
    if (existing && !existing.isDestroyed()) {
      existing.show();
      existing.focus();
      return existing;
    }
    const win = new BrowserWindow({
      width: 1100,
      height: 760,
      minWidth: 640,
      minHeight: 480,
      backgroundColor: "#070b11",
      title: `${sym} · AlphaScope`,
      show: false,
      webPreferences: this.webPreferences(),
    });
    this.harden(win);
    win.once("ready-to-show", () => win.show());
    win.on("closed", () => {
      this.tickers.delete(sym);
      if (!this.quitting) {
        this.state.tickers = [...this.tickers.keys()];
        saveState(this.state);
      }
    });
    void win.loadURL(`${this.origin}/ticker/${encodeURIComponent(sym)}?window=1`);
    this.tickers.set(sym, win);
    return win;
  }

  restoreTickers(): void {
    for (const sym of this.state.tickers ?? []) this.openTicker(sym);
  }

  reloadAll(): void {
    for (const win of BrowserWindow.getAllWindows()) if (!win.isDestroyed()) win.webContents.reload();
  }
}
