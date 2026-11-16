import { useState } from "react";
import { Flame } from "lucide-react";
import { useOptions } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtPrice, fmtCompact, fmtDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import type { OptionContract } from "@/lib/types";

type Tab = "calls" | "puts";

const SOLVED_TITLE =
  "IV solved from the bid/ask mid-price with Black-Scholes (vendor IV missing or unusable)";
const UNUSUAL_TITLE = "Unusual: vol/OI > 1.5 or volume z>3";

function IVCell({ iv, solved }: { iv: number | null; solved?: boolean }) {
  if (iv == null || iv <= 0) return <span className="num text-mist-600">—</span>;
  const pct = (iv * 100).toFixed(1);
  const tone =
    iv > 0.6
      ? "text-rose-400"
      : iv > 0.3
        ? "text-amber-400"
        : "text-mist-300";
  return (
    <span className={cn("num", tone)} title={solved ? SOLVED_TITLE : undefined}>
      {pct}%
      {solved && (
        <sup className="ml-0.5 text-[8px] font-semibold text-mist-500" aria-label="solved from mid">
          m
        </sup>
      )}
    </span>
  );
}

function fmtGreek(v: number | null | undefined, digits: number): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

function ContractRow({
  contract,
  isAtm,
  showGreeks,
}: {
  contract: OptionContract;
  isAtm: boolean;
  showGreeks: boolean;
}) {
  return (
    <tr
      className={cn(
        "text-[11px] transition",
        contract.inTheMoney
          ? "bg-mint-400/[0.05]"
          : "hover:bg-white/[0.02]",
        isAtm && "ring-1 ring-inset ring-mint-400/30",
      )}
    >
      <td className="whitespace-nowrap px-2 py-2 font-mono font-semibold text-mist-200">
        {fmtPrice(contract.strike)}
        {isAtm && (
          <span className="ml-1.5 rounded bg-mint-400/20 px-1 text-[8px] font-semibold text-mint-300">
            ATM
          </span>
        )}
        {contract.unusual && (
          <span
            className="ml-1.5 inline-flex items-center gap-0.5 rounded border border-amber-400/30 bg-amber-400/10 px-1 align-middle font-sans text-[8px] font-semibold uppercase text-amber-400"
            title={UNUSUAL_TITLE}
          >
            <Flame className="h-2.5 w-2.5" aria-hidden />
            Unusual
          </span>
        )}
      </td>
      <td className="num px-2 py-2 text-right text-mist-300">
        {fmtPrice(contract.lastPrice)}
      </td>
      {!showGreeks && (
        <>
          <td className="num px-2 py-2 text-right text-mist-400">
            {fmtPrice(contract.bid)}
          </td>
          <td className="num px-2 py-2 text-right text-mist-400">
            {fmtPrice(contract.ask)}
          </td>
        </>
      )}
      <td className="num px-2 py-2 text-right text-mist-400">
        {fmtCompact(contract.volume)}
      </td>
      <td className="num px-2 py-2 text-right text-mist-500">
        {fmtCompact(contract.openInterest)}
      </td>
      <td className="whitespace-nowrap px-2 py-2 text-right">
        <IVCell iv={contract.impliedVolatility} solved={contract.iv_source === "solved"} />
      </td>
      {showGreeks && (
        <>
          <td className="num px-2 py-2 text-right text-mist-200">{fmtGreek(contract.delta, 3)}</td>
          <td className="num px-2 py-2 text-right text-mist-400">{fmtGreek(contract.gamma, 4)}</td>
          <td className="num px-2 py-2 text-right text-mist-400">{fmtGreek(contract.vega, 3)}</td>
          <td className="num px-2 py-2 text-right text-mist-400">{fmtGreek(contract.theta, 3)}</td>
        </>
      )}
      <td className="px-2 py-2 text-right">
        {contract.inTheMoney ? (
          <span className="rounded bg-mint-400/15 px-1.5 py-0.5 text-[8.5px] font-semibold text-mint-300">
            ITM
          </span>
        ) : (
          <span className="text-[9px] text-mist-600">OTM</span>
        )}
      </td>
    </tr>
  );
}

