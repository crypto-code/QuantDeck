import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, qs, sseUrl } from "@/api/client";
import type {
  AlertItem,
  AlertRule,
  AuthResponse,
  Bar,
  CalendarResponse,
  FilingsResponse,
  Insight,
  MacroItem,
  MarketOverview,
  MarketState,
  EnsembleSummary,
  Fundamentals,
  ModelRun,
  MonitoringResponse,
  ModelVersionsResponse,
  RollbackResult,
  Movers,
  NewsItem,
  NewsPage,
  OptionsChain,
  OwnershipData,
  PeersResponse,
  PortfolioPosition,
  PortfolioSummary,
  PositionMutationResult,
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
  PortfolioInfo,
  PortfolioRisk,
  ImportResult,
  ScreenField,
  ScreenFilters,
  ScreenResult,
  SavedScreen,
  MacroHistory,
  MacroReleases,
  Breadth,
  SectorsResponse,
  EarningsDetail,
  FilingSearchResponse,
  FilingSummary,
  WorkspaceItem,
  SimRun,
  PredictionHistoryPoint,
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
  options: (symbol: string, expiry?: string) => ["ticker", symbol, "options", expiry ?? ""] as const,
  peers: (symbol: string) => ["ticker", symbol, "peers"] as const,
  ownership: (symbol: string) => ["ticker", symbol, "ownership"] as const,
  filings: (symbol: string, form?: string) => ["ticker", symbol, "filings", form ?? ""] as const,
  calendar: ["market", "calendar"] as const,
  portfolio: ["portfolio"] as const,
  portfolioPositions: (pid?: number | null) => ["portfolio", "positions", pid ?? "default"] as const,
  portfolioSummary: (pid?: number | null) => ["portfolio", "summary", pid ?? "default"] as const,
  portfolioRisk: (pid?: number | null) => ["portfolio", "risk", pid ?? "default"] as const,
  portfolios: ["portfolio", "list"] as const,
  screenFields: ["market", "screen", "fields"] as const,
  screen: (filters: string) => ["market", "screen", filters] as const,
  savedScreens: ["screens"] as const,
  macroHistory: (series: string, days: number) => ["market", "macro", "history", series, days] as const,
  macroReleases: ["market", "macro", "releases"] as const,
  breadth: ["market", "breadth"] as const,
  sectors: ["market", "sectors"] as const,
  earningsDetail: (symbol: string) => ["ticker", symbol, "earnings", "detail"] as const,
  filingSearch: (params: string) => ["filings", "search", params] as const,
  filingSummary: (url: string) => ["filings", "summary", url] as const,
  workspaces: ["workspaces"] as const,
  monitoring: ["ml", "monitoring"] as const,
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

export function useTechnicals(symbol: string, enabled = true) {
  return useQuery({
    queryKey: keys.technicals(symbol),
    queryFn: () => api.get<{ symbol: string; technicals: Record<string, number | string | null> }>(
      `/api/tickers/${symbol}/technicals`,
    ),
    enabled: Boolean(symbol) && enabled,
    retry: false,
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

export function useWorkerHealth() {
  return useQuery({
    queryKey: keys.worker,
    queryFn: () => api.get<WorkerHealth>("/api/ml/health"),
    // Poll every 10 s during training so the chip updates promptly; 60 s otherwise
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.training || data?.state === "training" || data?.state === "busy" ? 10_000 : 60_000;
    },
    staleTime: 8_000,
  });
}

export function useTrainingJobs() {
  return useQuery({
    queryKey: keys.jobs,
    queryFn: () => api.get<{ items: TrainingJob[] }>("/api/ml/jobs"),
    // Poll every 3 s while running (shows ETA + progress), 30 s otherwise
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const busy = items.some((j) => j.status === "running" || j.status === "pending" || j.status === "queued");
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

export function useOptions(symbol: string, expiry?: string) {
  return useQuery({
    queryKey: keys.options(symbol, expiry),
    queryFn: () =>
      api.get<OptionsChain>(`/api/tickers/${symbol}/options${qs({ expiry: expiry ?? "" })}`),
    enabled: Boolean(symbol),
    staleTime: 60_000,
  });
}

export function usePeers(symbol: string) {
  return useQuery({
    queryKey: keys.peers(symbol),
    queryFn: () => api.get<PeersResponse>(`/api/tickers/${symbol}/peers`),
    enabled: Boolean(symbol),
    staleTime: 300_000,
  });
}

export function useOwnership(symbol: string) {
  return useQuery({
    queryKey: keys.ownership(symbol),
    queryFn: () => api.get<OwnershipData>(`/api/tickers/${symbol}/ownership`),
    enabled: Boolean(symbol),
    staleTime: 300_000,
  });
}

export function useFilings(symbol: string, form?: string) {
  return useQuery({
    queryKey: keys.filings(symbol, form),
    queryFn: () =>
      api.get<FilingsResponse>(`/api/tickers/${symbol}/filings${qs({ limit: 20, form: form ?? "" })}`),
    enabled: Boolean(symbol),
    staleTime: 300_000,
  });
}

export function useEarningsCalendar(watchlistOnly = false) {
  return useQuery({
    queryKey: [...keys.calendar, watchlistOnly],
    queryFn: () =>
      api.get<CalendarResponse>(`/api/market/calendar${qs({ watchlist_only: watchlistOnly })}`),
    staleTime: 300_000,
  });
}

export function usePortfolio(portfolioId?: number | null) {
  return useQuery({
    queryKey: keys.portfolioPositions(portfolioId),
    queryFn: () =>
      api.get<{ positions: PortfolioPosition[]; count: number }>(`/api/portfolio${qs({ portfolio_id: portfolioId })}`),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}

export function usePortfolioSummary(portfolioId?: number | null) {
  return useQuery({
    queryKey: keys.portfolioSummary(portfolioId),
    queryFn: () => api.get<PortfolioSummary>(`/api/portfolio/summary${qs({ portfolio_id: portfolioId })}`),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}

export function usePortfolioRisk(portfolioId?: number | null, enabled = true) {
  return useQuery({
    queryKey: keys.portfolioRisk(portfolioId),
    queryFn: () => api.get<PortfolioRisk>(`/api/portfolio/risk${qs({ portfolio_id: portfolioId })}`),
    enabled,
    staleTime: 120_000,
  });
}

/** Every portfolio query shares the ["portfolio"] prefix, so one invalidation refreshes all of them. */
function useInvalidatePortfolio() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: keys.portfolio });
}

export function usePortfolios() {
  return useQuery({
    queryKey: keys.portfolios,
    queryFn: () => api.get<{ portfolios: PortfolioInfo[]; count: number }>("/api/portfolio/portfolios"),
    staleTime: 60_000,
  });
}

export function useCreatePortfolio() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (name: string) => api.post<PortfolioInfo>("/api/portfolio/portfolios", { name }),
    onSuccess: invalidate,
  });
}

export function useRenamePortfolio() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      api.patch<{ id: number; name: string }>(`/api/portfolio/portfolios/${id}`, { name }),
    onSuccess: invalidate,
  });
}

export function useDeletePortfolio() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/api/portfolio/portfolios/${id}`),
    onSuccess: invalidate,
  });
}

export function useAddPosition() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (body: { symbol: string; shares: number; cost_basis: number; notes?: string; portfolio_id?: number | null }) =>
      api.post<PositionMutationResult>("/api/portfolio", body),
    onSuccess: invalidate,
  });
}

export function useUpdatePosition() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<{ shares: number; cost_basis: number; notes: string }> }) =>
      api.patch<PositionMutationResult>(`/api/portfolio/${id}`, body),
    onSuccess: invalidate,
  });
}

export function useDeletePosition() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/api/portfolio/${id}`),
    onSuccess: invalidate,
  });
}

