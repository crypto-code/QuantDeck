import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, qs } from "@/api/client";
import type {
  AlertItem,
  AlertRule,
  AuthResponse,
  Bar,
  Insight,
  MacroItem,
  MarketOverview,
  MarketState,
  EnsembleSummary,
  Fundamentals,
  ModelRun,
  Movers,
  NewsItem,
  NewsPage,
  Prediction,
  SearchResult,
  SignalDay,
  SyncStatus,
  SystemHealth,
  TickerSummary,
  TrainingJob,
  UniverseItem,
  WatchlistItem,
  WorkerHealth,
} from "@/lib/types";

export const keys = {
  watchlist: ["watchlist"] as const,
  overview: ["market", "overview"] as const,
  macro: ["market", "macro"] as const,
  marketStatus: ["market", "status"] as const,
  movers: (symbols: string) => ["market", "movers", symbols] as const,
  search: (q: string) => ["search", q] as const,
  universe: (q: string) => ["market", "universe", q] as const,
  summary: (symbol: string) => ["ticker", symbol, "summary"] as const,
  bars: (symbol: string, timeframe: string) => ["ticker", symbol, "bars", timeframe] as const,
  technicals: (symbol: string) => ["ticker", symbol, "technicals"] as const,
  fundamentals: (symbol: string) => ["ticker", symbol, "fundamentals"] as const,
  earnings: (symbol: string) => ["ticker", symbol, "earnings"] as const,
  tickerNews: (symbol: string) => ["ticker", symbol, "news"] as const,
  signals: (symbol: string) => ["ticker", symbol, "signals"] as const,
  insights: (symbol: string) => ["ticker", symbol, "insights"] as const,
  predictions: (symbol: string) => ["ticker", symbol, "predictions"] as const,
  news: (params: string) => ["news", params] as const,
  newsUnread: ["news", "unread"] as const,
  alerts: ["alerts"] as const,
  rules: ["alerts", "rules"] as const,
  sync: (symbols: string) => ["sync", symbols] as const,
  health: ["system", "health"] as const,
  worker: ["ml", "health"] as const,
  jobs: ["ml", "jobs"] as const,
  models: ["ml", "models"] as const,
  ensembles: ["ml", "ensembles"] as const,
  userSettings: ["user", "settings"] as const,
};

export function useWatchlist() {
  return useQuery({
    queryKey: keys.watchlist,
    queryFn: () => api.get<{ items: WatchlistItem[]; count: number }>("/api/watchlist"),
    staleTime: 10_000,
    refetchInterval: 30_000,
  });
}

export function useAddWatchlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbol: string; is_favorite?: boolean; note?: string }) =>
      api.post<WatchlistItem>("/api/watchlist", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.watchlist });
      qc.invalidateQueries({ queryKey: keys.overview });
    },
  });
}

export function useRemoveWatchlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) => api.del<{ ok: boolean }>(`/api/watchlist/${symbol}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.watchlist });
      qc.invalidateQueries({ queryKey: keys.overview });
    },
  });
}

export function useUpdateWatchlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ symbol, body }: { symbol: string; body: { is_favorite?: boolean; note?: string } }) =>
      api.patch<WatchlistItem>(`/api/watchlist/${symbol}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.watchlist }),
  });
}

export function useMarketOverview() {
  return useQuery({
    queryKey: keys.overview,
    queryFn: () => api.get<MarketOverview>("/api/market/overview"),
    staleTime: 20_000,
    refetchInterval: 30_000,
  });
}

export function useMacro() {
  return useQuery({
    queryKey: keys.macro,
    queryFn: () => api.get<{ items: MacroItem[]; as_of: string }>("/api/market/macro"),
    staleTime: 60_000,
    refetchInterval: 120_000,
  });
}

export function useMarketStatus() {
  return useQuery({
    queryKey: keys.marketStatus,
    queryFn: () => api.get<MarketState & { data_sources: Record<string, unknown> }>("/api/market/status"),
    refetchInterval: 60_000,
  });
}

export function useMovers(symbols: string[] = []) {
  const param = symbols.join(",");
  return useQuery({
    queryKey: keys.movers(param),
    queryFn: () => api.get<Movers>(`/api/market/movers${qs({ symbols: param, limit: 6 })}`),
    refetchInterval: 20_000,
  });
}

export function useSearch(q: string) {
  return useQuery({
    queryKey: keys.search(q),
    queryFn: () => api.get<{ results: SearchResult[] }>(`/api/market/search${qs({ q, limit: 12 })}`),
    enabled: q.trim().length > 0,
    staleTime: 30_000,
  });
}

