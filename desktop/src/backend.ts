/**
 * Spawns and supervises the Python backend (API + ML worker).
 *
 * Dev:       <repo>/backend/.venv/bin/python -m app.cli api|worker   (cwd = backend/)
 * Packaged:  <resources>/backend/alphascope[.exe] api|worker         (PyInstaller one-folder)
 *
 * Ports: reuse the ports from the previous launch when they are still free (keeps the web
 * origin stable so localStorage survives), otherwise pick fresh free ports.
 */
import { ChildProcess, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { app } from "electron";

export type ServiceName = "api" | "worker";

export interface Ports {
  api: number;
  worker: number;
}

const HEALTH_TIMEOUT_MS = 90_000;
const MAX_BACKOFF_MS = 30_000;

function portFile(): string {
  return path.join(app.getPath("userData"), "ports.json");
}

function isFree(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once("error", () => resolve(false));
    srv.once("listening", () => srv.close(() => resolve(true)));
    srv.listen(port, "127.0.0.1");
  });
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      srv.close(() => resolve(port));
    });
  });
}

export async function choosePorts(): Promise<Ports> {
  let previous: Partial<Ports> = {};
  try {
    previous = JSON.parse(fs.readFileSync(portFile(), "utf8"));
  } catch {
    /* first launch */
  }
  const pick = async (p?: number) => (p && p > 1024 && (await isFree(p)) ? p : freePort());
  const api = await pick(previous.api);
  let worker = await pick(previous.worker);
  if (worker === api) worker = await freePort();
  const ports = { api, worker };
  fs.mkdirSync(path.dirname(portFile()), { recursive: true });
  fs.writeFileSync(portFile(), JSON.stringify(ports));
  return ports;
}

/** Parse a simple KEY=VALUE .env file (comments and blank lines ignored). */
function readEnvFile(file: string): Record<string, string> {
  const out: Record<string, string> = {};
  if (!fs.existsSync(file)) return out;
  for (const raw of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    let value = line.slice(eq + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    out[line.slice(0, eq).trim()] = value;
  }
  return out;
}

function repoRoot(): string {
  // dist/backend.js → desktop/ → repo root
  return path.resolve(__dirname, "..", "..");
}

function command(service: ServiceName): { cmd: string; args: string[]; cwd: string } {
  if (app.isPackaged) {
    const dir = path.join(process.resourcesPath, "backend");
    const exe = path.join(dir, process.platform === "win32" ? "alphascope.exe" : "alphascope");
    return { cmd: exe, args: [service], cwd: dir };
  }
  const backend = path.join(repoRoot(), "backend");
  const py =
    process.env.ALPHASCOPE_PYTHON ||
    path.join(backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  return { cmd: py, args: ["-m", "app.cli", service], cwd: backend };
}

export function serviceEnv(ports: Ports): NodeJS.ProcessEnv {
  const userData = app.getPath("userData");
  const dataDir = app.isPackaged ? path.join(userData, "data") : process.env.ALPHASCOPE_DATA_DIR || "";
  // Packaged builds read API keys from <userData>/alphascope.env (dev uses the repo .env).
  const fileEnv = app.isPackaged ? readEnvFile(path.join(userData, "alphascope.env")) : {};
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ...fileEnv,
    ALPHASCOPE_API_PORT: String(ports.api),
    ALPHASCOPE_WORKER_PORT: String(ports.worker),
    ALPHASCOPE_DESKTOP: "1",
    PYTHONUNBUFFERED: "1",
  };
  if (dataDir) env.ALPHASCOPE_DATA_DIR = dataDir;
  if (app.isPackaged) env.ALPHASCOPE_STATIC_DIR = path.join(process.resourcesPath, "web");
  return env;
}

async function waitHealthy(url: string, timeoutMs: number, isAlive: () => boolean): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (!isAlive()) return false;
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(2000) });
      if (r.ok) return true;
    } catch {
      /* not up yet */
    }
    await new Promise((res) => setTimeout(res, 400));
  }
  return false;
}

/** One supervised child process with crash-restart and exponential backoff. */
class Supervised {
  private child: ChildProcess | null = null;
  private stopping = false;
  private backoff = 1000;
  private healthyAt = 0;
  private logStream: fs.WriteStream;

  constructor(
    readonly name: ServiceName,
    private readonly env: NodeJS.ProcessEnv,
    readonly healthUrl: string,
    private readonly onStatus: (name: ServiceName, status: string) => void,
  ) {
    const logDir = path.join(app.getPath("userData"), "logs");
    fs.mkdirSync(logDir, { recursive: true });
    this.logStream = fs.createWriteStream(path.join(logDir, `${name}.log`), { flags: "a" });
  }

  async start(): Promise<boolean> {
    this.stopping = false;
    const { cmd, args, cwd } = command(this.name);
    this.onStatus(this.name, "starting");
    const child = spawn(cmd, args, { cwd, env: this.env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
    this.child = child;
    child.stdout?.pipe(this.logStream, { end: false });
    child.stderr?.pipe(this.logStream, { end: false });
    child.once("error", (err) => this.logStream.write(`[desktop] spawn error: ${err.message}\n`));
    child.once("exit", (code, signal) => {
      this.logStream.write(`[desktop] ${this.name} exited code=${code} signal=${signal}\n`);
      if (this.child === child) this.child = null;
      if (this.stopping) return;
      // A process that stayed healthy for a minute resets the backoff.
      if (this.healthyAt && Date.now() - this.healthyAt > 60_000) this.backoff = 1000;
      const delay = this.backoff;
      this.backoff = Math.min(this.backoff * 2, MAX_BACKOFF_MS);
      this.onStatus(this.name, `restarting in ${Math.round(delay / 1000)}s`);
      setTimeout(() => {
        if (!this.stopping) void this.start();
      }, delay);
    });
    const ok = await waitHealthy(this.healthUrl, HEALTH_TIMEOUT_MS, () => this.child === child);
    if (ok) {
      this.healthyAt = Date.now();
      this.onStatus(this.name, "ready");
    }
    return ok;
  }

  stop(): Promise<void> {
    this.stopping = true;
    const child = this.child;
    if (!child || child.exitCode !== null) return Promise.resolve();
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        child.kill("SIGKILL");
        resolve();
      }, 5000);
      child.once("exit", () => {
        clearTimeout(timer);
        resolve();
      });
      child.kill(process.platform === "win32" ? undefined : "SIGTERM");
    });
  }
}

export class Backend {
  private services: Supervised[] = [];
  readonly status: Record<ServiceName, string> = { api: "stopped", worker: "stopped" };

  constructor(
    readonly ports: Ports,
    private readonly onStatus?: (status: Record<ServiceName, string>) => void,
  ) {}

  get apiOrigin(): string {
    return `http://127.0.0.1:${this.ports.api}`;
  }

  /** Starts both; resolves once the API is healthy (the worker may still be warming up). */
  async start(): Promise<boolean> {
    const env = serviceEnv(this.ports);
    const report = (name: ServiceName, s: string) => {
      this.status[name] = s;
      this.onStatus?.({ ...this.status });
    };
    const worker = new Supervised("worker", env, `http://127.0.0.1:${this.ports.worker}/health`, report);
    const api = new Supervised("api", env, `${this.apiOrigin}/api/health`, report);
    this.services = [api, worker];
    void worker.start();
    return api.start();
  }

  async stop(): Promise<void> {
    await Promise.all(this.services.map((s) => s.stop()));
  }
}
