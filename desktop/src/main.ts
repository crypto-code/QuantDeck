/**
 * AlphaScope desktop entry: single instance → pick ports → spawn backend → open windows.
 */
import path from "node:path";
import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, Notification, shell, Tray } from "electron";
import { Backend, choosePorts, ServiceName } from "./backend";
import { normalizeSymbol, WindowManager } from "./windows";

let backend: Backend | null = null;
let windows: WindowManager | null = null;
let tray: Tray | null = null;
let splash: BrowserWindow | null = null;

const SPLASH_HTML = `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>html,body{margin:0;height:100%;background:#070b11;color:#c3cfdf;font:14px -apple-system,Segoe UI,sans-serif;
display:flex;align-items:center;justify-content:center;flex-direction:column;-webkit-app-region:drag}
b{color:#e6edf7;font-size:20px;margin-bottom:8px}</style></head>
<body><b>AlphaScope</b><span>Starting local services…</span></body></html>`;

function showSplash(): void {
  splash = new BrowserWindow({
    width: 360, height: 200, frame: false, resizable: false, show: true, backgroundColor: "#070b11",
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
  });
  void splash.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(SPLASH_HTML)}`);
}

function closeSplash(): void {
  if (splash && !splash.isDestroyed()) splash.close();
  splash = null;
}

function updateTray(status: Record<ServiceName, string>): void {
  if (!tray) return;
  tray.setToolTip(`AlphaScope — API: ${status.api}, ML worker: ${status.worker}`);
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "Open AlphaScope", click: () => windows?.focusMain() },
      { type: "separator" },
      { label: `API: ${status.api}`, enabled: false },
      { label: `ML worker: ${status.worker}`, enabled: false },
      { type: "separator" },
      { label: "Open logs folder", click: () => void shell.openPath(path.join(app.getPath("userData"), "logs")) },
      { label: "Quit", role: "quit" },
    ]),
  );
}

function createTray(): void {
  const iconPath = app.isPackaged
    ? path.join(process.resourcesPath, "trayTemplate.png")
    : path.join(__dirname, "..", "build", "trayTemplate.png");
  const icon = nativeImage.createFromPath(iconPath);
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  if (icon.isEmpty()) tray.setTitle("α"); // macOS menu-bar text fallback when no icon is bundled
  tray.on("click", () => windows?.focusMain());
  updateTray({ api: "starting", worker: "starting" });
}

function registerIpc(): void {
  ipcMain.handle("open-ticker", (_e, raw: unknown) => {
    const sym = normalizeSymbol(raw);
    if (!sym || !windows) return false;
    windows.openTicker(sym);
    return true;
  });
  ipcMain.handle("notify", (_e, title: unknown, body: unknown) => {
    if (!Notification.isSupported()) return;
    const n = new Notification({ title: String(title ?? "AlphaScope"), body: String(body ?? "") });
    n.on("click", () => windows?.focusMain());
    n.show();
  });
  ipcMain.handle("backend-status", () => ({ ...(backend?.status ?? {}) }));
  ipcMain.handle("app-version", () => app.getVersion());
}

async function boot(): Promise<void> {
  showSplash();
  createTray();
  registerIpc();
  const ports = await choosePorts();
  backend = new Backend(ports, updateTray);
  const ok = await backend.start();
  closeSplash();
  if (!ok) {
    const logs = path.join(app.getPath("userData"), "logs");
    const choice = await dialog.showMessageBox({
      type: "error",
      title: "AlphaScope",
      message: "The local API did not start.",
      detail: `Check the logs in ${logs}.`,
      buttons: ["Open logs", "Quit"],
    });
    if (choice.response === 0) await shell.openPath(logs);
    app.quit();
    return;
  }
  windows = new WindowManager(backend.apiOrigin, path.join(__dirname, "preload.js"));
  windows.createMain();
  windows.restoreTickers();
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", (_e, argv) => {
    // `alphascope --ticker=AAPL` from a second launch opens a ticker window in the running app.
    const arg = argv.find((a) => a.startsWith("--ticker="));
    const sym = arg ? normalizeSymbol(arg.slice("--ticker=".length)) : null;
    if (sym) windows?.openTicker(sym);
    else windows?.focusMain();
  });

  app.on("web-contents-created", (_e, contents) => {
    contents.on("will-attach-webview", (event) => event.preventDefault());
  });

  app.whenReady().then(boot).catch((err) => {
    dialog.showErrorBox("AlphaScope", String(err?.stack || err));
    app.quit();
  });

  app.on("activate", () => windows?.focusMain());
  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });

  let stopped = false;
  app.on("before-quit", (event) => {
    windows?.markQuitting();
    if (stopped || !backend) return;
    event.preventDefault();
    void backend.stop().finally(() => {
      stopped = true;
      app.quit();
    });
  });
}