export function useUniverse(q: string) {
  return useQuery({
    queryKey: keys.universe(q),
    queryFn: () =>
      api.get<{ items: UniverseItem[]; count: number }>(`/api/market/universe${qs({ q, limit: 120 })}`),
    staleTime: 30_000,
  });
}

export function useSyncStatuses(symbols: string[]) {
  const param = symbols.join(",");
  return useQuery({
    queryKey: keys.sync(param),
    queryFn: () => api.get<{ items: SyncStatus[] }>(`/api/tickers/sync-status${qs({ symbols: param })}`),
    enabled: symbols.length > 0,
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const busy = items.some((item) => item.status === "running" || item.status === "pending");
      return busy ? 1200 : 20_000;
    },
  });
}

export function useTickerSummary(symbol: string) {
  return useQuery({
    queryKey: keys.summary(symbol),
    queryFn: () => api.get<TickerSummary>(`/api/tickers/${symbol}`),
    enabled: Boolean(symbol),
    refetchInterval: 30_000,
  });
}

export function useBars(symbol: string, timeframe: string, limit: number) {
  return useQuery({
    queryKey: [...keys.bars(symbol, timeframe), limit],
    queryFn: () =>
      api.get<{ symbol: string; timeframe: string; bars: Bar[]; count: number }>(
        `/api/tickers/${symbol}/bars${qs({ timeframe, limit })}`,
      ),
    enabled: Boolean(symbol),
    staleTime: 20_000,
    refetchInterval: 30_000,
  });
}

export function useTechnicals(symbol: string) {
  return useQuery({
    queryKey: keys.technicals(symbol),
    queryFn: () => api.get<{ symbol: string; technicals: Record<string, number | string | null> }>(
      `/api/tickers/${symbol}/technicals`,
    ),
    enabled: Boolean(symbol),
    staleTime: 120_000,
  });
}

export function useFundamentals(symbol: string) {
  return useQuery({
    queryKey: keys.fundamentals(symbol),
    queryFn: () => api.get<Fundamentals>(`/api/tickers/${symbol}/fundamentals`),
    enabled: Boolean(symbol),
    staleTime: 600_000,
  });
}

export function useRefreshFundamentals() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) =>
      api.get<Fundamentals>(`/api/tickers/${symbol}/fundamentals${qs({ refresh: true })}`),
    onSuccess: (data, symbol) => {
      qc.setQueryData(keys.fundamentals(symbol), data);
      qc.invalidateQueries({ queryKey: keys.earnings(symbol) });
    },
  });
}

export function useEarnings(symbol: string) {
  return useQuery({
    queryKey: keys.earnings(symbol),
    queryFn: () =>
      api.get<{ items: { date: string; eps_estimate?: number | null; eps_actual?: number | null; upcoming?: boolean }[] }>(
        `/api/tickers/${symbol}/earnings`,
      ),
    enabled: Boolean(symbol),
    staleTime: 600_000,
  });
}

export function useTickerNews(symbol: string) {
  return useQuery({
    queryKey: keys.tickerNews(symbol),
    queryFn: () => api.get<NewsPage>(`/api/tickers/${symbol}/news${qs({ limit: 24, days: 30 })}`),
    enabled: Boolean(symbol),
    staleTime: 60_000,
  });
}

export function useSignals(symbol: string, enabled = true) {
  return useQuery({
    queryKey: keys.signals(symbol),
    queryFn: () =>
      api.get<{ symbol: string; items: SignalDay[] }>(
        `/api/tickers/${symbol}/signals`,
      ),
    enabled: Boolean(symbol) && enabled,
    staleTime: 120_000,
  });
}

export function useInsights(symbol: string, enabled = true) {
  return useQuery({
    queryKey: keys.insights(symbol),
    queryFn: () => api.get<Insight>(`/api/tickers/${symbol}/insights`),
    enabled: Boolean(symbol) && enabled,
    staleTime: 300_000,
  });
}

export function usePredictions(symbol: string, enabled = true) {
  return useQuery({
    queryKey: keys.predictions(symbol),
    queryFn: () =>
      api.get<{ symbol: string; items: Record<string, Prediction> }>(
        `/api/tickers/${symbol}/predictions${qs({ horizons: "1,5,10" })}`,
      ),
    enabled: Boolean(symbol) && enabled,
    staleTime: 600_000,
  });
}

