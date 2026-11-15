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
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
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
  status?: string;
  error?: string;
  device?: {
    torch?: string;
    device?: string;
    mps?: boolean;
    cuda?: boolean;
    threads?: number;
  };
  training?: boolean;
  model_dir?: string;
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
