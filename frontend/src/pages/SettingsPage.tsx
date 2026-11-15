import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, Database, LogOut, MonitorCog, ShieldCheck, UserRound } from "lucide-react";
import { toast } from "sonner";
import {
  useSystemHealth,
  useUpdateUserSettings,
  useUserSettings,
} from "@/api/queries";
import { api } from "@/api/client";
import { SectionHeader } from "@/components/ui/Section";
import { useAuth } from "@/store/auth";
import { cn } from "@/lib/utils";

const HORIZONS = [1, 5, 10, 20];

export function SettingsPage() {
  const user = useAuth((s) => s.user);
  const clear = useAuth((s) => s.clear);
  const navigate = useNavigate();
  const { data: settings } = useUserSettings();
  const update = useUpdateUserSettings();
  const { data: health } = useSystemHealth();
  const [horizon, setHorizon] = useState(5);
  const [alertRealtime, setAlertRealtime] = useState(true);

  useEffect(() => {
    if (settings?.default_horizon) setHorizon(settings.default_horizon);
    if (settings?.alert_prefs && typeof settings.alert_prefs.realtime === "boolean") {
      setAlertRealtime(settings.alert_prefs.realtime);
    }
  }, [settings]);

  const save = (patch: { default_horizon?: number; alert_prefs?: Record<string, unknown> }) => {
    update.mutate(patch, {
      onSuccess: () => toast.success("Preferences saved"),
      onError: (error) => toast.error(error.message),
    });
  };

  const sources = (health?.data_sources ?? {}) as Record<string, unknown>;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
          <MonitorCog className="h-3.5 w-3.5" /> Workspace
        </div>
        <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
          Settings
        </h1>
        <p className="mt-0.5 text-xs text-mist-500">Local account, model defaults and data connections</p>
      </div>

      <section className="panel p-4">
        <SectionHeader title="Account" subtitle="Stored locally in SQLite" className="mb-3" />
        <div className="flex items-center gap-3">
          <div className="grid h-11 w-11 place-items-center rounded-xl bg-gradient-to-br from-mint-400/25 to-sky-400/20 text-sm font-semibold text-mint-300">
            {(user?.display_name || user?.email || "A").slice(0, 1).toUpperCase()}
          </div>
          <div className="flex-1">
            <div className="text-sm font-semibold text-mist-100">{user?.display_name || "Analyst"}</div>
            <div className="text-[11px] text-mist-500">{user?.email}</div>
          </div>
          <button
            onClick={async () => {
              await api.post("/api/auth/logout").catch(() => {});
              clear();
              navigate("/login");
            }}
            className="btn-ghost h-9 px-3 py-0 text-xs"
          >
            <LogOut className="h-3.5 w-3.5" /> Sign out
          </button>
        </div>
        <div className="mt-3 grid gap-2 border-t border-white/[0.05] pt-3 sm:grid-cols-2">
          <div className="flex items-center gap-2 text-[10.5px] text-mist-500">
            <ShieldCheck className="h-3.5 w-3.5 text-mint-400" />
            Argon2 password hashing · JWT sessions
          </div>
          <div className="flex items-center gap-2 text-[10.5px] text-mist-500">
            <UserRound className="h-3.5 w-3.5 text-sky-400" />
            Single-tenant local workspace
          </div>
        </div>
      </section>

      <section className="panel p-4">
        <SectionHeader title="Research defaults" subtitle="Applied to new ticker views" className="mb-3" />
        <div className="flex flex-wrap gap-2">
          {HORIZONS.map((option) => (
            <button
              key={option}
              onClick={() => {
                setHorizon(option);
                save({ default_horizon: option });
              }}
              className={cn(
                "rounded-xl border px-3.5 py-2 text-xs font-semibold transition",
                horizon === option
                  ? "border-mint-400/35 bg-mint-400/10 text-mint-300"
                  : "border-white/[0.08] text-mist-400 hover:border-white/20",
              )}
            >
              {option} sessions
            </button>
          ))}
        </div>

        <div className="mt-4 flex items-center justify-between rounded-xl border border-white/[0.06] px-3 py-2.5">
          <div className="flex items-center gap-2.5">
            <Bell className="h-4 w-4 text-amber-400" />
            <div>
              <div className="text-[11.5px] font-medium text-mist-200">Realtime alert toasts</div>
              <div className="text-[10px] text-mist-500">Push triggered alerts over the websocket</div>
            </div>
          </div>
          <button
            onClick={() => {
              const next = !alertRealtime;
              setAlertRealtime(next);
              save({ alert_prefs: { realtime: next } });
            }}
            className={cn(
              "relative h-5 w-9 rounded-full transition",
              alertRealtime ? "bg-mint-400/70" : "bg-white/10",
            )}
          >
            <span
              className={cn(
                "absolute top-0.5 h-4 w-4 rounded-full bg-ink-950 transition",
                alertRealtime ? "left-4.5" : "left-0.5",
              )}
              style={{ left: alertRealtime ? 18 : 2 }}
            />
          </button>
        </div>
      </section>

      <section className="panel p-4">
        <SectionHeader title="Data connections" subtitle="Configured via the local .env" className="mb-3" />
        <div className="grid gap-2 sm:grid-cols-2">
          {[
            { key: "alpaca", label: "Alpaca", detail: `Feed: ${String(sources.feed ?? "iex")}` },
            { key: "finnhub", label: "Finnhub", detail: "Quotes + company news" },
            { key: "yfinance", label: "Yahoo Finance", detail: "History, fundamentals, earnings" },
            { key: "ml_worker", label: "ML worker", detail: String(health?.ml_worker && (health.ml_worker as { status?: string }).status) },
          ].map((source) => {
            const enabled =
              source.key === "ml_worker"
                ? (health?.ml_worker as { status?: string })?.status === "ok"
                : Boolean(sources[source.key]);
            return (
              <div
                key={source.key}
                className="flex items-center justify-between rounded-xl border border-white/[0.06] bg-white/[0.015] px-3 py-2.5"
              >
                <div className="flex items-center gap-2">
                  <Database className="h-3.5 w-3.5 text-mist-500" />
                  <div>
                    <div className="text-[11px] font-medium text-mist-200">{source.label}</div>
                    <div className="text-[9.5px] text-mist-500">{source.detail}</div>
                  </div>
                </div>
                <span
                  className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    enabled ? "bg-mint-400 shadow-[0_0_8px_#5EF2C0]" : "bg-rose-400",
                  )}
                />
              </div>
            );
          })}
        </div>
        <p className="mt-3 text-[9.5px] text-mist-500">
          API keys never leave this machine. Change them in the project .env and restart the API.
        </p>
      </section>
    </div>
  );
}
