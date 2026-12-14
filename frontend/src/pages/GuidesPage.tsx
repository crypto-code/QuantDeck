import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  BookOpen,
  BrainCircuit,
  Database,
  Globe2,
  Layers,
  Radio,
  Terminal,
} from "lucide-react";
import { SectionHeader } from "@/components/ui/Section";

const HORIZONS = [
  { label: "1D", detail: "Next session. Noisiest horizon; use the range, not just the point." },
  { label: "5D", detail: "One trading week. The primary model horizon and the default view." },
  { label: "10D", detail: "Two trading weeks. Wider error band; better for swing context." },
];

const MODELS = [
  {
    name: "Ridge",
    kind: "Linear",
    detail: "Regularized linear baseline on engineered features. Stable and fast; usually the largest weight.",
  },
  {
    name: "LightGBM",
    kind: "Boosted trees",
    detail: "Gradient boosting with early stopping. Captures non-linear feature interactions.",
  },
  {
    name: "HistGB",
    kind: "Boosted trees",
    detail: "Scikit-learn histogram gradient boosting. A second, differently regularized tree view.",
  },
  {
    name: "ExtraTrees",
    kind: "Random forest",
    detail: "Extremely randomized trees. Adds variance reduction and a robust non-linear baseline.",
  },
  {
    name: "PatchTST",
    kind: "Transformer",
    detail: "Patch-based time-series transformer over a 64-day window. Runs on Metal when available.",
  },
  {
    name: "ModernTCN",
    kind: "Temporal CNN",
    detail: "Large-kernel temporal convolution network over the same sequence window.",
  },
];

const TROUBLESHOOTING = [
  {
    problem: "Worker offline on the Models page",
    fix: "The ML worker listens on 127.0.0.1:8010. Check logs/worker.log, then restart with ./scripts/service.sh restart.",
  },
  {
    problem: "Forecast shows a baseline badge",
    fix: "That horizon has no trained artifact yet. Open Models, run a fast training job, and wait for the job to finish.",
  },
  {
    problem: "Dashboard prices are stale",
    fix: "Quotes stream over /ws/quotes and also poll every 20-30s. Confirm the API is healthy and the quote hub has market keys.",
  },
  {
    problem: "Port already in use",
    fix: "Stop the dev servers before installing the LaunchAgent. The service refuses to start if 8010 or 8011 is occupied.",
  },
];

