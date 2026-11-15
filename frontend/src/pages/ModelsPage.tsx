import { useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Activity,
  BrainCircuit,
  Cpu,
  Database,
  Play,
  Server,
  Thermometer,
} from "lucide-react";
import { toast } from "sonner";
import {
  useEnsembles,
  useModelRuns,
  useStartTraining,
  useSystemHealth,
  useTrainingJobs,
} from "@/api/queries";
import { SectionHeader } from "@/components/ui/Section";
import { cn } from "@/lib/utils";
import { timeAgo } from "@/lib/format";
import type { EnsembleSummary } from "@/lib/types";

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
  return value === undefined ? "—" : `${(value * 100).toFixed(digits)}%`;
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
        <MetricPill label="Val IC" value={val?.ic !== undefined ? val.ic.toFixed(4) : "—"} />
        <MetricPill
          label="Holdout IC"
          value={test?.ic !== undefined ? test.ic.toFixed(4) : "—"}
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
                  {slice.from} → {slice.to}
                </span>
                <span
                  className={cn(
                    "num font-semibold",
                    (slice.ic ?? 0) >= 0 ? "text-mint-400/90" : "text-rose-400/90",
                  )}
                >
                  IC {slice.ic !== undefined ? slice.ic.toFixed(3) : "—"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="mt-2.5 flex items-center justify-between border-t border-white/[0.05] pt-2 text-[9px] text-mist-500">
        <span>{candidates ? `${candidates} candidates evaluated` : "legacy artifact"}</span>
        <span>{ensemble.device?.toUpperCase() ?? "—"}</span>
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

export function ModelsPage() {
  const { data: health } = useSystemHealth();
  const { data: jobsData } = useTrainingJobs();
  const { data: modelsData } = useModelRuns();
  const { data: ensembleData } = useEnsembles();
  const startTraining = useStartTraining();
  const [preset, setPreset] = useState("fast");
  const [epochs, setEpochs] = useState(4);
  const [includeChronos, setIncludeChronos] = useState(false);

  const worker = health?.ml_worker as
    | { status?: string; device?: { device?: string; mps?: boolean; torch?: string }; training?: boolean; model_dir?: string }
    | undefined;
  const online = worker?.status === "ok" || Boolean(worker?.device);
  const device = worker?.device?.device || (health?.device as string) || "cpu";
  const jobs = jobsData?.items ?? [];
  const runs = modelsData?.items ?? [];
  const ensembles = ensembleData?.items ?? [];
  const activeJob = jobs.find((job) => job.status === "running" || job.status === "pending");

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
            "chip",
            online ? "border-mint-400/25 bg-mint-400/[0.07] text-mint-300" : "border-rose-400/25 text-rose-400",
          )}
        >
          <span className={cn("h-1.5 w-1.5 rounded-full", online ? "bg-mint-400" : "bg-rose-400")} />
          Worker {online ? "online" : "offline"} · {device.toUpperCase()}
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { icon: Server, label: "ML worker", value: online ? "Healthy" : "Offline", sub: worker?.device?.torch || "torch —" },
          {
            icon: Cpu,
            label: "Device",
            value: device.toUpperCase(),
            sub: worker?.device?.mps ? "Metal acceleration" : "CPU inference",
          },
          {
            icon: Thermometer,
            label: "Training",
            value: activeJob ? `${Math.round(activeJob.progress)}%` : "Idle",
            sub: activeJob ? activeJob.preset : "No active job",
          },
          {
            icon: Database,
            label: "Artifacts",
            value: `${runs.length}`,
            sub: worker?.model_dir ? worker.model_dir.split("/").slice(-2).join("/") : "model registry",
          },
        ].map((card) => (
          <div key={card.label} className="panel p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{card.label}</span>
              <card.icon className="h-3.5 w-3.5 text-mist-500" />
            </div>
            <div className="num mt-1.5 text-lg font-semibold text-mist-100">{card.value}</div>
            <div className="truncate text-[9.5px] text-mist-500">{card.sub}</div>
          </div>
        ))}
      </div>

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
            {activeJob ? "Training in progress…" : startTraining.isPending ? "Queueing…" : "Start training"}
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
            {jobs.slice(0, 8).map((job) => (
              <div key={job.id} className="px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusDot status={job.status} />
                  <span className="font-mono text-[11px] font-semibold text-mist-200">{job.id}</span>
                  <span className="chip px-1.5 py-0 text-[9px] uppercase">{job.preset}</span>
                  <span className="text-[9.5px] text-mist-500">{job.device}</span>
                  <span className="ml-auto text-[9.5px] text-mist-500">
                    {job.finished_at ? timeAgo(job.finished_at) : job.started_at ? "running" : timeAgo(job.created_at)}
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
                <p className="mt-1 truncate text-[10px] text-mist-500">{job.message}</p>
              </div>
            ))}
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
                        {val.ic !== undefined ? val.ic.toFixed(4) : "—"}
                      </td>
                      <td className="num px-2 py-2.5 text-mist-300">
                        {val.hit !== undefined ? `${(val.hit * 100).toFixed(1)}%` : "—"}
                      </td>
                      <td className="num px-2 py-2.5 text-mist-400">
                        {val.mae !== undefined ? val.mae.toFixed(4) : "—"}
                      </td>
                      <td
                        className={cn(
                          "num px-2 py-2.5",
                          (test.ic ?? 0) >= 0 ? "text-mint-400" : "text-rose-400",
                        )}
                      >
                        {test.ic !== undefined ? test.ic.toFixed(4) : "—"}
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
