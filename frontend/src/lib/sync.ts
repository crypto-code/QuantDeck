export interface StageInfo {
  key: string;
  label: string;
  progress: number;
  detail: string;
}

export const SYNC_STAGES: StageInfo[] = [
  { key: "profile", label: "Company profile", progress: 6, detail: "Identity, sector and listing metadata" },
  { key: "daily_bars", label: "Price history", progress: 22, detail: "20 years of daily candles" },
  { key: "intraday", label: "Intraday sync", progress: 30, detail: "Last 30 days of 5-minute bars" },
  { key: "news", label: "News scan", progress: 52, detail: "Headlines from the past 30 days" },
  { key: "sentiment", label: "Sentiment engine", progress: 70, detail: "FinBERT scoring and signal rollup" },
  { key: "insights", label: "Signal synthesis", progress: 84, detail: "Technicals, thesis and risk factors" },
  { key: "prediction", label: "Forecast models", progress: 96, detail: "PatchTST + ModernTCN ensemble" },
];

export function stageIndex(stage?: string, progress = 0): number {
  const direct = SYNC_STAGES.findIndex((item) => item.key === stage);
  if (direct >= 0) return direct;
  if (progress >= 100) return SYNC_STAGES.length;
  const byProgress = SYNC_STAGES.findIndex((item) => item.progress > progress);
  return byProgress === -1 ? SYNC_STAGES.length : byProgress;
}

export function stageLabel(stage?: string): string {
  if (!stage) return "Queued";
  if (stage === "ready") return "Ready";
  if (stage === "failed") return "Failed";
  return SYNC_STAGES.find((item) => item.key === stage)?.label ?? stage.replace(/_/g, " ");
}
