import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import { BellRing, CheckCheck, ExternalLink, Plus, Trash2, Zap } from "lucide-react";
import { toast } from "sonner";
import {
  useAlertRules,
  useAlerts,
  useCreateAlertRule,
  useDeleteAlertRule,
  useMarkAlertRead,
  useMarkAllAlertsRead,
  useUpdateAlertRule,
  useWatchlist,
} from "@/api/queries";
import { SentimentChip } from "@/components/SentimentChip";
import { EmptyState } from "@/components/ui/Section";
import { timeAgo, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";

const SEVERITY_STYLES: Record<string, string> = {
  high: "border-rose-400/30 bg-rose-400/10 text-rose-400",
  medium: "border-amber-400/30 bg-amber-400/10 text-amber-400",
  low: "border-sky-400/30 bg-sky-400/10 text-sky-400",
};

export function AlertsPage() {
  const [filter, setFilter] = useState<"all" | "unread">("all");
  const { data, isLoading } = useAlerts(80);
  const { data: watchlist } = useWatchlist();
  const { data: rules } = useAlertRules();
  const markRead = useMarkAlertRead();
  const markAll = useMarkAllAlertsRead();
  const createRule = useCreateAlertRule();
  const updateRule = useUpdateAlertRule();
  const deleteRule = useDeleteAlertRule();

  const [newSymbol, setNewSymbol] = useState("");
  const [keywords, setKeywords] = useState("");
  const [severity, setSeverity] = useState("medium");

  const alerts = useMemo(() => {
    const items = data?.items ?? [];
    return filter === "unread" ? items.filter((alert) => !alert.read) : items;
  }, [data, filter]);

  const unread = data?.unread ?? 0;

  const submitRule = (event: React.FormEvent) => {
    event.preventDefault();
    if (!newSymbol && !keywords.trim()) {
      toast.error("Add a symbol or keywords for the rule");
      return;
    }
    createRule.mutate(
      {
        symbol: newSymbol,
        keywords: keywords.trim(),
        min_severity: severity,
        enabled: true,
      },
      {
        onSuccess: () => {
          toast.success("Alert rule created");
          setKeywords("");
          setNewSymbol("");
        },
        onError: (error) => toast.error(error.message),
      },
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <BellRing className="h-3.5 w-3.5" /> News triggers
          </div>
          <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            Alerts
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            {unread} unread · rules evaluate every incoming scored headline
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
            {(["all", "unread"] as const).map((option) => (
              <button
                key={option}
                onClick={() => setFilter(option)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-[10px] font-semibold capitalize transition",
                  filter === option ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
                )}
              >
                {option}
              </button>
            ))}
          </div>
          <button
            onClick={() => markAll.mutate()}
            disabled={markAll.isPending || unread === 0}
            className="btn-ghost h-9 px-3 py-0 text-xs"
          >
            <CheckCheck className="h-3.5 w-3.5" /> Mark all read
          </button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-2.5">
          {isLoading &&
            Array.from({ length: 5 }).map((_, index) => (
              <div key={index} className="panel h-20 animate-pulse" />
            ))}
          {!isLoading && alerts.length === 0 && (
            <EmptyState
              icon={<BellRing className="h-4 w-4" />}
              title={filter === "unread" ? "No unread alerts" : "No alerts yet"}
              description="Run a news scan or wait for the scheduler — triggered headlines appear here with severity and symbol context."
            />
          )}
          {alerts.map((alert, index) => (
            <motion.div
              key={alert.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: Math.min(index * 0.03, 0.3) }}
              className={cn(
                "panel group flex items-start gap-3 p-3.5 transition",
                !alert.read && "border-white/[0.09] bg-white/[0.025]",
              )}
            >
              <span
                className={cn(
                  "mt-1.5 h-2 w-2 shrink-0 rounded-full",
                  alert.severity === "high"
                    ? "bg-rose-400"
                    : alert.severity === "medium"
                      ? "bg-amber-400"
                      : "bg-sky-400",
                )}
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Link
                    to={`/ticker/${alert.symbol}`}
                    className="font-mono text-[11px] font-semibold text-mint-300 hover:text-mint-400"
                  >
                    {alert.symbol || "GLOBAL"}
                  </Link>
                  <span
                    className={cn(
                      "rounded-full border px-1.5 py-0 text-[9px] font-semibold uppercase",
                      SEVERITY_STYLES[alert.severity] ?? SEVERITY_STYLES.low,
                    )}
                  >
                    {alert.severity}
                  </span>
                  <span className="text-[9.5px] text-mist-500">{titleCase(alert.kind)}</span>
                  {alert.sentiment !== null && <SentimentChip label={alert.sentiment > 0 ? "positive" : alert.sentiment < 0 ? "negative" : "neutral"} score={alert.sentiment} />}
                  <span className="ml-auto text-[9.5px] text-mist-500">{timeAgo(alert.created_at)}</span>
                </div>
                <p className="mt-1.5 text-[12.5px] leading-snug text-mist-200">{alert.message}</p>
                <div className="mt-1.5 flex items-center gap-3">
                  {alert.url && (
                    <a
                      href={alert.url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 text-[10px] text-mist-500 hover:text-mint-300"
                    >
                      <ExternalLink className="h-3 w-3" /> Source
                    </a>
                  )}
                  {!alert.read && (
                    <button
                      onClick={() => markRead.mutate(alert.id)}
                      className="text-[10px] font-medium text-mist-500 opacity-0 transition hover:text-mint-300 group-hover:opacity-100"
                    >
                      Mark read
                    </button>
                  )}
                </div>
              </div>
            </motion.div>
          ))}
        </div>

        <aside className="space-y-4">
          <div className="panel p-4">
            <div className="flex items-center gap-2">
              <Zap className="h-4 w-4 text-mint-400" />
              <h3 className="font-display text-[13px] font-semibold text-mist-100">Alert rules</h3>
            </div>
            <form onSubmit={submitRule} className="mt-3 space-y-2.5">
              <div>
                <label className="label mb-1 text-[9.5px]">Symbol (optional)</label>
                <select
                  value={newSymbol}
                  onChange={(event) => setNewSymbol(event.target.value)}
                  className="input h-8 py-0 text-xs"
                >
                  <option value="">All tracked symbols</option>
                  {(watchlist?.items ?? []).map((item) => (
                    <option key={item.symbol} value={item.symbol}>
                      {item.symbol} — {item.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label mb-1 text-[9.5px]">Keywords (comma separated)</label>
                <input
                  value={keywords}
                  onChange={(event) => setKeywords(event.target.value)}
                  placeholder="earnings, guidance, FDA"
                  className="input h-8 text-xs"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label mb-1 text-[9.5px]">Min severity</label>
                  <select
                    value={severity}
                    onChange={(event) => setSeverity(event.target.value)}
                    className="input h-8 py-0 text-xs"
                  >
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                  </select>
                </div>
                <div className="flex items-end">
                  <button
                    type="submit"
                    disabled={createRule.isPending}
                    className="btn-primary h-8 w-full py-0 text-[11px]"
                  >
                    <Plus className="h-3 w-3" /> Add rule
                  </button>
                </div>
              </div>
            </form>

            <div className="mt-4 space-y-1.5 border-t border-white/[0.05] pt-3">
              {(rules?.items ?? []).length === 0 && (
                <p className="py-2 text-center text-[10.5px] text-mist-500">
                  No custom rules. Default severity rules still apply.
                </p>
              )}
              {(rules?.items ?? []).map((rule) => (
                <div
                  key={rule.id}
                  className="flex items-center gap-2 rounded-lg border border-white/[0.05] bg-white/[0.015] px-2.5 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[10px] font-semibold text-mist-200">
                        {rule.symbol || "ALL"}
                      </span>
                      <span
                        className={cn(
                          "rounded-full border px-1.5 py-0 text-[8.5px] font-semibold uppercase",
                          SEVERITY_STYLES[rule.min_severity],
                        )}
                      >
                        {rule.min_severity}
                      </span>
                    </div>
                    {rule.keywords && (
                      <p className="truncate text-[9.5px] text-mist-500">{rule.keywords}</p>
                    )}
                  </div>
                  <button
                    onClick={() => updateRule.mutate({ id: rule.id, body: { enabled: !rule.enabled } })}
                    className={cn(
                      "relative h-4 w-7 rounded-full transition",
                      rule.enabled ? "bg-mint-400/70" : "bg-white/10",
                    )}
                    title={rule.enabled ? "Disable" : "Enable"}
                  >
                    <span
                      className={cn(
                        "absolute top-0.5 h-3 w-3 rounded-full bg-ink-950 transition",
                        rule.enabled ? "left-3.5" : "left-0.5",
                      )}
                    />
                  </button>
                  <button
                    onClick={() =>
                      deleteRule.mutate(rule.id, { onSuccess: () => toast.message("Rule deleted") })
                    }
                    className="text-mist-500 transition hover:text-rose-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="panel p-4">
            <h3 className="font-display text-[12px] font-semibold text-mist-100">Trigger logic</h3>
            <ul className="mt-2 space-y-1.5 text-[10.5px] text-mist-500">
              <li>· Severity derives from sentiment magnitude, novelty and event type.</li>
              <li>· High severity requires strong sentiment or a material event.</li>
              <li>· Rules filter by symbol, keyword and minimum severity.</li>
              <li>· Duplicate headlines are suppressed per symbol and day.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
}
