/**
 * One place for "what is this number and how should I read it". Every InfoTip reads from here
 * so a term means the same thing on every page. Keep entries short: one sentence of
 * definition, one of interpretation (with concrete thresholds where they exist), and an
 * optional caveat about limits of the measure.
 */
export interface GlossaryEntry {
  title: string;
  what: string;
  read?: string;
  caveat?: string;
}

const G = {
  // -- Model & forecasting -------------------------------------------------
  forecast: {
    title: "Model forecast",
    what: "The ensemble's expected return over the horizon, with a likely range. It blends several models trained on price, fundamentals, macro and earnings features.",
    read: "Use the direction and the width of the range together. A small expected move inside a wide range means the model has little conviction.",
    caveat: "Forecasts are statistical tendencies across many stocks, not guarantees for one stock. Combine with your own research.",
  },
  forecast_interval: {
    title: "Forecast range",
    what: "The band the realized return is expected to fall in most of the time (lower-upper quantiles).",
    read: "Narrow = more confident. If the range straddles zero, the sign of the forecast is uncertain.",
  },
  horizon: {
    title: "Horizon",
    what: "How many trading days ahead the forecast looks (1D, 5D, 10D).",
    read: "Longer horizons are usually more predictable than 1-day moves, which are mostly noise.",
  },
  ic: {
    title: "Information coefficient (IC)",
    what: "Rank correlation between what the model predicted and what actually happened, across stocks.",
    read: "0 = no skill. 0.02-0.05 is typical for useful daily equity models; above 0.05 is strong; negative means the model is pointing the wrong way.",
    caveat: "Small numbers are normal: the edge comes from applying it consistently across many names.",
  },
  ic_lower: {
    title: "IC lower bound",
    what: "The pessimistic end of the 95% confidence interval for IC, given how many predictions were scored.",
    read: "Above 0 means the skill is statistically distinguishable from luck. Below 0 for several checks triggers an automatic retrain.",
  },
  hit_rate: {
    title: "Hit rate",
    what: "Share of predictions whose direction (up/down) matched the realized move.",
    read: "50% is a coin flip. 52-55% is a meaningful edge over many trades.",
  },
  coverage: {
    title: "Interval coverage",
    what: "How often realized returns landed inside the forecast range.",
    read: "Should be close to the nominal level (about 80%). Much lower means ranges are too narrow (overconfident); much higher means too wide.",
  },
  psi: {
    title: "Feature drift (PSI)",
    what: "Population Stability Index: how different today's inputs look from the data the model was trained on.",
    read: "< 0.1 stable · 0.1-0.25 moderate drift, watch · > 0.25 large drift, retrain recommended (done automatically).",
  },
  monitoring: {
    title: "Live monitoring",
    what: "Tracks how the served forecasts performed once the actual returns came in.",
    read: "\"Live\" uses real logged predictions; \"backtest\" is shown until enough live history accumulates.",
  },
  ensemble_selection: {
    title: "Ensemble selection",
    what: "How the individual models are combined. Equal weight is the default; a weighted blend is used only if it beats equal weight by a clear margin on out-of-sample data.",
    read: "\"equal\" is a sign of robustness, not weakness: weighting schemes tuned on small samples usually hurt live performance.",
  },
  baselines: {
    title: "Baselines",
    what: "Simple reference strategies on the same test data: random walk (no prediction, IC 0) and an equal-weight blend of all models.",
    read: "A model is worth serving only if it beats both.",
  },
  promotion_gate: {
    title: "Promotion gate",
    what: "A new model goes live for a horizon only if its test IC is not worse than the live model (within 0.005) and it beats both baselines.",
    read: "Horizons that fail keep serving the previous model, so a retrain can never make things worse.",
  },
  test_ic: {
    title: "Test IC",
    what: "IC on the most recent slice of history that was held out from training and model selection.",
    read: "The most honest estimate of how the model will do going forward.",
  },
  val_ic: {
    title: "Validation IC",
    what: "IC on the slice used to choose between models and blends.",
    read: "Tends to be optimistic or noisy; trust test IC more.",
  },
  model_version: {
    title: "Model version",
    what: "Each training run is saved as an immutable version with checksums. \"Live\" is what forecasts currently use.",
    read: "Roll back if a newer version misbehaves; the previous version stays on disk.",
  },
  training_eta: {
    title: "Estimated time remaining",
    what: "Based on progress so far and how long previous runs with the same preset took.",
    read: "Early estimates are rough; feature building and the first horizon take longest.",
  },
  worker: {
    title: "ML worker",
    what: "The local process that serves forecasts and runs training.",
    read: "\"Busy\" during training is normal; forecasts already cached keep working.",
  },

  // -- Technicals ---------------------------------------------------------
  rsi: {
    title: "RSI (14)",
    what: "Relative Strength Index: momentum of recent gains vs losses over 14 days, on a 0-100 scale.",
    read: "> 70 overbought (stretched, may cool off) · < 30 oversold (may bounce) · 30-70 neutral. Strong trends can stay overbought for weeks.",
  },
  macd: {
    title: "MACD histogram",
    what: "Difference between the MACD line (12/26-day EMA gap) and its 9-day signal line.",
    read: "Positive and rising = momentum building upward; negative and falling = momentum building downward. Crossings of zero mark momentum shifts.",
  },
  sma: {
    title: "Moving averages",
    what: "Average closing price over the last 20, 50 or 200 trading days; distance shows how far price is above/below.",
    read: "Above the 200-day = long-term uptrend. Price far above its averages is extended; far below is depressed.",
  },
  atr: {
    title: "ATR %",
    what: "Average True Range as a % of price: the typical daily trading range.",
    read: "Higher = more volatile. Useful for sizing positions and placing stops (e.g. 2x ATR).",
  },
  trend: {
    title: "Trend",
    what: "Classification from the alignment of price and its 20/50/200-day averages.",
    read: "Uptrend when price > 50-day > 200-day; downtrend when reversed; otherwise mixed.",
  },
  range_52w: {
    title: "52-week range position",
    what: "Distance from the 52-week high and low.",
    read: "Near highs often signals strength (momentum); near lows signals weakness or potential value.",
  },
  volume_z: {
    title: "Volume z-score",
    what: "Today's volume compared with its recent average, in standard deviations.",
    read: "> 2 is unusually heavy trading, often around news. Moves on heavy volume are more meaningful.",
  },
  momentum: {
    title: "Momentum",
    what: "Price return over the period (12-1 skips the most recent month).",
    read: "Stocks with strong 6-12-month momentum have historically tended to keep outperforming; 1-month moves tend to partly reverse.",
  },

  // -- Sentiment & news ---------------------------------------------------
  sentiment: {
    title: "News sentiment",
    what: "Average tone of recent headlines about the company, from -1 (negative) to +1 (positive).",
    read: "Extreme readings matter more than mild ones. Compare with price: positive news with falling price can signal it is already priced in.",
  },

  // -- Fundamentals / valuation -------------------------------------------
  pe: {
    title: "P/E ratio",
    what: "Share price divided by earnings per share (trailing 12 months, or forward estimates).",
    read: "Compare within the same sector. High P/E = market expects growth; low P/E = cheap or troubled. Negative earnings make it meaningless.",
  },
  ev_ebitda: {
    title: "EV / EBITDA",
    what: "Enterprise value (equity + debt - cash) relative to operating cash earnings.",
    read: "Capital-structure-neutral valuation. Roughly < 10 cheap, > 20 expensive, but varies by sector.",
  },
  ps: {
    title: "Price / Sales",
    what: "Market cap divided by annual revenue.",
    read: "Useful for unprofitable or cyclical companies. Judge against margins: high margins justify higher P/S.",
  },
  pb: {
    title: "Price / Book",
    what: "Market cap divided by accounting equity.",
    read: "Most useful for banks and asset-heavy businesses; less so for software.",
  },
  margins: {
    title: "Margins",
    what: "Profit as a share of revenue (gross, operating or net).",
    read: "Higher and stable is better. Compare with peers and the company's own history.",
  },
  roe: {
    title: "Return on equity",
    what: "Net income divided by shareholders' equity.",
    read: "> 15% is generally strong. Very high ROE can come from heavy debt rather than a great business.",
  },
  growth: {
    title: "Growth",
    what: "Year-over-year change in revenue or earnings.",
    read: "Accelerating growth is usually rewarded; decelerating growth often hurts the stock even if still positive.",
  },
  debt_equity: {
    title: "Debt / Equity",
    what: "Total debt relative to shareholders' equity.",
    read: "Higher means more financial leverage and risk when rates rise or earnings fall.",
  },
  dividend_yield: {
    title: "Dividend yield",
    what: "Annual dividends per share divided by price.",
    read: "Very high yields can signal the market expects a cut.",
  },
  beta: {
    title: "Beta",
    what: "Sensitivity of the stock to moves in the overall market (S&P 500).",
    read: "1 = moves with the market · > 1 amplifies market moves · < 1 dampens them.",
  },
  market_cap: {
    title: "Market cap",
    what: "Share price x shares outstanding.",
    read: "Large caps are generally more stable and liquid than small caps.",
  },
  peer_rank: {
    title: "Peer percentile",
    what: "Where this company ranks among its sector peers on the metric (0-100).",
    read: "Higher percentile = better on that metric (for valuation, cheaper).",
  },

  // -- Earnings -----------------------------------------------------------
  eps_surprise: {
    title: "EPS surprise",
    what: "Reported earnings per share vs the analyst consensus, in %.",
    read: "Consistent beats suggest conservative guidance or improving business; the stock reaction depends on guidance too.",
  },
  estimate_revisions: {
    title: "Estimate revisions",
    what: "How analysts changed their EPS estimates over the last 7/30/90 days.",
    read: "Rising estimates are one of the more reliable positive signals; falling estimates often precede weak price action.",
  },
  earnings_date: {
    title: "Earnings date",
    what: "Next expected report date. \"Scheduled\" is confirmed by the company; \"Estimated\" is projected from history.",
    read: "Volatility rises around reports; forecasts and options pricing reflect that.",
  },

  // -- Options ------------------------------------------------------------
  iv: {
    title: "Implied volatility",
    what: "Annualized volatility implied by option prices: the market's expectation of future movement.",
    read: "Compare with historical volatility. High IV makes options expensive and often precedes events like earnings.",
  },
  delta: {
    title: "Delta",
    what: "How much the option price changes for a $1 move in the stock; also a rough probability of finishing in the money.",
    read: "Calls 0 to 1, puts -1 to 0. 0.5 = at the money.",
  },
  gamma: {
    title: "Gamma",
    what: "How fast delta changes as the stock moves.",
    read: "Highest for at-the-money options near expiry: their value can swing sharply.",
  },
  theta: {
    title: "Theta",
    what: "Daily time decay: how much value the option loses per day, all else equal.",
    read: "Negative for buyers. Accelerates in the final weeks before expiry.",
  },
  vega: {
    title: "Vega",
    what: "Change in option price for a 1-point change in implied volatility.",
    read: "Long options gain when IV rises (e.g. into earnings) and lose when it collapses afterwards.",
  },
  put_call: {
    title: "Put/Call ratio",
    what: "Put volume or open interest divided by call volume or open interest.",
    read: "> 1 indicates more hedging or bearish positioning; very high readings are sometimes contrarian bullish.",
  },
  unusual_volume: {
    title: "Unusual options activity",
    what: "Contracts trading far above their open interest or normal volume.",
    read: "Can indicate informed positioning or hedging ahead of news. It is not directional on its own.",
  },
  max_pain: {
    title: "Max pain",
    what: "The strike at which the most open options would expire worthless.",
    read: "Price sometimes gravitates toward it near expiry; it is a weak signal.",
  },

  // -- Ownership ----------------------------------------------------------
  institutional: {
    title: "Institutional ownership",
    what: "Share of stock held by funds and institutions, from 13F filings (quarterly, delayed).",
    read: "High ownership adds liquidity but can amplify selling when funds rotate out.",
  },
  insider: {
    title: "Insider transactions",
    what: "Purchases and sales by executives and directors (Form 4).",
    read: "Open-market buys are a stronger signal than sales; sales are often planned or for diversification.",
  },

  // -- Portfolio & risk ---------------------------------------------------
  pnl: {
    title: "Profit & loss",
    what: "Unrealized gain or loss versus your cost basis.",
    read: "Weigh it against the position's size and risk, not just the percentage.",
  },
  weight: {
    title: "Weight",
    what: "Share of the portfolio's market value in this position.",
    read: "Single positions above ~10-15% concentrate risk.",
  },
  portfolio_beta: {
    title: "Portfolio beta",
    what: "Weighted average market sensitivity of your holdings.",
    read: "1.2 means the portfolio tends to move about 1.2% for every 1% market move.",
  },
  var: {
    title: "Value at Risk (1-day, 95%)",
    what: "A loss that should be exceeded on only about 1 trading day in 20, based on recent volatility and correlations.",
    read: "Compare to what you could tolerate losing in a bad day. It says nothing about how bad the worst days can be (see ES).",
  },
  es: {
    title: "Expected shortfall",
    what: "The average loss on the worst 5% of days.",
    read: "Always larger than VaR; a better measure of tail risk.",
  },
  drawdown: {
    title: "Drawdown",
    what: "Decline from the previous peak value.",
    read: "Max drawdown shows the worst peak-to-trough loss you would have lived through.",
  },
  correlation: {
    title: "Correlation",
    what: "How closely two holdings' daily returns move together (-1 to +1).",
    read: "Many pairs above 0.7 means less diversification than the number of positions suggests.",
  },
  attribution: {
    title: "Attribution",
    what: "How much each position contributed to the portfolio's return and risk.",
    read: "A position with a small weight but large risk contribution is worth a look.",
  },
  scenario: {
    title: "Scenario analysis",
    what: "Estimated portfolio impact of a market, sector or rates shock, or a replay of a past crisis.",
    read: "Use it to see which scenarios hurt most and whether you're comfortable with that exposure.",
  },
  daily_vol: {
    title: "Daily volatility",
    what: "Standard deviation of daily returns over recent history.",
    read: "Multiply by about 16 for an annualized figure.",
  },

  // -- Market breadth & sectors -------------------------------------------
  breadth: {
    title: "Market breadth",
    what: "How many stocks are participating in the market's move.",
    read: "Index rising while most stocks fall (narrow breadth) is a warning sign; broad participation supports the trend.",
  },
  advancers: {
    title: "Advancers / decliners",
    what: "Count of stocks up vs down today in the tracked universe.",
    read: "A ratio well above 1 signals broad buying.",
  },
  pct_above_ma: {
    title: "% above moving average",
    what: "Share of stocks trading above their 50- or 200-day average.",
    read: "> 70% strong/possibly stretched · < 30% weak/possibly washed out.",
  },
  new_highs_lows: {
    title: "52-week highs / lows",
    what: "Number of stocks at new 52-week highs vs lows.",
    read: "Expanding new highs confirm an uptrend; rising new lows during an index rally is a divergence.",
  },
  sector_heatmap: {
    title: "Sector performance",
    what: "Returns of the sector ETFs (XLK, XLF, ...) over the selected period.",
    read: "Leadership by defensive sectors (utilities, staples) often signals risk-off; cyclical leadership signals risk-on.",
  },

  // -- Macro --------------------------------------------------------------
  vix: {
    title: "VIX",
    what: "Implied 30-day volatility of the S&P 500, the market's \"fear gauge\".",
    read: "< 15 calm · 15-25 normal · > 25 stressed · > 35 panic. Spikes often coincide with market lows.",
  },
  yield_curve: {
    title: "Yield curve",
    what: "Treasury yields across maturities (3-month to 30-year).",
    read: "Normally upward sloping. Inverted (short > long) has historically preceded recessions.",
  },
  t10y2y: {
    title: "10Y - 2Y spread",
    what: "Difference between 10-year and 2-year Treasury yields.",
    read: "Negative = inverted curve (recession warning). Re-steepening from inversion has often come shortly before downturns.",
  },
  hy_spread: {
    title: "High-yield spread",
    what: "Extra yield investors demand to hold junk bonds over Treasuries.",
    read: "Widening = rising credit stress, usually bad for stocks; tight spreads = risk appetite.",
  },
  dollar: {
    title: "Trade-weighted dollar",
    what: "The US dollar against a basket of major currencies.",
    read: "A strong dollar hurts US multinationals' overseas earnings and commodities.",
  },
  oil: {
    title: "WTI crude oil",
    what: "US benchmark crude oil price.",
    read: "Rising oil helps energy stocks, hurts transports and consumers, and feeds inflation.",
  },
  rates: {
    title: "Treasury yields",
    what: "Yield on US government debt at the given maturity.",
    read: "Rising long yields pressure growth-stock valuations; short yields track Fed policy expectations.",
  },
  release_calendar: {
    title: "Economic releases",
    what: "Upcoming macro data (CPI, jobs, FOMC decisions...).",
    read: "Expect higher volatility around high-impact releases.",
  },

  // -- Screener -----------------------------------------------------------
  screener: {
    title: "Screener",
    what: "Filter the universe on fundamentals, momentum, sentiment and the model's 5-day forecast.",
    read: "Start broad, then tighten. Combining a few uncorrelated signals (value + momentum + forecast) is more robust than one extreme filter.",
  },

  // -- Additional terms (forecast detail, fundamentals, options, markets) --
  confidence: {
    title: "Forecast confidence",
    what: "How large the expected move is relative to the stock's normal volatility over the horizon (shown as 30-90%).",
    read: "Higher = the forecast stands out from everyday noise. Low confidence means the expected move is small compared with typical swings.",
    caveat: "It is a signal-to-noise gauge, not a probability that the forecast is right.",
  },
  model_blend: {
    title: "Model blend",
    what: "Each model's individual forecast (right) and its weight in the ensemble (bar).",
    read: "When most models agree on direction the blended call is more robust; a split vote means the signal is weak.",
  },
  drivers: {
    title: "Key drivers",
    what: "The input features that pushed this forecast up (green) or down (red) the most, from the model's feature attributions.",
    read: "Check whether the drivers make sense to you, e.g. momentum, valuation or news. A forecast driven by one odd feature deserves more skepticism.",
  },
  signal_synthesis: {
    title: "Signal synthesis",
    what: "A rule-based summary that blends the 5-day model forecast (32%), trend (24%), momentum (18%), news (14%) and MACD (12%) into one score and stance.",
    read: "Use it as a quick checklist of what lines up and what conflicts, then dig into the individual panels.",
    caveat: "Research output, not a recommendation.",
  },
  composite_score: {
    title: "Composite score",
    what: "Weighted sum of the components, from -1 (all bearish) to +1 (all bullish).",
    read: "Above +0.22 reads bullish, below -0.22 bearish, otherwise neutral. Confidence rises when more components point the same way.",
  },
  signal_components: {
    title: "Signal components",
    what: "Each input scaled to -1...+1: Forecast (model vs volatility), Trend (price vs 20/50-day averages and RSI), Momentum (5- and 20-day returns), News (sentiment and attention), Technicals (MACD).",
    read: "Components that disagree with the overall stance are the main risks to the read.",
  },
  news_pulse: {
    title: "Sentiment signals",
    what: "Sentiment is the average headline tone per day (-1 to +1). News pulse combines unusual tone, unusual article volume and novelty into one attention score (about -3 to +3).",
    read: "A pulse above ~1.5 means the stock is getting unusual, mostly positive attention; below -1.5 unusual negative attention. Pulse spikes often accompany large price moves.",
  },
  enterprise_value: {
    title: "Enterprise value",
    what: "Market cap plus debt minus cash: roughly what it would cost to buy the whole business.",
    read: "Used instead of market cap when comparing companies with very different debt levels (e.g. EV/EBITDA).",
  },
  peg: {
    title: "PEG ratio",
    what: "P/E divided by the expected annual earnings growth rate (in %).",
    read: "Around 1 = valuation in line with growth · < 1 cheap relative to growth · > 2 expensive relative to growth.",
    caveat: "Depends heavily on growth estimates, which are often too optimistic.",
  },
  eps: {
    title: "Earnings per share (EPS)",
    what: "Net income divided by shares outstanding. TTM uses the last four reported quarters; forward uses analyst estimates.",
    read: "Rising EPS over time is what ultimately drives the share price. Forward EPS above TTM means analysts expect growth.",
  },
  analyst_target: {
    title: "Analyst price target",
    what: "The average 12-month price target from analysts covering the stock; high and low show the spread of opinions.",
    read: "A wide high-low gap means analysts disagree. Targets tend to follow the price and are often optimistic, so treat upside as sentiment, not a forecast.",
  },
  current_ratio: {
    title: "Current ratio",
    what: "Current assets divided by current liabilities (bills due within a year).",
    read: "> 1.5 comfortable · 1-1.5 adequate · < 1 may depend on new financing or cash flow to pay near-term bills.",
  },
  roa: {
    title: "Return on assets",
    what: "Net income divided by total assets.",
    read: "> 5% is generally good for most industries; banks run much lower (~1%). Unlike ROE, it is not inflated by debt.",
  },
  fcf_yield: {
    title: "Free cash flow yield",
    what: "Free cash flow (operating cash flow minus capex) divided by market cap.",
    read: "> 5% is generous and suggests the stock is cheap on cash generation; negative means the company is consuming cash.",
  },
  open_interest: {
    title: "Open interest (OI)",
    what: "Number of option contracts currently open at this strike and expiry.",
    read: "Higher OI means a more liquid contract with tighter spreads. Volume far above OI suggests new positions are being opened today.",
  },
  moneyness: {
    title: "ITM / ATM / OTM",
    what: "In the money: the option has intrinsic value now (call strike below spot, put strike above). ATM = strike closest to the current price. OTM = no intrinsic value yet.",
    read: "OTM options are cheaper but need a bigger move to pay off; ITM options behave more like the stock itself.",
  },
  options_chain: {
    title: "Options chain",
    what: "Listed call and put contracts for the selected expiry, with prices, activity, implied volatility and (optionally) Black-Scholes greeks.",
    read: "IV is colored amber above 30% and red above 60%. Rows flagged Unusual trade far above their normal activity.",
    caveat: "Data is delayed. "m" marks IV solved from the bid/ask mid because the vendor value was missing.",
  },
  ad_line: {
    title: "Advance-decline line",
    what: "Running total of (advancers - decliners) each day.",
    read: "Rising with the index confirms broad participation. An index making new highs while the A/D line falls is a classic warning sign.",
  },
  analyst_estimates: {
    title: "Analyst estimates",
    what: "Consensus EPS and revenue forecasts for upcoming quarters and fiscal years, with the range across analysts and growth vs the year-ago period.",
    read: "A narrow low-high range means analysts agree. Growth is what the stock is priced for; results above it tend to be rewarded.",
  },
  ownership_breakdown: {
    title: "Ownership breakdown",
    what: "Share of the company held by insiders and institutions, and how many institutions hold it.",
    read: "High insider ownership aligns management with shareholders. Very high institutional ownership can mean crowded positioning.",
  },
} satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof G;
export const GLOSSARY: Record<GlossaryKey, GlossaryEntry> = G;