/** dry_run=true returns a preview (rows + per-line errors) without writing. */
export function useImportCsv() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (body: { csv: string; portfolio_id?: number | null; replace?: boolean; dry_run: boolean }) =>
      api.post<ImportResult>("/api/portfolio/import/csv", body),
    onSuccess: (data) => {
      if (!data.dry_run) invalidate();
    },
  });
}

export function useImportAlpaca() {
  const invalidate = useInvalidatePortfolio();
  return useMutation({
    mutationFn: (body: { portfolio_id?: number | null; replace?: boolean; dry_run: boolean }) =>
      api.post<ImportResult>("/api/portfolio/import/alpaca", body),
    onSuccess: (data) => {
      if (!data.dry_run) invalidate();
    },
  });
}

// -- screener -----------------------------------------------------------------

export function useScreenFields() {
  return useQuery({
    queryKey: keys.screenFields,
    queryFn: () => api.get<{ fields: Record<string, ScreenField> }>("/api/market/screen/fields"),
    staleTime: Infinity,
  });
}

export function useScreen(filters: ScreenFilters) {
  const serialized = JSON.stringify(filters);
  return useQuery({
    queryKey: keys.screen(serialized),
    queryFn: () => api.post<ScreenResult>("/api/market/screen", filters),
    staleTime: 60_000,
    placeholderData: (prev) => prev,
  });
}

