import { useEffect, useState } from "react";
import { ExternalLink, FileText, Loader2, Search, X } from "lucide-react";
import { useFilings, useFilingSearch, useFilingSummary } from "@/api/queries";
import { ApiError } from "@/api/client";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtDate } from "@/lib/format";
import { cn } from "@/lib/utils";

const FORM_FILTERS = ["All", "10-K", "10-Q", "8-K"] as const;
type FormFilter = (typeof FORM_FILTERS)[number];

const FORM_COLORS: Record<string, string> = {
  "10-K": "border-sky-400/30 bg-sky-400/10 text-sky-300",
  "10-Q": "border-amber-400/30 bg-amber-400/10 text-amber-400",
  "8-K":  "border-mint-400/30 bg-mint-400/10 text-mint-300",
};

function formColor(form: string) {
  return FORM_COLORS[form] ?? FORM_COLORS[form.split("/")[0]] ?? "border-white/[0.08] bg-white/[0.03] text-mist-400";
}

type SummaryTarget = { url: string; title: string; form: string; filed: string | null };

function FormBadge({ form }: { form: string }) {
  return (
    <span
      className={cn(
        "mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[8.5px] font-semibold uppercase",
        formColor(form),
      )}
    >
      {form}
    </span>
  );
}

function RowActions({ url, onSummarize }: { url: string; onSummarize: () => void }) {
  return (
    <div className="flex shrink-0 items-center gap-2">
      <button
        type="button"
        onClick={onSummarize}
        className="inline-flex items-center gap-1 rounded-md border border-white/[0.07] px-2 py-0.5 text-[9.5px] font-semibold text-mist-400 transition hover:border-sky-400/30 hover:text-sky-300"
        title="Extractive summary: key sentences taken verbatim from the filing"
      >
        <FileText className="h-3 w-3" aria-hidden />
        Summarize
      </button>
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        className="text-mist-500 transition hover:text-sky-400"
        title="Open on SEC EDGAR"
        aria-label="Open on SEC EDGAR"
      >
        <ExternalLink className="h-3.5 w-3.5" />
      </a>
    </div>
  );
}

// -- Summary drawer -----------------------------------------------------------

function summaryErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 400) return "This URL isn't allowed for summarization (only SEC EDGAR documents are supported).";
    if (error.status === 502) return "Couldn't fetch the filing from SEC EDGAR. It may be too large or temporarily unavailable - try again shortly.";
    return error.message;
  }
  return error instanceof Error ? error.message : "Summary failed.";
}

