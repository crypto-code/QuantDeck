export interface User {
  id: number;
  email: string;
  display_name: string;
  created_at?: string;
}

export interface Quote {
  symbol: string;
  price: number;
  change: number;
  change_pct: number;
  prev_close?: number;
  open?: number;
  high?: number;
  low?: number;
  volume?: number;
  ts?: number;
  source?: string;
  as_of?: string;
}

export interface WatchlistItem {
  symbol: string;
  name: string;
  sector: string;
  exchange: string;
  is_favorite: boolean;
  sort_order: number;
  note: string;
  added_at: string;
  quote: Quote | null;
  sparkline?: number[];
}

export interface NewsItem {
  id: string;
  headline: string;
  summary: string;
  url: string;
  image_url: string;
  source: string;
  published_at: string | null;
  sentiment: number | null;
  sentiment_label: "positive" | "negative" | "neutral" | null;
  sentiment_pos?: number | null;
  sentiment_neg?: number | null;
  sentiment_neu?: number | null;
  novelty: number | null;
  event_type: string | null;
  importance: number | null;
  symbols: string[];
  read: boolean;
}

export interface AlertItem {
  id: number;
  symbol: string;
  severity: "low" | "medium" | "high";
  kind: string;
  message: string;
  news_id: string | null;
  headline: string;
  url: string;
  sentiment: number | null;
  event_type: string | null;
  created_at: string;
  read: boolean;
}

export interface AlertRule {
  id: number;
  symbol: string;
  keywords: string;
  min_severity: "low" | "medium" | "high";
  enabled: boolean;
}

export interface SyncStatus {
  symbol: string;
  status: "pending" | "running" | "ready" | "failed";
  stage: string;
  progress: number;
  message: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string | null;
}

export interface PredictionModelMap {
  [arch: string]: number;
}

export interface PredictionMetric {
  ic?: number;
  hit?: number;
  mae?: number;
  rmse?: number;
  n?: number;
}

export interface PredictionSlice extends PredictionMetric {
  from: string;
  to: string;
}

export interface PredictionEnsemble {
  selection: string;
  validation: PredictionMetric;
  test: PredictionMetric;
  preferred_torch?: string | null;
  slices?: PredictionSlice[];
}

export interface PredictionDriver {
  feature: string;
  impact: number;
  value: number | null;
}

export interface Prediction {
  symbol?: string;
  horizon?: number;
  as_of?: string;
  cached?: boolean;
  fallback?: boolean;
  direction: "up" | "down" | "neutral";
  expected_return: number;
  expected_price: number;
  confidence: number;
  model_version: string;
  models: PredictionModelMap;
  weights?: PredictionModelMap;
  drivers: PredictionDriver[];
  quantiles: { q10?: number; q50?: number; q90?: number };
  ensemble?: PredictionEnsemble;
  volatility?: number;
  horizon_days?: number;
  notes?: string;
  disclaimer?: string;
}

export interface Insight {
  symbol: string;
  available: boolean;
  error?: string;
  as_of?: string;
  price?: number;
  stance?: "bullish" | "bearish" | "neutral";
  score?: number;
  confidence?: number;
  components?: Record<string, number>;
  predictions?: Record<string, Prediction>;
  technicals?: Record<string, unknown>;
  news?: {
    count: number;
    sentiment: number;
    positive: number;
    negative: number;
    neutral: number;
    top_headlines: { headline: string; source: string; url: string; published_at: string; sentiment: number }[];
  };
  signals?: { date: string; sentiment_mean: number; news_count: number; news_pulse: number; novelty: number }[];
  earnings?: { date: string; eps_estimate?: number | null; eps_actual?: number | null; upcoming?: boolean }[];
  thesis?: string[];
  risks?: string[];
  model_version?: string;
}

export interface FundamentalEarnings {
  date: string;
  eps_estimate?: number | null;
  eps_actual?: number | null;
  revenue_estimate?: number | null;
  upcoming?: boolean;
}