export function screenCsvPath(filters: ScreenFilters): string {
  return `/api/market/screen.csv${qs({ filters: JSON.stringify(filters) })}`;
}

export function useSavedScreens() {
  return useQuery({
    queryKey: keys.savedScreens,
    queryFn: () => api.get<{ screens: SavedScreen[]; count: number }>("/api/screens"),
    staleTime: 60_000,
  });
}

export function useSaveScreen() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name, filters }: { id?: number; name: string; filters: ScreenFilters }) =>
      id
        ? api.patch<SavedScreen>(`/api/screens/${id}`, { name, filters })
        : api.post<SavedScreen>("/api/screens", { name, filters }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.savedScreens }),
  });
}

export function useDeleteScreen() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/api/screens/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.savedScreens }),
  });
}

// -- macro / breadth / sectors ------------------------------------------------

export function useMacroHistory(series: string[] = [], days = 730) {
  const ids = series.join(",");
  return useQuery({
    queryKey: keys.macroHistory(ids, days),
    queryFn: () => api.get<MacroHistory>(`/api/market/macro/history${qs({ series: ids, days })}`),
    staleTime: 30 * 60_000,
  });
}

export function useMacroReleases(days = 45) {
  return useQuery({
    queryKey: [...keys.macroReleases, days],
    queryFn: () => api.get<MacroReleases>(`/api/market/macro/releases${qs({ days })}`),
    staleTime: 60 * 60_000,
  });
}

export function useBreadth() {
  return useQuery({
    queryKey: keys.breadth,
    queryFn: () => api.get<Breadth>("/api/market/breadth"),
    staleTime: 5 * 60_000,
  });
}

export function useSectors() {
  return useQuery({
    queryKey: keys.sectors,
    queryFn: () => api.get<SectorsResponse>("/api/market/sectors"),
    staleTime: 10 * 60_000,
  });
}

// -- earnings detail / filings search / workspaces ----------------------------

export function useEarningsDetail(symbol: string, enabled = true) {
  return useQuery({
    queryKey: keys.earningsDetail(symbol),
    queryFn: () => api.get<EarningsDetail>(`/api/tickers/${symbol}/earnings/detail`),
    enabled: Boolean(symbol) && enabled,
    staleTime: 30 * 60_000,
  });
}

export function useFilingSearch(params: { q: string; forms?: string; symbol?: string; start?: string; end?: string }) {
  const key = JSON.stringify(params);
  return useQuery({
    queryKey: keys.filingSearch(key),
    queryFn: () => api.get<FilingSearchResponse>(`/api/filings/search${qs({ ...params, limit: 40 })}`),
    enabled: params.q.trim().length >= 2,
    staleTime: 10 * 60_000,
  });
}

export function useFilingSummary(url: string | null) {
  return useQuery({
    queryKey: keys.filingSummary(url ?? ""),
    queryFn: () => api.get<FilingSummary>(`/api/filings/summary${qs({ url: url ?? "", sentences: 10 })}`),
    enabled: Boolean(url),
    staleTime: Infinity,
    retry: false,
  });
}

export function useWorkspaces() {
  return useQuery({
    queryKey: keys.workspaces,
    queryFn: () => api.get<{ workspaces: WorkspaceItem[]; count: number }>("/api/workspaces"),
    staleTime: 60_000,
  });
}

export function useSaveWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name, layout }: { id?: number; name: string; layout: Record<string, unknown> }) =>
      id
        ? api.patch<WorkspaceItem>(`/api/workspaces/${id}`, { name, layout })
        : api.post<WorkspaceItem>("/api/workspaces", { name, layout }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.workspaces }),
  });
}

export function useDeleteWorkspace() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/api/workspaces/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.workspaces }),
  });
}

export function useMonitoring() {
  return useQuery({
    queryKey: keys.monitoring,
    queryFn: () => api.get<MonitoringResponse>("/api/ml/monitoring"),
    staleTime: 60_000,
    retry: false,
  });
}

export function useModelVersions() {
  return useQuery({
    queryKey: ["ml", "versions"],
    queryFn: () => api.get<ModelVersionsResponse>("/api/ml/versions"),
    staleTime: 60_000,
    retry: false,
  });
}

export function useRollback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (version?: string) => api.post<RollbackResult>("/api/ml/rollback", version ? { version } : {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ml"] });
      qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "ticker" && q.queryKey[2] === "predictions" });
    },
  });
}