export function GuidesPage() {
  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
          <BookOpen className="h-3.5 w-3.5" /> Operator handbook
        </div>
        <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
          Guides
        </h1>
        <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-mist-500">
          How AlphaScope ingests data, builds forecasts, evaluates models, and runs as a local macOS
          service. Everything here is research tooling, not investment advice.
        </p>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {[
          { icon: BarChart3, label: "Universe", value: "12 core symbols", sub: "expandable watchlist" },
          { icon: Layers, label: "Horizons", value: "1D · 5D · 10D", sub: "chronological holdout" },
          { icon: BrainCircuit, label: "Models", value: "6 architectures", sub: "ensemble by validation IC" },
          { icon: Radio, label: "Live data", value: "WebSocket + poll", sub: "IEX quotes when keyed" },
        ].map((card) => (
          <div key={card.label} className="panel p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">
                {card.label}
              </span>
              <card.icon className="h-3.5 w-3.5 text-mist-500" />
            </div>
            <div className="num mt-1.5 text-lg font-semibold text-mist-100">{card.value}</div>
            <div className="text-[9.5px] text-mist-500">{card.sub}</div>
          </div>
        ))}
      </div>

      <div className="grid gap-5 xl:grid-cols-2">
        <section className="panel p-4">
          <SectionHeader title="Getting started" subtitle="From empty database to a readable forecast" />
          <ol className="mt-3 space-y-3">
            {[
              {
                title: "Create an account and add tickers",
                body: "Register locally, then use Add ticker. Each symbol starts an onboarding job that seeds bars, fundamentals, news, signals, and a first prediction.",
              },
              {
                title: "Watch onboarding progress",
                body: "The sync ring on a ticker card tracks stages: bars -> fundamentals -> news -> signals -> prediction. Forecasts appear once the prediction stage completes.",
              },
              {
                title: "Read the ticker page",
                body: "The left side is price and technical context. The right rail is the forecast ensemble, model blend, drivers, and evaluation metrics.",
              },
              {
                title: "Train better models",
                body: "Open Models -> Train ensemble. A fast run refreshes the core universe; standard and deep runs use more symbols, epochs, and sequence depth.",
              },
            ].map((step, index) => (
              <li key={step.title} className="flex gap-3">
                <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-lg border border-mint-400/20 bg-mint-400/10 text-[10px] font-semibold text-mint-300">
                  {index + 1}
                </span>
                <div>
                  <div className="text-[11.5px] font-semibold text-mist-200">{step.title}</div>
                  <p className="mt-0.5 text-[10.5px] leading-relaxed text-mist-500">{step.body}</p>
                </div>
              </li>
            ))}
          </ol>
          <Link
            to="/models"
            className="mt-4 inline-flex items-center gap-1.5 text-[10.5px] font-semibold text-mint-300 transition hover:text-mint-200"
          >
            Go to Models <ArrowUpRight className="h-3 w-3" />
          </Link>
        </section>

        <section className="panel p-4">
          <SectionHeader title="Reading a forecast" subtitle="What each number means" />
          <div className="mt-3 space-y-3">
            <div className="rounded-lg border border-white/[0.06] bg-white/[0.015] p-3">
              <div className="text-[10.5px] font-semibold text-mist-200">Headline return and target</div>
              <p className="mt-0.5 text-[10.5px] leading-relaxed text-mist-500">
                Expected return is the ensemble's average predicted move over the selected horizon.
                Target price applies that move to the latest close.
              </p>
            </div>
            <div className="rounded-lg border border-white/[0.06] bg-white/[0.015] p-3">
              <div className="text-[10.5px] font-semibold text-mist-200">80% likely range</div>
              <p className="mt-0.5 text-[10.5px] leading-relaxed text-mist-500">
                The band between the 10th and 90th percentile estimates, scaled from validation error
                and recent volatility. A positive point forecast with a range that crosses zero is not
                a high-conviction signal.
              </p>
            </div>
            <div className="rounded-lg border border-white/[0.06] bg-white/[0.015] p-3">
              <div className="text-[10.5px] font-semibold text-mist-200">Validation vs holdout IC</div>
              <p className="mt-0.5 text-[10.5px] leading-relaxed text-mist-500">
                IC is the rank correlation between predictions and realized returns. Validation IC is
                used to choose the blend; holdout IC is a cleaner out-of-sample check. Hit rate is the
                share of forecasts with the correct sign.
              </p>
            </div>
            <div className="rounded-lg border border-amber-400/20 bg-amber-400/[0.05] p-3">
              <div className="flex items-center gap-1.5 text-[10.5px] font-semibold text-amber-300">
                <AlertTriangle className="h-3 w-3" /> Baseline badge
              </div>
              <p className="mt-0.5 text-[10.5px] leading-relaxed text-amber-200/70">
                The screen is falling back to a volatility/trend baseline because that horizon has no
                trained model. The numbers are still directional context, but not an ensemble output.
              </p>
            </div>
          </div>
        </section>
      </div>

      <section className="panel p-4">
        <SectionHeader
          title="Horizons and model stack"
          subtitle="Six estimators, one selected blend per horizon"
        />
        <div className="mt-3 grid gap-2 md:grid-cols-3">
          {HORIZONS.map((horizon) => (
            <div key={horizon.label} className="rounded-lg border border-white/[0.06] bg-white/[0.015] px-3 py-2.5">
              <div className="text-[11px] font-semibold text-mist-200">{horizon.label}</div>
              <p className="mt-0.5 text-[10px] leading-relaxed text-mist-500">{horizon.detail}</p>
            </div>
          ))}
        </div>
        <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {MODELS.map((model) => (
            <div key={model.name} className="rounded-lg border border-white/[0.06] bg-white/[0.01] p-3">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold text-mist-200">{model.name}</span>
                <span className="chip px-1.5 py-0 text-[8.5px] uppercase">{model.kind}</span>
              </div>
              <p className="mt-1 text-[10px] leading-relaxed text-mist-500">{model.detail}</p>
            </div>
          ))}
        </div>
        <div className="mt-3 rounded-lg border border-sky-400/20 bg-sky-400/[0.05] px-3 py-2.5 text-[10.5px] leading-relaxed text-sky-100/80">
          <span className="font-semibold text-sky-200">Blend selection:</span> candidates include each
          single model, equal weights, IC-weighted, inverse-RMSE, NNLS, and greedy forward selection.
          The chosen blend maximizes validation IC, then minimizes validation RMSE. Weights below 1.5%
          are pruned. The Models page shows the best PyTorch architecture for each horizon.
        </div>
      </section>

      <div className="grid gap-5 xl:grid-cols-2">
        <section className="panel p-4">
          <SectionHeader title="Data and refresh behavior" subtitle="What updates, and when" />
          <div className="mt-3 space-y-2.5">
            {[
              {
                icon: Radio,
                title: "Quotes",
                body: "Dashboard index cards, watchlist rows, movers, and the ticker header subscribe to /ws/quotes. The last candle also updates from the live price while the market is open.",
              },
              {
                icon: Database,
                title: "Bars and fundamentals",
                body: "Daily bars are seeded on onboarding and refreshed on demand. Provider failures fall back to the local database and seeded symbol universe.",
              },
              {
                icon: Globe2,
                title: "News and signals",
                body: "Finnhub headlines are scored for sentiment, novelty, and keyword alerts. Signal history feeds the ML feature set.",
              },
              {
                icon: Activity,
                title: "Forecasts",
                body: "Predictions cache per symbol and horizon. A manual refresh bypasses the cache when you need a fresh inference.",
              },
            ].map((item) => (
              <div key={item.title} className="flex gap-2.5">
                <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.03] text-mist-400">
                  <item.icon className="h-3.5 w-3.5" />
                </span>
                <div>
                  <div className="text-[11px] font-semibold text-mist-200">{item.title}</div>
                  <p className="mt-0.5 text-[10.5px] leading-relaxed text-mist-500">{item.body}</p>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="panel p-4">
          <SectionHeader title="Running as a macOS service" subtitle="LaunchAgent, logs, and restarts" />
          <div className="mt-3 space-y-2">
            {[
              { command: "./scripts/service.sh install", detail: "Build the UI, install the LaunchAgent, and start both processes." },
              { command: "./scripts/service.sh status", detail: "Show launchd state plus API and worker health." },
              { command: "./scripts/service.sh restart", detail: "Restart the API and ML worker after backend changes." },
              { command: "./scripts/service.sh logs", detail: "Follow API, worker, and service logs." },
              { command: "./scripts/service.sh uninstall", detail: "Stop the service and remove the LaunchAgent." },
            ].map((item) => (
              <div key={item.command} className="rounded-lg border border-white/[0.06] bg-ink-950/50 px-3 py-2">
                <code className="font-mono text-[10.5px] text-mint-300">{item.command}</code>
                <p className="mt-0.5 text-[10px] text-mist-500">{item.detail}</p>
              </div>
            ))}
          </div>
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-white/[0.06] bg-white/[0.015] px-3 py-2 text-[10px] leading-relaxed text-mist-500">
            <Terminal className="mt-0.5 h-3.5 w-3.5 shrink-0 text-mist-400" />
            The service serves the built frontend from the API at http://127.0.0.1:8011. For live
            frontend development, keep using ./scripts/dev.sh on port 5173.
          </div>
        </section>
      </div>

      <section className="panel p-4">
        <SectionHeader title="Troubleshooting" subtitle="Common local failure modes" />
        <div className="mt-3 grid gap-2 md:grid-cols-2">
          {TROUBLESHOOTING.map((item) => (
            <div key={item.problem} className="rounded-lg border border-white/[0.06] bg-white/[0.015] p-3">
              <div className="text-[10.5px] font-semibold text-mist-200">{item.problem}</div>
              <p className="mt-0.5 text-[10px] leading-relaxed text-mist-500">{item.fix}</p>
            </div>
          ))}
        </div>
        <p className="mt-3 text-[9.5px] leading-relaxed text-mist-600">
          AlphaScope runs entirely on this machine. Market data depends on the configured Alpaca and
          Finnhub keys; missing keys degrade to seeded data rather than failing the app.
        </p>
      </section>
    </div>
  );
}