export interface Fundamentals {
  symbol: string;
  name: string;
  sector: string;
  industry: string;
  country: string;
  website: string;
  description: string;
  logo: string;
  exchange: string;
  currency: string;
  recommendation: string;
  employees: number | null;
  analyst_count: number | null;
  market_cap: number | null;
  enterprise_value: number | null;
  pe_ttm: number | null;
  forward_pe: number | null;
  peg: number | null;
  pb: number | null;
  ps: number | null;
  dividend_yield: number | null;
  beta: number | null;
  eps_ttm: number | null;
  eps_forward: number | null;
  revenue_ttm: number | null;
  revenue_growth: number | null;
  earnings_growth: number | null;
  gross_margin: number | null;
  operating_margin: number | null;
  profit_margin: number | null;
  roe: number | null;
  roa: number | null;
  debt_to_equity: number | null;
  current_ratio: number | null;
  free_cashflow: number | null;
  target_mean: number | null;
  target_high: number | null;
  target_low: number | null;
  fifty_two_week_high: number | null;
  fifty_two_week_low: number | null;
  shares_outstanding: number | null;
  float_shares: number | null;
  price: number | null;
  book_value: number | null;
  total_debt: number | null;
  total_cash: number | null;
  net_income: number | null;
  total_equity: number | null;
  fcf_yield: number | null;
  earnings: FundamentalEarnings[];
  source: string;
  as_of: string | null;
  stale_after: string | null;
  updated_at: string | null;
  stale: boolean;
  error: string;
  alias: string | null;
}

export interface TickerSummary {
  symbol: string;
  name: string;
  sector: string;
  industry: string;
  exchange: string;
  quote: Quote | null;
  sync: SyncStatus;
  sparkline: { date: string; close: number }[];
  prediction: Prediction | null;
}

export interface Bar {
  time: string;
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source?: string;
}

export interface MarketState {
  is_open?: boolean;
  state?: string;
  session?: string;
  next_open?: string | null;
  next_close?: string | null;
  timestamp?: string;
  [key: string]: unknown;
}

export interface MarketOverview {
  market: MarketState;
  indices: { symbol: string; name: string; quote: Quote | null; sparkline: number[] }[];
  breadth: { advances: number; declines: number; universe: number };
}

export interface UniverseItem {
  symbol: string;
  name: string;
  sector: string;
  exchange: string;
  quote: Quote | null;
  sparkline: number[];
}

export interface Movers {
  gainers: Quote[];
  losers: Quote[];
  universe: number;
}

export interface SearchResult {
  symbol: string;
  name: string;
  exchange?: string;
  sector?: string;
}