function SummaryDrawer({ target, onClose }: { target: SummaryTarget; onClose: () => void }) {
  const { data, isLoading, isError, error, refetch, isFetching } = useFilingSummary(target.url);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink-950/70 backdrop-blur-sm" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Filing summary"
        className="panel flex h-full w-full max-w-xl flex-col rounded-none border-y-0 border-r-0 p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <FormBadge form={target.form} />
              {target.filed && <span className="text-[10px] text-mist-500">Filed {fmtDate(target.filed, { year: "numeric" })}</span>}
            </div>
            <h2 className="mt-1.5 font-display text-sm font-semibold text-mist-100">{target.title}</h2>
          </div>
          <button onClick={onClose} className="text-mist-500 hover:text-mist-200" aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mb-3 rounded-md border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-[10px] text-mist-400">
          Extractive summary - every sentence below is quoted verbatim from the filing; nothing is paraphrased or
          generated. Context may be missing, so check the source.
        </p>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {isLoading ? (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-[11px] text-mist-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
                Fetching and reading the filing - large documents can take ~10 seconds...
              </div>
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : isError ? (
            <div className="rounded-md border border-rose-400/20 bg-rose-400/[0.06] px-3 py-3 text-[11px] text-rose-400">
              <p>{summaryErrorMessage(error)}</p>
              {!(error instanceof ApiError && error.status === 400) && (
                <button
                  type="button"
                  onClick={() => refetch()}
                  disabled={isFetching}
                  className="mt-2 rounded-md border border-rose-400/30 px-2 py-0.5 text-[10px] font-semibold hover:bg-rose-400/10 disabled:opacity-50"
                >
                  {isFetching ? "Retrying..." : "Retry"}
                </button>
              )}
            </div>
          ) : data && data.sentences.length > 0 ? (
            <ol className="space-y-2.5">
              {data.sentences.map((s, i) => (
                <li key={i} className="flex gap-2.5 text-[12px] leading-relaxed text-mist-200">
                  <span className="num mt-0.5 shrink-0 text-[10px] text-mist-600">{i + 1}</span>
                  <blockquote className="border-l border-white/[0.08] pl-2.5">{s}</blockquote>
                </li>
              ))}
            </ol>
          ) : (
            <p className="py-8 text-center text-xs text-mist-500">No summary sentences could be extracted.</p>
          )}
        </div>

        <div className="mt-3 flex items-center gap-3 border-t border-white/[0.05] pt-3 text-[10px] text-mist-500">
          {data && (
            <span className="num">
              {data.word_count.toLocaleString()} words in source{data.cached ? " · cached" : ""}
            </span>
          )}
          <a
            href={target.url}
            target="_blank"
            rel="noopener noreferrer"
            className="ml-auto inline-flex items-center gap-1 font-semibold text-sky-400 hover:text-sky-300"
          >
            Open source filing <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </aside>
    </div>
  );
}

// -- Panel --------------------------------------------------------------------