function fmtRatePct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(2)}%`;
}

export function OptionsPanel({ symbol }: { symbol: string }) {
  const [tab, setTab] = useState<Tab>("calls");
  const [selectedExpiry, setSelectedExpiry] = useState<string | undefined>(undefined);
  const [showGreeks, setShowGreeks] = useState(false);

  const { data, isLoading } = useOptions(symbol, selectedExpiry);

  const expiries = data?.expiries ?? [];
  const spot = data?.spot;
  const contracts = (tab === "calls" ? (data?.calls ?? []) : (data?.puts ?? [])).filter(
    (c): c is OptionContract & { strike: number } => c.strike != null,
  );

  // Find ATM strike (closest to spot)
  const atmStrike =
    spot && contracts.length > 0
      ? contracts.reduce((best, c) =>
          Math.abs(c.strike - spot) < Math.abs(best.strike - spot) ? c : best,
        ).strike
      : null;

  const sorted = [...contracts].sort((a, b) => a.strike - b.strike);
  const anySolved = sorted.some((c) => c.iv_source === "solved");
  const anyUnusual = sorted.some((c) => c.unusual);

  // Plain-language context for the tooltips: ATM implied move and put/call volume for this expiry.
  const atmContract = atmStrike != null ? sorted.find((c) => c.strike === atmStrike) : undefined;
  const atmIv = atmContract?.impliedVolatility && atmContract.impliedVolatility > 0 ? atmContract.impliedVolatility : null;
  const ivRead =
    atmIv != null
      ? `At-the-money IV ${(atmIv * 100).toFixed(1)}% implies a typical daily move of about ±${((atmIv / Math.sqrt(252)) * 100).toFixed(1)}%${
          spot ? ` (±$${fmtPrice((spot * atmIv) / Math.sqrt(252))})` : ""
        }.`
      : undefined;
  const sumVol = (rows: OptionContract[] | undefined) => (rows ?? []).reduce((acc, c) => acc + (c.volume ?? 0), 0);
  const callVol = sumVol(data?.calls);
  const putVol = sumVol(data?.puts);
  const pcRead =
    callVol > 0
      ? `Put/call volume ratio for this expiry: ${(putVol / callVol).toFixed(2)}${
          putVol / callVol > 1 ? " (more put activity: hedging or bearish positioning)." : "."
        }`
      : undefined;

  if (isLoading) {
    return (
      <div className="space-y-2 p-1">
        {[...Array(6)].map((_, i) => (
          <Skeleton key={i} className="h-9 w-full" />
        ))}
      </div>
    );
  }

  return (
    <div>
      {/* Header */}
      <div className="mb-3 flex flex-wrap items-center gap-3 px-1">
        {spot && (
          <span className="text-[11px] text-mist-400">
            Spot:{" "}
            <span className="num font-semibold text-mist-200">${fmtPrice(spot)}</span>
          </span>
        )}

        {/* Expiry selector */}
        {expiries.length > 0 && (
          <select
            value={selectedExpiry ?? expiries[0] ?? ""}
            onChange={(e) => setSelectedExpiry(e.target.value)}
            className="input h-7 py-0 text-[10.5px] font-mono"
          >
            {expiries.map((exp) => (
              <option key={exp} value={exp}>
                {exp}
              </option>
            ))}
          </select>
        )}

        {data?.as_of && (
          <span className="text-[9.5px] text-mist-500">as of {fmtDateTime(data.as_of)}{data.delayed ? " · delayed" : ""}</span>
        )}

        <InfoTip
          term="options_chain"
          className="ml-auto"
          current={ivRead || pcRead ? [ivRead, pcRead].filter(Boolean).join(" ") : undefined}
        />

        {/* Greeks toggle */}
        <button
          type="button"
          onClick={() => setShowGreeks((v) => !v)}
          aria-pressed={showGreeks}
          title="Show Black-Scholes greeks: Δ delta, Γ gamma, ν vega (per 1 vol pt), Θ theta (per calendar day)"
          className={cn(
            "rounded-md border px-2.5 py-1 text-[10px] font-semibold transition",
            showGreeks
              ? "border-sky-400/30 bg-sky-400/10 text-sky-300"
              : "border-white/[0.07] text-mist-500 hover:text-mist-300",
          )}
        >
          Greeks
        </button>

        {/* Calls / Puts tabs */}
        <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
          {(["calls", "puts"] as Tab[]).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={cn(
                "rounded-md px-3 py-1 text-[10px] font-semibold capitalize transition",
                tab === t
                  ? t === "calls"
                    ? "bg-mint-400/15 text-mint-300"
                    : "bg-rose-400/15 text-rose-400"
                  : "text-mist-500 hover:text-mist-300",
              )}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      {contracts.length === 0 ? (
        <p className="py-8 text-center text-xs text-mist-500">
          {data?.error ? `${data.error}.` : "No options data for this expiry."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[600px] text-left">
            <thead>
              <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                <th className="px-2 py-2 font-medium">Strike</th>
                <th className="px-2 py-2 font-medium text-right">Last</th>
                {!showGreeks && (
                  <>
                    <th className="px-2 py-2 font-medium text-right">Bid</th>
                    <th className="px-2 py-2 font-medium text-right">Ask</th>
                  </>
                )}
                <th className="px-2 py-2 font-medium text-right">Volume</th>
                <th className="px-2 py-2 font-medium text-right">
                  <span className="inline-flex items-center gap-1">
                    OI
                    <InfoTip term="open_interest" size={10} />
                  </span>
                </th>
                <th className="px-2 py-2 font-medium text-right">
                  <span className="inline-flex items-center gap-1">
                    IV%
                    <InfoTip term="iv" size={10} current={ivRead} />
                  </span>
                </th>
                {showGreeks && (
                  <>
                    <th className="px-2 py-2 font-medium text-right normal-case tracking-normal">
                      <span className="inline-flex items-center gap-1">
                        Δ
                        <InfoTip term="delta" size={10} />
                      </span>
                    </th>
                    <th className="px-2 py-2 font-medium text-right normal-case tracking-normal">
                      <span className="inline-flex items-center gap-1">
                        Γ
                        <InfoTip term="gamma" size={10} current="Shown per $1 move in the stock." />
                      </span>
                    </th>
                    <th className="px-2 py-2 font-medium text-right normal-case tracking-normal">
                      <span className="inline-flex items-center gap-1">
                        ν
                        <InfoTip term="vega" size={10} current="Shown in $ per 1 volatility point." />
                      </span>
                    </th>
                    <th className="px-2 py-2 font-medium text-right normal-case tracking-normal">
                      <span className="inline-flex items-center gap-1">
                        Θ
                        <InfoTip term="theta" size={10} current="Shown in $ per calendar day." />
                      </span>
                    </th>
                  </>
                )}
                <th className="px-2 py-2 font-medium text-right">
                  <span className="inline-flex items-center gap-1">
                    ITM
                    <InfoTip term="moneyness" size={10} />
                  </span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {sorted.map((contract) => (
                <ContractRow
                  key={contract.strike}
                  contract={contract}
                  isAtm={contract.strike === atmStrike}
                  showGreeks={showGreeks}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Footer: model inputs + legend */}
      {data && (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-white/[0.05] px-1 pt-2 text-[9.5px] text-mist-500">
          <span className="num">
            r = {fmtRatePct(data.rate)}
            {data.rate_source ? ` (${data.rate_source})` : ""} · q = {fmtRatePct(data.dividend_yield)} ·
            Black-Scholes{data.delayed !== false ? ", delayed" : ""}
          </span>
          {anySolved && (
            <span className="inline-flex items-center gap-1">
              <span>
                <sup className="font-semibold text-mist-400">m</sup> IV solved from mid
              </span>
              <InfoTip title="IV solved from mid" body={SOLVED_TITLE} size={10} />
            </span>
          )}
          {anyUnusual && (
            <span className="inline-flex items-center gap-1">
              <Flame className="h-3 w-3 text-amber-400" aria-hidden />
              {UNUSUAL_TITLE}
              <InfoTip term="unusual_volume" size={10} current="Flagged when volume/OI > 1.5 or volume is more than 3 standard deviations above normal." />
            </span>
          )}
        </div>
      )}
    </div>
  );
}