export interface TrainingJob {
  id: string;
  kind: string;
  preset: string;
  status: string;
  progress: number;
  message: string;
  device: string;
  horizons?: number[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  elapsed_seconds?: number | null;
  eta_seconds?: number | null;
  expected_total_seconds?: number | null;
  eta_basis?: "history" | "progress" | "blended" | null;
  params?: Record<string, unknown>;
}

export interface EnsembleSummary {
  horizon: number;
  version: string;
  selection?: string;
  preferred_torch?: string | null;
  weights: Record<string, number>;
  metrics: Record<string, PredictionMetric | { val?: PredictionMetric; test?: PredictionMetric }>;
  ensemble?: { val?: PredictionMetric; test?: PredictionMetric };
  candidates?: Record<
    string,
    { weights: Record<string, number>; val?: PredictionMetric; test?: PredictionMetric }
  >;
  slices?: PredictionSlice[];
  artifacts?: Record<string, string>;
  device?: string;
  window?: number;
  file?: string;
}

export interface ModelRun {
  id: string;
  arch: string;
  horizon: number;
  version: string;
  universe: string;
  status: string;
  device: string;
  metrics: {
    val?: { ic?: number; hit?: number; mae?: number; rmse?: number; n?: number };
    test?: { ic?: number; hit?: number; mae?: number; rmse?: number; n?: number };
    error?: string;
  };
  started_at: string | null;
}

export interface WorkerHealth {
  online: boolean;
  /** "online" | "busy" (training but health unreachable) | "offline" */
  state?: "online" | "busy" | "offline" | "training";
  status?: string;
  error?: string;
  /** True when stale fields (device, model_version) come from the last good health check. */
  stale?: boolean;
  device?: {
    torch?: string;
    device?: string;
    mps?: boolean;
    cuda?: boolean;
    threads?: number;
  };
  training?: boolean;
  model_dir?: string;
  model_version?: string;
  checked_at?: string;
}

export interface SystemHealth {
  status: string;
  app: string;
  version: string;
  data_sources: Record<string, unknown>;
  ml_worker: Record<string, unknown>;
  device: unknown;
  torch: string | null;
  chronos: Record<string, unknown>;
}

export interface NewsPage {
  items: NewsItem[];
  has_more: boolean;
  offset: number;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface MacroItem {
  symbol: string;
  label: string;
  description: string;
  price: number;
  change_pct: number;
}

export interface SignalDay {
  date: string;
  sentiment_mean: number;
  news_count: number;
  news_pulse: number;
  novelty: number;
}

export interface OptionContract {
  strike: number | null;
  lastPrice: number | null;
  bid: number | null;
  ask: number | null;
  volume: number | null;
  openInterest: number | null;
  impliedVolatility: number | null;
  inTheMoney: boolean;
  // Black-Scholes greeks (vega per vol point, theta per day, rho per 1% rate)
  delta?: number | null;
  gamma?: number | null;
  vega?: number | null;
  theta?: number | null;
  rho?: number | null;
  iv_source?: "yfinance" | "solved" | null;
  unusual?: boolean;
}

export interface OptionsChain {
  symbol: string;
  expiry?: string;
  expiries: string[];
  calls: OptionContract[];
  puts: OptionContract[];
  spot?: number | null;
  as_of?: string;
  source?: string;
  delayed?: boolean;
  error?: string;
  rate?: number;
  rate_source?: string;
  dividend_yield?: number;
}

export interface PeerItem {
  symbol: string;
  name: string;
  is_subject?: boolean;
  market_cap: number | null;
  pe_ttm: number | null;
  pb: number | null;
  ps: number | null;
  ev_to_ebitda: number | null;
  revenue_growth: number | null;
  profit_margin: number | null;
  roe: number | null;
  beta: number | null;
}

export interface PeersResponse {
  symbol: string;
  sector: string;
  peers: PeerItem[];
  /** Percentile rank (0-100) of the subject vs peers; null when not computable. */
  ranks: Record<string, number | null>;
}

export interface InstitutionalHolder {
  holder: string;
  shares: number | null;
  /** Fraction of shares outstanding (0.08 = 8%). */
  pct_out: number | null;
  pct_change: number | null;
  value: number | null;
  date: string | null;
}

export interface InsiderTransaction {
  insider: string;
  relation: string;
  date: string | null;
  transaction: string;
  ownership: string;
  shares: number | null;
  value: number | null;
}

export interface MajorHolder {
  label: string;
  /** Fraction for kind="pct", raw number for kind="count". */
  value: number | null;
  kind: "pct" | "count";
}

export interface OwnershipData {
  symbol: string;
  major_holders: MajorHolder[];
  institutional: InstitutionalHolder[];
  insider_transactions: InsiderTransaction[];
  as_of: string;
  error?: string;
}

export interface FilingItem {
  form: string;
  filingDate: string;
  reportDate: string;
  primaryDocument: string;
  description: string;
  url: string;
  accessionNumber: string;
}

export interface FilingsResponse {
  symbol: string;
  filings: FilingItem[];
  count: number;
}

export interface CalendarEvent {
  symbol: string;
  name: string;
  date: string;
  eps_estimate: number | null;
  revenue_estimate: number | null;
  /** True when the date comes from the company's published calendar; false = estimated. */
  confirmed: boolean;
}

export interface CalendarResponse {
  events: CalendarEvent[];
  as_of: string;
}

export interface PortfolioPosition {
  id: number;
  symbol: string;
  shares: number;
  cost_basis: number;
  cost_total: number;
  notes: string;
  opened_at: string | null;
  updated_at: string | null;
  current_price: number | null;
  market_value: number | null;
  pnl_dollar: number | null;
  /** Percent (5.2 = +5.2%). */
  pnl_pct: number | null;
  beta: number | null;
  daily_vol: number | null;
  beta_adj_exposure: number | null;
  /** Percent of portfolio market value (25 = 25%). */
  weight_pct: number | null;
}

export interface PortfolioSummary {
  total_market_value: number;
  total_cost: number;
  total_pnl_dollar: number;
  /** Percent. */
  total_pnl_pct: number | null;
  portfolio_beta: number | null;
  var_1d_95: number | null;
  positions: number;
  top_gainer: string | null;
  top_loser: string | null;
}

export interface PositionMutationResult {
  id: number;
  symbol: string;
  shares: number;
  cost_basis: number;
}

export interface MonitoringHorizon {
  horizon: number;
  rolling_ic: number | null;
  rolling_hit: number | null;
  baseline_ic: number | null;
  degraded: boolean;
  status?: string;
  error?: string;
  source?: "live" | "backtest";
  n?: number | null;
  ic_lower?: number | null;
  coverage?: number | null;
  psi?: number | null;
}

export interface ModelVersion {
  version: string;
  created_at: string | null;
  git_sha: string | null;
  horizons: number[];
  metrics: Record<string, Record<string, number | null>> | null;
  promotion: {
    promoted?: boolean;
    reasons?: string[];
    partial?: boolean;
    promoted_horizons?: number[];
    rejected_horizons?: number[];
    carried_forward?: number[];
  } | null;
  has_manifest: boolean;
  current: boolean;
  previous: boolean;
}

export interface ModelVersionsResponse {
  current: string | null;
  previous: string | null;
  promoted_at: string | null;
  legacy_available: boolean;
  active: string | null;
  problems: string[];
  worker_online: boolean;
  items: ModelVersion[];
}

export interface RollbackResult {
  version: string;
  promoted_at: string;
  previous: string | null;
  reason: string;
  active: string | null;
  worker_online: boolean;
}

export interface MonitoringResponse {
  status: "ok" | "degraded";
  horizons: MonitoringHorizon[];
}


// -- M2: portfolios, risk, imports --------------------------------------------

export interface PortfolioInfo {
  id: number;
  name: string;
  positions: number;
  created_at: string | null;
}

export interface ImportRow {
  line: number;
  symbol: string;
  shares: number;
  cost_basis: number;
  notes: string;
}

export interface ImportResult {
  portfolio_id: number;
  dry_run: boolean;
  replace: boolean;
  count: number;
  rows: ImportRow[];
  errors: { line: number; error: string }[];
  source: "csv" | "alpaca-paper";
}

export interface RiskScenario {
  name: string;
  kind: string;
  pnl: number | null;
  pnl_pct: number | null;
  detail: string;
}

export interface PortfolioRisk {
  portfolio_id: number;
  name: string;
  as_of: string;
  total_value?: number | null;
  gross_exposure?: number | null;
  n_obs?: number;
  conf?: number;
  horizon_days?: number;
  realized_beta?: number;
  parametric: { var?: number | null; es?: number | null; sigma?: number | null };
  historical: { var?: number | null; es?: number | null; n_obs?: number };
  correlation: { symbols: string[]; matrix: (number | null)[][] };
  drawdown: { series: { date: string; value: number | null; drawdown: number | null }[]; max_drawdown: number | null };
  risk_attribution: { symbol: string; weight: number | null; marginal: number | null; component: number | null; pct_of_risk: number | null }[];
  return_attribution: { symbol: string; weight: number | null; return: number | null; contribution: number | null }[];
  scenarios: RiskScenario[];
  error?: string;
}

// -- M2: screener -------------------------------------------------------------

export type ScreenFieldKind = "pct" | "ratio" | "money" | "num" | "str";

export interface ScreenField {
  label: string;
  kind: ScreenFieldKind;
  group: "info" | "fundamentals" | "momentum" | "technicals" | "signals" | string;
}

export interface ScreenFilters {
  bands?: Record<string, { min?: number | null; max?: number | null }>;
  sectors?: string[];
  search?: string;
  sort?: string;
  desc?: boolean;
  limit?: number;
}

/** Percent-kind values are fractions (0.05 = 5%). */
export interface ScreenRow {
  symbol: string;
  name: string;
  sector: string;
  exchange: string;
  [field: string]: string | number | null;
}

export interface ScreenResult {
  rows: ScreenRow[];
  count: number;
  total: number;
  as_of: string | null;
}

export interface SavedScreen {
  id: number;
  name: string;
  filters: ScreenFilters;
  created_at: string | null;
  updated_at: string | null;
}

// -- M2: macro / breadth / sectors --------------------------------------------

export interface MacroSeries {
  id: string;
  label: string;
  unit: "pct" | "index" | "usd" | string;
  group: string;
  value: number | null;
  date: string | null;
  change: number | null;
  points: { date: string; value: number }[];
}

export interface MacroHistory {
  series: MacroSeries[];
  curve: {
    current: { tenor: number; series: string; value: number }[];
    month_ago: { tenor: number; series: string; value: number }[];
  };
  source: string;
  as_of: string;
}

export interface MacroRelease {
  date: string;
  name: string;
  kind: string;
  source: string;
  confirmed: boolean;
}

export interface MacroReleases {
  events: MacroRelease[];
  source: string;
  as_of: string;
  error?: string;
}

export interface Breadth {
  n: number;
  universe: number;
  advancers: number;
  decliners: number;
  unchanged: number;
  pct_above_sma50: number | null;
  pct_above_sma200: number | null;
  new_highs_52w: number;
  new_lows_52w: number;
  ad_line: { date: string; value: number }[];
  as_of: string | null;
}

/** Window returns are percents. */
export interface SectorPerf {
  symbol: string;
  name: string;
  price: number | null;
  "1d": number | null;
  "1w": number | null;
  "1m": number | null;
  "3m": number | null;
  "6m": number | null;
  "1y": number | null;
  ytd: number | null;
}

export interface SectorsResponse {
  sectors: SectorPerf[];
  windows: string[];
  as_of: string;
  source?: string;
  error?: string;
}

// -- M2: earnings detail, filings search/summary, workspaces ------------------

export interface EarningsEstimate {
  eps_avg: number | null;
  eps_low: number | null;
  eps_high: number | null;
  eps_year_ago: number | null;
  n_analysts: number | null;
  growth: number | null;
  revenue_avg: number | null;
  revenue_low: number | null;
  revenue_high: number | null;
  revenue_growth: number | null;
}

export type EstimatePeriod = "current_q" | "next_q" | "current_y" | "next_y";

export interface EarningsDetail {
  symbol: string;
  history: { date: string; quarter: string | null; eps_estimate: number | null; eps_actual: number | null; surprise_pct: number | null }[];
  estimates: Partial<Record<EstimatePeriod, EarningsEstimate>>;
  eps_trend: { period: EstimatePeriod; current: number | null; d7: number | null; d30: number | null; d60: number | null; d90: number | null }[];
  revisions: { period: EstimatePeriod; up_7d: number | null; up_30d: number | null; down_7d: number | null; down_30d: number | null }[];
  revision_history: { date: string; current_q_eps: number | null; current_y_eps: number | null }[];
  next_date: string | null;
  last_report_date: string | null;
  as_of: string;
  source: string;
  error?: string;
}

export interface FilingSearchHit {
  form: string;
  root_form: string | null;
  filed: string | null;
  period_ending: string | null;
  company: string | null;
  ticker: string | null;
  cik: string | null;
  accession: string | null;
  file_type: string | null;
  description: string | null;
  url: string;
  snippet: string | null;
}

export interface FilingSearchResponse {
  query: string;
  hits: FilingSearchHit[];
  total: number;
  error?: string;
}

export interface FilingSummary {
  url: string;
  sentences: string[];
  word_count: number;
  cached: boolean;
}

export interface WorkspaceItem {
  id: number;
  name: string;
  layout: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface SimEquityPoint {
  date: string;
  datetime?: string;
  portfolio_value_usd: number;
  cash_usd: number;
  benchmark_value_usd: number;
  symbol_prices?: Record<string, number>;
}

export interface SimTrade {
  date: string;
  datetime?: string;
  symbol: string;
  action: "buy" | "sell";
  side?: string | null;
  shares: number;
  price: number;
  dollar_amount: number;
  reason_top3: Array<{ feature: string; impact: number; value: number }>;
}

export interface SimPosition {
  symbol: string;
  shares: number;
  current_price: number;
  market_value_usd: number;
  unrealized_pnl_usd: number;
}

export interface SimMetrics {
  total_return_pct: number;
  total_return_usd: number;
  annualized_return: number;
  sharpe: number;
  max_drawdown: number;
  win_rate: number;
  n_trades: number;
  n_days: number;
}

export interface SimBenchmark {
  name: string;
  total_return_pct: number;
  total_return_usd: number;
  sharpe: number;
  max_drawdown: number;
}

export interface SimResult {
  equity_curve: SimEquityPoint[];
  trades: SimTrade[];
  final_positions: SimPosition[];
  metrics: SimMetrics;
  benchmark: SimBenchmark;
  agent_type?: "rl" | "rule_based";
  ga?: { fitness: number; genome?: Record<string, unknown> } | null;
}

export interface SimRun {
  id: string;
  status: "queued" | "running" | "done" | "error";
  config: Record<string, unknown>;
  progress_pct: number;
  created_at: string | null;
  completed_at: string | null;
  error: string | null;
  group_id?: string | null;
  profile_label?: string | null;
  generation?: number | null;
  partial_equity_curve?: SimEquityPoint[];
  latest_pnl_usd?: number;
  metrics_summary: { total_return_pct: number | null; sharpe: number | null; max_drawdown: number | null } | null;
  result?: SimResult;
}

export interface SimGroupRunSummary {
  id: string;
  label: string | null;
  status: "queued" | "running" | "done" | "error";
  progress_pct: number;
  partial_equity_curve: SimEquityPoint[];
  latest_pnl_usd: number;
  sharpe: number | null;
  fitness?: number | null;
  error: string | null;
  generation?: number | null;
  result?: SimResult | null;
}

export interface SimGroupWinner {
  runId: string;
  label: string;
  generation: number | null;
  selectionBasis: "fitness" | "sharpe" | "return";
  score: number;
  genome: Record<string, unknown> | null;
  metrics: SimMetrics | null;
  result?: SimResult | null;
}

export interface SimGroupResponse {
  runs: SimGroupRunSummary[];
  best_sharpe: { label: string; sharpe: number } | null;
  winner: SimGroupWinner | null;
  all_done: boolean;
}

export interface SimOrderInstruction {
  symbol: string;
  side: "BUY" | "SELL" | "SELL_SHORT" | "BUY_TO_COVER";
  shares: number;
  referencePrice: number;
  notional: number;
  note?: string;
}

export interface SimDayOrders {
  date: string;
  orders: SimOrderInstruction[];
}

export interface SimGroupEvent {
  runs: SimGroupRunSummary[];
  best_sharpe: { label: string; sharpe: number } | null;
  ga_active?: boolean;
}

export interface SimSSEEvent {
  status: "queued" | "running" | "done" | "error";
  progress_pct: number;
  error: string | null;
  partial_equity_curve: SimEquityPoint[];
  partial_trades: SimTrade[];
  latest_pnl_usd: number;
  agent_type: "rl" | "rule_based" | null;
}

export interface PredictionHistoryPoint {
  as_of: string;
  expected_return: number;
  q10: number | null;
  q90: number | null;
  realized_return: number | null;
  drivers: Array<{ feature: string; impact: number; value: number }>;
}