export function FilingsPanel({ symbol }: { symbol: string }) {
  const [filter, setFilter] = useState<FormFilter>("All");
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [allCompanies, setAllCompanies] = useState(false);
  const [summary, setSummary] = useState<SummaryTarget | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 400);
    return () => clearTimeout(t);
  }, [query]);

  const form = filter === "All" ? undefined : filter;
  const searching = debounced.length >= 2;

  const filingsQ = useFilings(symbol, form);
  const searchQ = useFilingSearch({
    q: searching ? debounced : "",
    forms: form,
    symbol: allCompanies ? undefined : symbol,
  });

  const filings = filingsQ.data?.filings ?? [];
  const hits = searchQ.data?.hits ?? [];

  const count = searching
    ? searchQ.data
      ? `${hits.length}${searchQ.data.total > hits.length ? ` of ${searchQ.data.total.toLocaleString()}` : ""} hits`
      : ""
    : `${filings.length} filings`;

  return (
    <div>
      {/* Search row */}
      <div className="mb-2 flex flex-wrap items-center gap-2 px-1">
        <label className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-mist-500" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={allCompanies ? "Full-text search all EDGAR filings..." : `Full-text search ${symbol} filings...`}
            className="input h-7 w-full py-0 pl-7 text-[11px]"
            aria-label="Full-text search filings"
          />
        </label>
        <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5" role="group" aria-label="Search scope">
          {[
            { all: false, label: symbol },
            { all: true, label: "All companies" },
          ].map(({ all, label }) => (
            <button
              key={label}
              type="button"
              onClick={() => setAllCompanies(all)}
              aria-pressed={allCompanies === all}
              className={cn(
                "rounded-md px-2.5 py-1 text-[10px] font-semibold transition",
                allCompanies === all ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Filter row */}
      <div className="mb-3 flex items-center gap-1 px-1">
        <span className="mr-1 text-[10px] text-mist-500">Form:</span>
        {FORM_FILTERS.map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            aria-pressed={filter === f}
            className={cn(
              "rounded-md px-2.5 py-1 text-[10px] font-semibold transition",
              filter === f
                ? "bg-white/[0.08] text-mist-100"
                : "text-mist-500 hover:text-mist-300",
            )}
          >
            {f}
          </button>
        ))}
        {searching && (
          <button
            type="button"
            onClick={() => setQuery("")}
            className="ml-2 text-[9.5px] text-mist-500 underline-offset-2 hover:text-mist-300 hover:underline"
          >
            Clear search
          </button>
        )}
        <span className="ml-auto text-[9.5px] text-mist-600">{count}</span>
      </div>

      {searching ? (
        searchQ.isLoading ? (
          <div className="space-y-2 p-1">
            {[...Array(5)].map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : searchQ.isError || searchQ.data?.error ? (
          <p className="py-8 text-center text-xs text-rose-400">
            Search failed: {searchQ.data?.error ?? (searchQ.error instanceof Error ? searchQ.error.message : "unknown error")}
          </p>
        ) : hits.length === 0 ? (
          <p className="py-8 text-center text-xs text-mist-500">
            No filings match "{debounced}"{allCompanies ? "" : ` for ${symbol}`}.
            {!allCompanies && (
              <button type="button" onClick={() => setAllCompanies(true)} className="ml-1 text-sky-400 hover:underline">
                Search all companies
              </button>
            )}
          </p>
        ) : (
          <div className={cn("divide-y divide-white/[0.04] transition-opacity", searchQ.isFetching && "opacity-60")}>
            {hits.map((hit, i) => {
              const title = hit.description || hit.file_type || `${hit.form} filing`;
              return (
                <div key={`${hit.url}-${i}`} className="flex items-start gap-3 px-1 py-2.5 transition hover:bg-white/[0.02]">
                  <FormBadge form={hit.form} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[11.5px] text-mist-200">{title}</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[9px] text-mist-500">
                      {hit.company && <span className="truncate text-mist-400">{hit.company}</span>}
                      {hit.company && hit.filed && <span>·</span>}
                      {hit.filed && <span>Filed {fmtDate(hit.filed, { year: "numeric" })}</span>}
                      {hit.period_ending && (
                        <>
                          <span>·</span>
                          <span>Period {fmtDate(hit.period_ending, { year: "numeric" })}</span>
                        </>
                      )}
                    </div>
                    {hit.snippet && (
                      <p className="mt-1 line-clamp-2 text-[10px] text-mist-500">{hit.snippet}</p>
                    )}
                  </div>
                  <RowActions
                    url={hit.url}
                    onSummarize={() =>
                      setSummary({
                        url: hit.url,
                        title: hit.company ? `${hit.company} - ${title}` : title,
                        form: hit.form,
                        filed: hit.filed,
                      })
                    }
                  />
                </div>
              );
            })}
          </div>
        )
      ) : filingsQ.isLoading ? (
        <div className="space-y-2 p-1">
          {[...Array(6)].map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : filings.length === 0 ? (
        <p className="py-8 text-center text-xs text-mist-500">No filings found.</p>
      ) : (
        <div className="divide-y divide-white/[0.04]">
          {filings.map((filing, i) => (
            <div
              key={filing.accessionNumber || i}
              className="flex items-start gap-3 py-2.5 px-1 transition hover:bg-white/[0.02]"
            >
              <FormBadge form={filing.form} />

              {/* Description + date */}
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11.5px] text-mist-200">
                  {filing.description || `${filing.form} filing`}
                </div>
                <div className="mt-0.5 flex items-center gap-2 text-[9px] text-mist-500">
                  <span>Filed {fmtDate(filing.filingDate)}</span>
                  {filing.reportDate && filing.reportDate !== filing.filingDate && (
                    <>
                      <span>·</span>
                      <span>Report {fmtDate(filing.reportDate)}</span>
                    </>
                  )}
                </div>
              </div>

              {filing.url && (
                <RowActions
                  url={filing.url}
                  onSummarize={() =>
                    setSummary({
                      url: filing.url,
                      title: `${symbol} - ${filing.description || `${filing.form} filing`}`,
                      form: filing.form,
                      filed: filing.filingDate,
                    })
                  }
                />
              )}
            </div>
          ))}
        </div>
      )}

      {summary && <SummaryDrawer target={summary} onClose={() => setSummary(null)} />}
    </div>
  );
}
