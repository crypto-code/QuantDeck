import { useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  Clock,
  Cpu,
  Database,
  History,
  Play,
  Server,
  Thermometer,
  Wifi,
  WifiOff,
} from "lucide-react";
import { toast } from "sonner";
import {
  useEnsembles,
  useModelRuns,
  useModelVersions,
  useMonitoring,
  useRollback,
  useStartTraining,
  useTrainingJobs,
  useWorkerHealth,
} from "@/api/queries";
import { SectionHeader } from "@/components/ui/Section";
import { cn } from "@/lib/utils";
import { timeAgo } from "@/lib/format";
import type { EnsembleSummary } from "@/lib/types";

function MonitoringBar() {
  const { data, isError, isLoading } = useMonitoring();

  if (isLoading) return null;

  if (isError || !data?.horizons?.length) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-2.5 text-[10.5px] text-mist-500">
        <span className="h-1.5 w-1.5 rounded-full bg-mist-600" />
        No monitoring data
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-2.5">
      <span className="text-[9.5px] font-semibold uppercase tracking-wider text-mist-500 mr-1">
        Model health
      </span>
      {data.horizons.map((h) => (
        <div
          key={h.horizon}
          className={cn(
            "flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[10.5px]",
            h.degraded
              ? "border-amber-400/30 bg-amber-400/[0.07]"
              : "border-white/[0.07] bg-white/[0.03]",
          )}
        >
          <span
            className={cn(
              "font-mono font-semibold",
              h.degraded ? "text-amber-400" : "text-mist-300",
            )}
          >
            {h.horizon}D
          </span>
          {h.status === "no_model" ? (
            <span className="text-[9.5px] text-mist-500">No model</span>
          ) : h.degraded ? (
            <span
              className="flex items-center gap-1"
              title={`${h.source === "live" ? `Live IC over ${h.n ?? 0} realized forecasts` : "Backtest IC"} ${h.rolling_ic?.toFixed(3) ?? "-"} vs baseline ${h.baseline_ic?.toFixed(3) ?? "-"}${h.ic_lower != null ? ` · 90% lower bound ${h.ic_lower.toFixed(3)}` : ""}${h.psi != null ? ` · drift PSI ${h.psi.toFixed(2)}` : ""}`}
            >
              <AlertTriangle className="h-3 w-3 text-amber-400" />
              <span className="text-amber-400 text-[9.5px]">
                Degraded{h.rolling_ic != null ? ` · IC ${h.rolling_ic.toFixed(3)}` : ""}
              </span>
            </span>
          ) : (
            <>
              <span className="h-1.5 w-1.5 rounded-full bg-mint-400" />
              <span className="num text-[9.5px] text-mint-400">
                IC {h.rolling_ic != null ? h.rolling_ic.toFixed(3) : "-"}
              </span>
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function VersionsSection() {
  const { data, isLoading, isError } = useModelVersions();
  const rollback = useRollback();
  const [confirming, setConfirming] = useState<string | null>(null);

  if (isLoading) return null;
  if (isError || !data) {
    return <div className="panel px-4 py-4 text-xs text-mist-500">Model versions are unavailable.</div>;
  }

  const doRollback = (version: string) => {
    rollback.mutate(version === "legacy" ? "legacy" : version, {
      onSuccess: (r) => toast.success(`Now serving ${r.version}`),
      onError: (e) => toast.error(e instanceof Error ? e.message : "Rollback failed"),
      onSettled: () => setConfirming(null),
    });
  };

  const rows = [...data.items];
  const showLegacy = data.legacy_available && !rows.some((r) => r.version === "legacy");

  return (
    <section>
      <SectionHeader
        title="Model versions"
        subtitle={`Serving ${data.active ?? "-"}${data.promoted_at ? ` · promoted ${timeAgo(data.promoted_at)}` : ""}. Each horizon of a new run goes live only if it matches the live model on test IC and beats both baselines; other horizons keep the previous model.`}
      />
      {data.problems.length > 0 && (
        <div className="mb-2 flex items-start gap-2 rounded-lg border border-amber-400/30 bg-amber-400/[0.07] px-3 py-2 text-[10.5px] text-amber-300">
          <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
          <span>{data.problems.join(" · ")}</span>
        </div>
      )}
      <div className="panel overflow-x-auto">
        <table className="w-full text-[11px]">
          <thead>
            <tr className="border-b border-white/[0.06] text-left text-[9.5px] uppercase tracking-wider text-mist-500">
              <th className="px-3 py-2 font-medium">Version</th>
              <th className="px-3 py-2 font-medium">Created</th>
              <th className="px-3 py-2 font-medium">Horizons</th>
              <th className="px-3 py-2 font-medium">Promotion</th>
              <th className="px-3 py-2 font-medium text-right">Action</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((v) => {
              const reasons = v.promotion?.reasons ?? [];
              return (
                <tr key={v.version} className="border-b border-white/[0.04] last:border-0">
                  <td className="px-3 py-2 font-mono text-mist-200">
                    {v.version}
                    {v.current && <span className="ml-2 rounded bg-mint-400/15 px-1.5 py-0.5 text-[9px] text-mint-400">live</span>}
                    {v.previous && <span className="ml-2 rounded bg-white/[0.06] px-1.5 py-0.5 text-[9px] text-mist-400">previous</span>}
                  </td>
                  <td className="px-3 py-2 text-mist-400">{v.created_at ? timeAgo(v.created_at) : "-"}</td>
                  <td className="px-3 py-2 num text-mist-300">{v.horizons.length ? v.horizons.map((h) => `${h}D`).join(", ") : "-"}</td>
                  <td className="px-3 py-2 text-mist-400" title={reasons.join("\n")}>
                    {v.promotion?.partial
                      ? `Promoted ${(v.promotion.promoted_horizons ?? []).map((h) => `${h}D`).join(", ")} · kept previous ${(v.promotion.carried_forward ?? []).map((h) => `${h}D`).join(", ") || "-"}`
                      : v.promotion?.promoted
                        ? "Passed gate"
                        : reasons.length
                          ? `Held back: ${reasons[0]}`
                          : "-"}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <RollbackButton
                      version={v.version}
                      disabled={v.current || rollback.isPending}
                      confirming={confirming === v.version}
                      onAsk={() => setConfirming(v.version)}
                      onCancel={() => setConfirming(null)}
                      onConfirm={() => doRollback(v.version)}
                    />
                  </td>
                </tr>
              );
            })}
            {showLegacy && (
              <tr>
                <td className="px-3 py-2 font-mono text-mist-200">
                  legacy
                  {data.active === "legacy" && <span className="ml-2 rounded bg-mint-400/15 px-1.5 py-0.5 text-[9px] text-mint-400">live</span>}
                </td>
                <td className="px-3 py-2 text-mist-400" colSpan={3}>Artifacts from before versioning</td>
                <td className="px-3 py-2 text-right">
                  <RollbackButton
                    version="legacy"
                    disabled={data.active === "legacy" || rollback.isPending}
                    confirming={confirming === "legacy"}
                    onAsk={() => setConfirming("legacy")}
                    onCancel={() => setConfirming(null)}
                    onConfirm={() => doRollback("legacy")}
                  />
                </td>
              </tr>
            )}
          </tbody>
        </table>
        {rows.length === 0 && !showLegacy && (
          <div className="px-4 py-6 text-center text-xs text-mist-500">No versions yet. The next training run creates one.</div>
        )}
      </div>
    </section>
  );
}

function RollbackButton(props: {
  version: string;
  disabled: boolean;
  confirming: boolean;
  onAsk: () => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  if (props.disabled && !props.confirming) {
    return <span className="text-[10px] text-mist-600">-</span>;
  }
  if (props.confirming) {
    return (
      <span className="inline-flex items-center gap-1.5">
        <button onClick={props.onConfirm} className="rounded-md bg-amber-400/15 px-2 py-1 text-[10px] text-amber-300 hover:bg-amber-400/25">
          Serve {props.version}
        </button>
        <button onClick={props.onCancel} className="rounded-md px-2 py-1 text-[10px] text-mist-400 hover:text-mist-200">
          Cancel
        </button>
      </span>
    );
  }
  return (
    <button
      onClick={props.onAsk}
      className="inline-flex items-center gap-1 rounded-md border border-white/[0.08] px-2 py-1 text-[10px] text-mist-300 hover:bg-white/[0.05]"
    >
      <History className="h-3 w-3" /> Roll back
    </button>
  );
}

const PRESETS = [
  { key: "fast", label: "Fast", detail: "12 symbols · 2 epochs · quick refresh" },
  { key: "standard", label: "Standard", detail: "Full large-cap universe · deeper fit" },
  { key: "deep", label: "Deep", detail: "Longer windows · more epochs · slower" },
];

function StatusDot({ status }: { status?: string }) {
  const tone =
    status === "completed"
      ? "bg-mint-400"
      : status === "failed"
        ? "bg-rose-400"
        : status === "running"
          ? "bg-amber-400"
          : "bg-mist-500";
  return <span className={cn("h-1.5 w-1.5 rounded-full", tone)} />;
}

function pct(value?: number, digits = 1) {
  return value === undefined ? "-" : `${(value * 100).toFixed(digits)}%`;
}

function EnsembleCard({ ensemble }: { ensemble: EnsembleSummary }) {
  const val = ensemble.ensemble?.val;
  const test = ensemble.ensemble?.test;
  const weights = Object.entries(ensemble.weights ?? {}).sort((a, b) => b[1] - a[1]);
  const candidates = Object.keys(ensemble.candidates ?? {}).length;
  const slices = ensemble.slices ?? [];
  return (
    <div className="panel p-3.5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <span className="grid h-7 w-7 place-items-center rounded-lg border border-sky-400/20 bg-sky-400/10 text-[11px] font-semibold text-sky-300">
              {ensemble.horizon}D
            </span>
            <div>
              <div className="text-[11.5px] font-semibold text-mist-100">
                {ensemble.horizon}-session ensemble
              </div>
              <div className="text-[9px] text-mist-500">
                {ensemble.version} · {ensemble.selection ?? "weighted"}
              </div>
            </div>
          </div>
        </div>
        <span className="chip px-1.5 py-0 text-[8.5px] uppercase">
          {ensemble.preferred_torch ?? "sklearn"}
        </span>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-1.5">
        <MetricPill label="Val IC" value={val?.ic !== undefined ? val.ic.toFixed(4) : "-"} />
        <MetricPill
          label="Holdout IC"
          value={test?.ic !== undefined ? test.ic.toFixed(4) : "-"}
        />
        <MetricPill label="Hit" value={pct(test?.hit ?? val?.hit)} />
      </div>

      <div className="mt-3 space-y-1.5">
        {weights.map(([arch, weight]) => (
          <div key={arch} className="flex items-center gap-2">
            <span className="w-[74px] shrink-0 truncate text-[10px] capitalize text-mist-400">
              {arch}
            </span>
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.05]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-sky-400/60 to-mint-400/80"
                style={{ width: `${Math.min(100, weight * 100)}%` }}
              />
            </div>
            <span className="num w-9 text-right text-[9.5px] text-mist-500">
              {Math.round(weight * 100)}%
            </span>
          </div>
        ))}
        {weights.length === 0 && (
          <p className="text-[10px] text-mist-500">No weights recorded in this artifact.</p>
        )}
      </div>

      {slices.length > 0 && (
        <div className="mt-3 border-t border-white/[0.05] pt-2">
          <div className="mb-1.5 flex items-center justify-between text-[8.5px] uppercase tracking-wider text-mist-500">
            <span>Past holdout slices</span>
            <span>{slices.length} windows</span>
          </div>
          <div className="space-y-1">
            {slices.map((slice) => (
              <div
                key={`${slice.from}-${slice.to}`}
                className="flex items-center justify-between text-[9px] text-mist-500"
              >
                <span className="num">
                  {slice.from} {"->"} {slice.to}
                </span>
                <span
                  className={cn(
                    "num font-semibold",
                    (slice.ic ?? 0) >= 0 ? "text-mint-400/90" : "text-rose-400/90",
                  )}
                >
                  IC {slice.ic !== undefined ? slice.ic.toFixed(3) : "-"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="mt-2.5 flex items-center justify-between border-t border-white/[0.05] pt-2 text-[9px] text-mist-500">
        <span>{candidates ? `${candidates} candidates evaluated` : "legacy artifact"}</span>
        <span>{ensemble.device?.toUpperCase() ?? "-"}</span>
      </div>
    </div>
  );
}

function MetricPill({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-white/[0.05] bg-white/[0.015] px-2 py-1.5">
      <div className="text-[8.5px] uppercase tracking-wider text-mist-500">{label}</div>
      <div className="num text-[11px] font-semibold text-mist-200">{value}</div>
    </div>
  );
}

/** Format seconds as "Xh Ym" or "Ym" or "Xs" */
function fmtDuration(s: number | null | undefined): string {
  if (s == null || s < 0) return "-";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const h = Math.floor(m / 60);
  return h > 0 ? `${h}h ${m % 60}m` : `${m}m`;
}

export function ModelsPage() {
  const { data: workerData } = useWorkerHealth();
  const { data: jobsData } = useTrainingJobs();
  const { data: modelsData } = useModelRuns();
  const { data: ensembleData } = useEnsembles();
  const startTraining = useStartTraining();
  // monitoring is loaded inside <MonitoringBar />
  const [preset, setPreset] = useState("fast");
  const [epochs, setEpochs] = useState(4);
  const [includeChronos, setIncludeChronos] = useState(false);

  // Worker state: state field is "online" | "busy" | "offline" | "training"
  const workerState = workerData?.state ?? (workerData?.online ? "online" : "offline");
  const online = workerData?.online ?? false;
  const isTraining = workerData?.training || workerState === "busy" || workerState === "training";
  const isStale = workerData?.stale;
  const device = workerData?.device?.device || "cpu";
  const deviceLabel = device === "cpu" ? "CPU" : device.toUpperCase();

  const jobs = jobsData?.items ?? [];
  const runs = modelsData?.items ?? [];
  const ensembles = ensembleData?.items ?? [];
  const activeJob = jobs.find((j) => j.status === "running" || j.status === "pending" || j.status === "queued");

  const latestByArch = useMemo(() => {
    const map = new Map<string, (typeof runs)[number]>();
    for (const run of runs) {
      const key = `${run.arch}-${run.horizon}`;
      if (!map.has(key)) map.set(key, run);
    }
    return Array.from(map.values());
  }, [runs]);

  const start = () => {
    startTraining.mutate(
      {
        preset,
        epochs,
        include_chronos: includeChronos,
        horizons: [1, 5, 10],
      },
      {
        onSuccess: (data) => {
          toast.success("Training queued", { description: `Job ${data.job_id ?? "created"}` });
        },
        onError: (error) => toast.error("Could not start training", { description: error.message }),
      },
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <BrainCircuit className="h-3.5 w-3.5" /> Model operations
          </div>
          <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            Models
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            PatchTST, ModernTCN, LightGBM, HistGB, ExtraTrees and Ridge blended by validation IC
          </p>
        </div>
        <div
          className={cn(
            "chip flex items-center gap-1.5",
            workerState === "online" && "border-mint-400/25 bg-mint-400/[0.07] text-mint-300",
            (workerState === "busy" || workerState === "training") && "border-amber-400/25 bg-amber-400/[0.07] text-amber-300",
            workerState === "offline" && "border-rose-400/25 text-rose-400",
          )}
        >
          {workerState === "online" && <Wifi className="h-3 w-3" />}
          {(workerState === "busy" || workerState === "training") && <Activity className="h-3 w-3 animate-pulse" />}
          {workerState === "offline" && <WifiOff className="h-3 w-3" />}
          <span>
            Worker{" "}
            {workerState === "online" ? "online" : workerState === "offline" ? "offline" : "busy - training"}
            {" · "}{deviceLabel}
            {isStale && <span className="ml-1 opacity-60">(last known)</span>}
          </span>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {/* Worker health card */}
        <div className="panel p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">ML worker</span>
            <Server className="h-3.5 w-3.5 text-mist-500" />
          </div>
          <div className={cn("num mt-1.5 text-lg font-semibold",
            workerState === "online" ? "text-mint-400" :
            (workerState === "busy" || workerState === "training") ? "text-amber-400" :
            "text-rose-400"
          )}>
            {workerState === "online" ? "Healthy" : workerState === "offline" ? "Offline" : "Busy"}
          </div>
          <div className="truncate text-[9.5px] text-mist-500">
            {isTraining ? "Training in progress" : workerData?.device?.torch ? `torch ${workerData.device.torch}` : "torch -"}
          </div>
        </div>

        {/* Device card */}
        <div className="panel p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">Device</span>
            <Cpu className="h-3.5 w-3.5 text-mist-500" />
          </div>
          <div className="num mt-1.5 text-lg font-semibold text-mist-100">{deviceLabel}</div>
          <div className="truncate text-[9.5px] text-mist-500">
            {workerData?.device?.mps ? "Metal acceleration" : workerData?.device?.cuda ? "CUDA GPU" : "CPU inference"}
          </div>
        </div>

        {/* Training / ETA card */}
        <div className="panel p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">Training</span>
            {activeJob ? <Activity className="h-3.5 w-3.5 animate-pulse text-amber-400" /> : <Thermometer className="h-3.5 w-3.5 text-mist-500" />}
          </div>
          {activeJob ? (
            <>
              <div className="num mt-1.5 text-lg font-semibold text-mist-100">
                {Math.round(activeJob.progress)}%
              </div>
              {/* Progress bar */}
              <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-white/[0.06]">
                <div
                  className="h-full rounded-full bg-mint-400/70 transition-all duration-700"
                  style={{ width: `${Math.max(2, activeJob.progress)}%` }}
                />
              </div>
              <div className="mt-1 flex items-center gap-1 text-[9.5px] text-mist-500">
                {activeJob.eta_seconds != null && (
                  <>
                    <Clock className="h-2.5 w-2.5 shrink-0" />
                    <span title={activeJob.eta_basis ? `ETA basis: ${activeJob.eta_basis}` : undefined}>
                      ~{fmtDuration(activeJob.eta_seconds)} left
                      {activeJob.elapsed_seconds != null && ` · ${fmtDuration(activeJob.elapsed_seconds)} elapsed`}
                    </span>
                  </>
                )}
                {activeJob.eta_seconds == null && activeJob.elapsed_seconds != null && (
                  <span>{fmtDuration(activeJob.elapsed_seconds)} elapsed</span>
                )}
                {activeJob.eta_seconds == null && activeJob.elapsed_seconds == null && (
                  <span>{activeJob.message?.slice(0, 48) || activeJob.preset}</span>
                )}
              </div>
            </>
          ) : (
            <>
              <div className="num mt-1.5 text-lg font-semibold text-mist-100">Idle</div>
              <div className="truncate text-[9.5px] text-mist-500">No active job</div>
            </>
          )}
        </div>

        {/* Artifacts card */}
        <div className="panel p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">Artifacts</span>
            <Database className="h-3.5 w-3.5 text-mist-500" />
          </div>
          <div className="num mt-1.5 text-lg font-semibold text-mist-100">{runs.length}</div>
          <div className="truncate text-[9.5px] text-mist-500">
            {workerData?.model_dir ? workerData.model_dir.split("/").slice(-2).join("/") : "model registry"}
          </div>
        </div>
      </div>

      <MonitoringBar />

      <VersionsSection />

      <section>
        <SectionHeader
          title="Selected ensembles"
          subtitle="Chosen on validation IC, then scored on the chronological holdout slice"
        />
        {ensembles.length > 0 ? (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {ensembles.map((ensemble) => (
              <EnsembleCard key={ensemble.file ?? ensemble.horizon} ensemble={ensemble} />
            ))}
          </div>
        ) : (
          <div className="panel px-4 py-8 text-center text-xs text-mist-500">
            No ensemble artifacts yet. Run a training job to create them.
          </div>
        )}
      </section>

      <div className="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)]">
        <section className="panel p-4">
          <div className="flex items-center gap-2">
            <Play className="h-4 w-4 text-mint-400" />
            <h3 className="font-display text-[13px] font-semibold text-mist-100">Train ensemble</h3>
          </div>
          <div className="mt-3 space-y-2">
            {PRESETS.map((option) => (
              <button
                key={option.key}
                onClick={() => setPreset(option.key)}
                className={cn(
                  "w-full rounded-xl border px-3 py-2.5 text-left transition",
                  preset === option.key
                    ? "border-mint-400/30 bg-mint-400/[0.06]"
                    : "border-white/[0.06] bg-white/[0.015] hover:border-white/[0.12]",
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-mist-200">{option.label}</span>
                  {preset === option.key && (
                    <span className="h-1.5 w-1.5 rounded-full bg-mint-400" />
                  )}
                </div>
                <p className="mt-0.5 text-[10px] text-mist-500">{option.detail}</p>
              </button>
            ))}
          </div>

          <div className="mt-4">
            <div className="flex items-center justify-between">
              <label className="text-[10px] font-semibold uppercase tracking-wider text-mist-500">
                Epochs
              </label>
              <span className="num text-[11px] text-mist-200">{epochs}</span>
            </div>
            <input
              type="range"
              min={1}
              max={12}
              value={epochs}
              onChange={(event) => setEpochs(Number(event.target.value))}
              className="mt-1.5 w-full accent-mint-400"
            />
          </div>

          <button
            onClick={() => setIncludeChronos((value) => !value)}
            className="mt-2 flex w-full items-center justify-between rounded-lg border border-white/[0.06] px-2.5 py-2 text-[10.5px] text-mist-300"
          >
            Include Chronos-2 evaluation
            <span
              className={cn(
                "relative h-4 w-7 rounded-full transition",
                includeChronos ? "bg-mint-400/70" : "bg-white/10",
              )}
            >
              <span
                className={cn(
                  "absolute top-0.5 h-3 w-3 rounded-full bg-ink-950 transition",
                  includeChronos ? "left-3.5" : "left-0.5",
                )}
              />
            </span>
          </button>

          <button
            onClick={start}
            disabled={startTraining.isPending || Boolean(activeJob)}
            className="btn-primary mt-3 w-full py-2.5 text-xs"
          >
            <Play className="h-3.5 w-3.5" />
            {activeJob ? "Training in progress..." : startTraining.isPending ? "Queueing..." : "Start training"}
          </button>
          <p className="mt-2 text-center text-[9px] text-mist-500">
            Runs on the local worker. Dashboards stay responsive while it fits.
          </p>
        </section>

        <section>
          <SectionHeader
            title="Training jobs"
            subtitle="Live progress from the scheduler and manual runs"
            action={
              activeJob ? (
                <span className="chip border-amber-400/25 text-amber-400">
                  <Activity className="h-3 w-3 animate-pulse" /> active
                </span>
              ) : undefined
            }
          />
          <div className="panel divide-y divide-white/[0.04]">
            {jobs.length === 0 && (
              <p className="px-4 py-10 text-center text-xs text-mist-500">
                No training jobs yet. Start a fast run to populate the registry.
              </p>
            )}
            {jobs.slice(0, 8).map((job) => {
              const isActive = job.status === "running" || job.status === "pending" || job.status === "queued";
              return (
                <div key={job.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusDot status={job.status} />
                    <span className="font-mono text-[11px] font-semibold text-mist-200">{job.id.slice(0, 8)}</span>
                    <span className="chip px-1.5 py-0 text-[9px] uppercase">{job.preset}</span>
                    {job.device && <span className="text-[9.5px] text-mist-500">{job.device}</span>}
                    {job.horizons?.length ? (
                      <span className="text-[9.5px] text-mist-500">
                        {job.horizons.map((h) => `${h}D`).join(" · ")}
                      </span>
                    ) : null}
                    <span className="ml-auto text-[9.5px] text-mist-500">
                      {job.finished_at
                        ? timeAgo(job.finished_at)
                        : isActive && job.elapsed_seconds != null
                          ? `${fmtDuration(job.elapsed_seconds)} elapsed`
                          : job.started_at
                            ? timeAgo(job.started_at)
                            : timeAgo(job.created_at)}
                    </span>
                  </div>
                  <div className="mt-2 flex items-center gap-3">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.05]">
                      <motion.div
                        className={cn(
                          "h-full rounded-full",
                          job.status === "failed" ? "bg-rose-400" : "bg-gradient-to-r from-sky-400/70 to-mint-400",
                        )}
                        animate={{ width: `${Math.max(2, job.progress)}%` }}
                        transition={{ duration: 0.5 }}
                      />
                    </div>
                    <span className="num w-9 text-right text-[10px] text-mist-400">
                      {Math.round(job.progress)}%
                    </span>
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <p className="min-w-0 flex-1 truncate text-[10px] text-mist-500">{job.message}</p>
                    {isActive && job.eta_seconds != null && (
                      <span
                        className="flex shrink-0 items-center gap-1 text-[9.5px] text-amber-400"
                        title={job.eta_basis ? `ETA basis: ${job.eta_basis}` : undefined}
                      >
                        <Clock className="h-2.5 w-2.5" />
                        ~{fmtDuration(job.eta_seconds)} left
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          <SectionHeader
            title="Registry"
            subtitle="Most recent artifact per model and horizon"
            className="mt-6"
          />
          <div className="panel overflow-x-auto">
            <table className="w-full min-w-[640px] text-left">
              <thead>
                <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                  <th className="px-4 py-2 font-medium">Model</th>
                  <th className="px-2 py-2 font-medium">H</th>
                  <th className="px-2 py-2 font-medium">Val IC</th>
                  <th className="px-2 py-2 font-medium">Val hit</th>
                  <th className="px-2 py-2 font-medium">Val MAE</th>
                  <th className="px-2 py-2 font-medium">Test IC</th>
                  <th className="px-2 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Trained</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.04]">
                {latestByArch.map((run) => {
                  const val = run.metrics?.val ?? {};
                  const test = run.metrics?.test ?? {};
                  return (
                    <tr key={run.id} className="text-[11px] transition hover:bg-white/[0.02]">
                      <td className="px-4 py-2.5">
                        <span className="font-semibold capitalize text-mist-200">{run.arch}</span>
                        <span className="ml-2 text-[9px] text-mist-500">{run.version}</span>
                      </td>
                      <td className="num px-2 py-2.5 text-mist-400">{run.horizon}d</td>
                      <td
                        className={cn(
                          "num px-2 py-2.5",
                          (val.ic ?? 0) >= 0 ? "text-mint-400" : "text-rose-400",
                        )}
                      >
                        {val.ic !== undefined ? val.ic.toFixed(4) : "-"}
                      </td>
                      <td className="num px-2 py-2.5 text-mist-300">
                        {val.hit !== undefined ? `${(val.hit * 100).toFixed(1)}%` : "-"}
                      </td>
                      <td className="num px-2 py-2.5 text-mist-400">
                        {val.mae !== undefined ? val.mae.toFixed(4) : "-"}
                      </td>
                      <td
                        className={cn(
                          "num px-2 py-2.5",
                          (test.ic ?? 0) >= 0 ? "text-mint-400" : "text-rose-400",
                        )}
                      >
                        {test.ic !== undefined ? test.ic.toFixed(4) : "-"}
                      </td>
                      <td className="px-2 py-2.5">
                        <span className="flex items-center gap-1.5 text-[9.5px] text-mist-400">
                          <StatusDot status={run.status} /> {run.status}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-[9.5px] text-mist-500">
                        {timeAgo(run.started_at)}
                      </td>
                    </tr>
                  );
                })}
                {latestByArch.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-10 text-center text-xs text-mist-500">
                      No artifacts registered yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="mt-4 grid gap-2 sm:grid-cols-3">
            {latestByArch.slice(0, 3).map((run) => (
              <div key={`tile-${run.id}`} className="panel p-3">
                <div className="flex items-center justify-between text-[10px] text-mist-500">
                  <span className="capitalize">{run.arch}</span>
                  <span>{run.horizon}d</span>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-1.5">
                  <MetricPill label="IC" value={(run.metrics?.val?.ic ?? 0).toFixed(4)} />
                  <MetricPill
                    label="Hit"
                    value={`${((run.metrics?.val?.hit ?? 0) * 100).toFixed(0)}%`}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