// ----- Simulator -----

export function useSimRuns() {
  return useQuery({
    queryKey: ["simulator", "runs"],
    queryFn: () => api.get<{ items: SimRun[] }>("/api/simulator/runs"),
    staleTime: 5_000,
    refetchInterval: 5_000,
  });
}

export function useSimRun(runId: string | null, polling: boolean) {
  return useQuery({
    queryKey: ["simulator", "runs", runId],
    queryFn: () => api.get<SimRun>(`/api/simulator/runs/${runId}`),
    enabled: Boolean(runId),
    staleTime: 0,
    refetchInterval: polling ? 3_000 : false,
  });
}

export function useStartSimulation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      start_date: string;
      end_date: string;
      initial_capital: number;
      allow_shorts: boolean;
      cost_bps: number;
      population?: boolean;
      genetic_algorithm?: boolean;
    }) => api.post<{ run_id?: string; group_id?: string; run_ids?: string[]; status: string; mode?: string }>("/api/simulator/run", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["simulator", "runs"] });
    },
  });
}

export function useSimGroup(groupId: string | null) {
  return useQuery({
    queryKey: ["simulator", "group", groupId],
    queryFn: () => api.get<import("../lib/types").SimGroupEvent>(`/api/simulator/group/${groupId}`),
    enabled: Boolean(groupId),
    staleTime: 2_000,
    refetchInterval: 2_000,
  });
}

export function useSimSSE(runId: string | null, active: boolean) {
  const [state, setState] = React.useState<import("../lib/types").SimSSEEvent | null>(null);

  React.useEffect(() => {
    if (!runId || !active) return;
    const es = new EventSource(sseUrl(`/api/simulator/runs/${runId}/stream`));
    es.onmessage = (e) => {
      try {
        const parsed = JSON.parse(e.data) as import("../lib/types").SimSSEEvent;
        setState(parsed);
        if (parsed.status === "done" || parsed.status === "error") {
          es.close();
        }
      } catch {
        // ignore parse errors
      }
    };
    es.onerror = () => es.close();
    return () => es.close();
  }, [runId, active]);

  return state;
}

export function useSimGroupSSE(groupId: string | null, active: boolean) {
  const [state, setState] = React.useState<import("../lib/types").SimGroupEvent | null>(null);

  React.useEffect(() => {
    if (!groupId || !active) return;
    const es = new EventSource(sseUrl(`/api/simulator/group/${groupId}/stream`));
    es.onmessage = (e) => {
      try {
        const parsed = JSON.parse(e.data) as import("../lib/types").SimGroupEvent;
        setState(parsed);
        // Don't close while GA is still spawning new generation runs
        const allDone = parsed.runs.every(r => r.status === "done" || r.status === "error");
        if (allDone && !parsed.ga_active) es.close();
      } catch {
        // ignore parse errors
      }
    };
    es.onerror = () => es.close();
    return () => es.close();
  }, [groupId, active]);

  return state;
}

export function useDeleteSimRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => api.del(`/api/simulator/runs/${runId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["simulator", "runs"] });
    },
  });
}

export function useRLModels() {
  return useQuery({
    queryKey: ["simulator", "models"],
    queryFn: () => api.get<{ items: unknown[] }>("/api/simulator/models"),
    staleTime: 60_000,
  });
}

export function useWatchlistSymbols() {
  return useQuery({
    queryKey: ["simulator", "watchlist-symbols"],
    queryFn: () => api.get<{ symbols: string[] }>("/api/simulator/watchlist-symbols"),
    staleTime: 30_000,
  });
}

export function usePredictionHistory(symbol: string, horizon: number, enabled: boolean) {
  return useQuery({
    queryKey: ["ticker", symbol, "prediction-history", horizon],
    queryFn: () =>
      api.get<{ symbol: string; horizon: number; history: PredictionHistoryPoint[] }>(
        `/api/ml/ticker/${symbol}/history${qs({ horizon, n: 20 })}`
      ),
    enabled: enabled && Boolean(symbol),
    staleTime: 60_000,
  });
}

export function useFeatureImportance(horizon: number) {
  return useQuery({
    queryKey: ["ml", "feature-importance", horizon],
    queryFn: () =>
      api.get<{ horizon: number; feature_importance: Record<string, number> }>(
        `/api/ml/feature-importance${qs({ horizon })}`
      ),
    staleTime: 300_000,
  });
}

// suppress unused import warning - WorkerHealth is used by callers via re-export
export type { WorkerHealth, NewsItem };