export function useNewsFeed(params: {
  symbols?: string;
  sentiment?: string;
  event?: string;
  unread?: boolean;
  limit?: number;
  offset?: number;
}) {
  const query = qs({
    symbols: params.symbols,
    sentiment: params.sentiment,
    event: params.event,
    unread: params.unread ? "true" : undefined,
    limit: params.limit ?? 24,
    offset: params.offset ?? 0,
  });
  return useQuery({
    queryKey: keys.news(query),
    queryFn: () => api.get<NewsPage>(`/api/news${query}`),
    staleTime: 30_000,
  });
}

export function useNewsUnread() {
  return useQuery({
    queryKey: keys.newsUnread,
    queryFn: () => api.get<{ unread: number }>("/api/news/unread-count"),
    staleTime: 45_000,
    refetchInterval: 60_000,
  });
}

export function useMarkNewsRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<{ ok: boolean }>(`/api/news/${id}/read`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["news"] });
    },
  });
}

export function useMarkAllNewsRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<{ ok: boolean; marked: number }>("/api/news/read-all"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["news"] }),
  });
}

export function useRefreshNews() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{ ingested: number; scored_symbols: number; alerts: number }>("/api/news/refresh"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["news"] });
      qc.invalidateQueries({ queryKey: keys.alerts });
    },
  });
}

export function useAlerts(limit = 60) {
  return useQuery({
    queryKey: [...keys.alerts, limit],
    queryFn: () => api.get<{ items: AlertItem[]; unread: number }>(`/api/alerts${qs({ limit })}`),
    staleTime: 20_000,
    refetchInterval: 30_000,
  });
}

export function useMarkAlertRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.post<{ ok: boolean }>(`/api/alerts/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.alerts }),
  });
}

export function useMarkAllAlertsRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<{ ok: boolean; marked: number }>("/api/alerts/read-all"),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.alerts }),
  });
}

export function useAlertRules() {
  return useQuery({
    queryKey: keys.rules,
    queryFn: () => api.get<{ items: AlertRule[] }>("/api/alerts/rules"),
  });
}

export function useCreateAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbol?: string; keywords?: string; min_severity?: string; enabled?: boolean }) =>
      api.post<AlertRule>("/api/alerts/rules", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.rules }),
  });
}

export function useUpdateAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) =>
      api.patch<AlertRule>(`/api/alerts/rules/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.rules }),
  });
}

export function useDeleteAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/api/alerts/rules/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.rules }),
  });
}

export function useSystemHealth() {
  return useQuery({
    queryKey: keys.health,
    queryFn: () => api.get<SystemHealth>("/api/system/health"),
    refetchInterval: 30_000,
  });
}

export function useTrainingJobs() {
  return useQuery({
    queryKey: keys.jobs,
    queryFn: () => api.get<{ items: TrainingJob[] }>("/api/ml/jobs"),
    // Poll fast only while a job is actively running; otherwise 30s is plenty
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const busy = items.some((j) => j.status === "running" || j.status === "pending");
      return busy ? 3_000 : 30_000;
    },
  });
}

export function useModelRuns() {
  return useQuery({
    queryKey: keys.models,
    queryFn: () => api.get<{ items: ModelRun[] }>("/api/ml/models"),
    refetchInterval: 60_000,
  });
}

export function useEnsembles() {
  return useQuery({
    queryKey: keys.ensembles,
    queryFn: () => api.get<{ items: EnsembleSummary[] }>("/api/ml/ensembles"),
    refetchInterval: 60_000,
  });
}

export function useStartTraining() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      preset?: string;
      symbols?: string[];
      horizons?: number[];
      epochs?: number;
      window?: number;
      include_chronos?: boolean;
    }) => api.post<{ job_id: string; status: string }>("/api/ml/train", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

export function useUserSettings() {
  return useQuery({
    queryKey: keys.userSettings,
    queryFn: () =>
      api.get<{ theme: string; default_horizon: number; alert_prefs: Record<string, unknown> }>(
        "/api/users/me/settings",
      ),
  });
}

export function useUpdateUserSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { theme?: string; default_horizon?: number; alert_prefs?: Record<string, unknown> }) =>
      api.patch<{ theme: string; default_horizon: number; alert_prefs: Record<string, unknown> }>(
        "/api/users/me/settings",
        body,
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.userSettings }),
  });
}

export function useLogin() {
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api.post<AuthResponse>("/api/auth/login", body),
  });
}

export function useRegister() {
  return useMutation({
    mutationFn: (body: { email: string; password: string; display_name?: string }) =>
      api.post<AuthResponse>("/api/auth/register", body),
  });
}

export function useLogout() {
  return useMutation({
    mutationFn: () => api.post<{ ok: boolean }>("/api/auth/logout"),
  });
}