/** Plain-language read of an IC value for the "current" line of a tooltip. */
export function describeIc(ic: number | null | undefined): string | null {
  if (ic == null || !Number.isFinite(ic)) return null;
  if (ic < 0) return `${ic.toFixed(3)}: pointing the wrong way recently. Treat forecasts with caution.`;
  if (ic < 0.01) return `${ic.toFixed(3)}: no meaningful skill at the moment.`;
  if (ic < 0.03) return `${ic.toFixed(3)}: weak but usable edge across many stocks.`;
  if (ic < 0.06) return `${ic.toFixed(3)}: solid predictive skill for equity returns.`;
  return `${ic.toFixed(3)}: unusually strong. Double-check it holds up live.`;
}

export function describePsi(psi: number | null | undefined): string | null {
  if (psi == null || !Number.isFinite(psi)) return null;
  if (psi < 0.1) return `${psi.toFixed(3)}: inputs look like the training data.`;
  if (psi < 0.25) return `${psi.toFixed(3)}: moderate drift. Watch performance.`;
  return `${psi.toFixed(3)}: large drift. A retrain is warranted.`;
}

export function describeRsi(rsi: number | null | undefined): string | null {
  if (rsi == null || !Number.isFinite(rsi)) return null;
  if (rsi > 70) return `${rsi.toFixed(1)}: overbought. Momentum is strong but stretched.`;
  if (rsi < 30) return `${rsi.toFixed(1)}: oversold. Selling may be exhausted.`;
  return `${rsi.toFixed(1)}: neutral momentum.`;
}

export function describeVix(vix: number | null | undefined): string | null {
  if (vix == null || !Number.isFinite(vix)) return null;
  if (vix < 15) return `${vix.toFixed(1)}: calm markets.`;
  if (vix < 25) return `${vix.toFixed(1)}: normal volatility.`;
  if (vix < 35) return `${vix.toFixed(1)}: elevated stress.`;
  return `${vix.toFixed(1)}: panic-level volatility.`;
}
