import { useRef, useState } from "react";
import { AlertTriangle, FileUp, Upload, X } from "lucide-react";
import { toast } from "sonner";
import { useImportAlpaca, useImportCsv } from "@/api/queries";
import { ApiError } from "@/api/client";
import { fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ImportResult } from "@/lib/types";
import { errorMessage } from "./PortfolioSwitcher";

type Tab = "csv" | "alpaca";
type LineError = { line: number; error: string };

const CSV_PLACEHOLDER = `symbol,shares,cost_basis,notes
AAPL,10,185.20,core
MSFT,5,410.00,`;

/** Pull per-line errors out of a 400 {message, errors} detail, if present. */
function detailErrors(err: unknown): LineError[] {
  if (err instanceof ApiError && err.detail && typeof err.detail === "object") {
    const errs = (err.detail as { errors?: unknown }).errors;
    if (Array.isArray(errs)) {
      return errs
        .filter((e): e is LineError => e != null && typeof e === "object" && "error" in e)
        .map((e) => ({ line: Number(e.line) || 0, error: String(e.error) }));
    }
  }
  return [];
}

function friendlyError(err: unknown, tab: Tab): string {
  if (tab === "alpaca" && err instanceof ApiError && err.status === 502) {
    return `Alpaca paper account unavailable - check the API keys in settings and try again. (${errorMessage(err)})`;
  }
  return errorMessage(err);
}

function PreviewTable({ result }: { result: ImportResult }) {
  const rows = result.rows ?? [];
  const errors = result.errors ?? [];
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-[11px]">
        <span className="text-mist-300">
          <span className="num font-semibold text-mist-100">{rows.length}</span> row{rows.length === 1 ? "" : "s"} parsed
        </span>
        {errors.length > 0 && (
          <span className="text-rose-400">
            <span className="num font-semibold">{errors.length}</span> error{errors.length === 1 ? "" : "s"}
          </span>
        )}
        {result.replace && (
          <span className="chip border-amber-400/20 text-amber-300">Replaces existing positions</span>
        )}
      </div>

      {errors.length > 0 && <ErrorList errors={errors} />}

      {rows.length > 0 && (
        <div className="max-h-[220px] overflow-auto rounded-xl border border-white/[0.06]">
          <table className="w-full text-left text-[11px]">
            <thead className="sticky top-0 bg-ink-900">
              <tr className="text-[9px] uppercase tracking-[0.12em] text-mist-500">
                <th className="px-3 py-1.5 font-medium">Line</th>
                <th className="px-3 py-1.5 font-medium">Symbol</th>
                <th className="px-3 py-1.5 text-right font-medium">Shares</th>
                <th className="px-3 py-1.5 text-right font-medium">Cost basis</th>
                <th className="px-3 py-1.5 font-medium">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {rows.map((r, i) => (
                <tr key={`${r.line}-${r.symbol}-${i}`}>
                  <td className="num px-3 py-1.5 text-mist-500">{r.line}</td>
                  <td className="px-3 py-1.5 font-mono font-semibold text-mist-100">{r.symbol}</td>
                  <td className="num px-3 py-1.5 text-right text-mist-300">{r.shares ?? "-"}</td>
                  <td className="num px-3 py-1.5 text-right text-mist-300">
                    {r.cost_basis != null ? `$${fmtPrice(r.cost_basis)}` : "-"}
                  </td>
                  <td className="max-w-[160px] truncate px-3 py-1.5 text-mist-500">{r.notes || ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ErrorList({ errors }: { errors: LineError[] }) {
  return (
    <ul className="max-h-[120px] space-y-1 overflow-auto rounded-xl border border-rose-400/20 bg-rose-400/[0.05] px-3 py-2 text-[11px]">
      {errors.map((e, i) => (
        <li key={i} className="flex gap-2 text-rose-300">
          <span className="num shrink-0 text-rose-400/70">{e.line ? `Line ${e.line}` : "-"}</span>
          <span>{e.error}</span>
        </li>
      ))}
    </ul>
  );
}

export function ImportDialog({
  portfolioId,
  portfolioName,
  onClose,
}: {
  portfolioId: number | null;
  portfolioName?: string | null;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<Tab>("csv");
  const [csv, setCsv] = useState("");
  const [replace, setReplace] = useState(false);
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [failure, setFailure] = useState<{ message: string; errors: LineError[] } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const importCsv = useImportCsv();
  const importAlpaca = useImportAlpaca();
  const pending = importCsv.isPending || importAlpaca.isPending;

  const resetPreview = () => {
    setPreview(null);
    setFailure(null);
  };

  const switchTab = (t: Tab) => {
    setTab(t);
    resetPreview();
  };

  const onFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      setCsv(text);
      resetPreview();
      toast.message(`Loaded ${file.name}`);
    } catch {
      toast.error("Could not read file");
    }
  };

  const run = (dryRun: boolean) => {
    setFailure(null);
    const pid = portfolioId ?? undefined;
    const handlers = {
      onSuccess: (res: ImportResult) => {
        if (dryRun) {
          setPreview(res);
          return;
        }
        const n = res?.count ?? res?.rows?.length ?? 0;
        toast.success(`Imported ${n} position${n === 1 ? "" : "s"}`, {
          description: `${tab === "csv" ? "CSV" : "Alpaca paper"} -> ${portfolioName ?? "portfolio"}${res?.replace ? " (replaced existing)" : ""}`,
        });
        onClose();
      },
      onError: (err: Error) => {
        const message = friendlyError(err, tab);
        setFailure({ message, errors: detailErrors(err) });
        if (!dryRun) toast.error("Import failed", { description: message });
      },
    };
    if (tab === "csv") {
      importCsv.mutate({ csv, portfolio_id: pid, replace, dry_run: dryRun }, handlers);
    } else {
      importAlpaca.mutate({ portfolio_id: pid, replace, dry_run: dryRun }, handlers);
    }
  };

  const canPreview = !pending && (tab === "alpaca" || csv.trim().length > 0);
  const canImport =
    !pending && preview != null && (preview.errors?.length ?? 0) === 0 && (preview.rows?.length ?? 0) > 0;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/80 p-4 backdrop-blur-sm"
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div className="panel flex max-h-[90vh] w-full max-w-2xl flex-col p-5" role="dialog" aria-modal="true" aria-label="Import positions">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="font-display text-sm font-semibold text-mist-100">Import positions</h2>
            <p className="mt-0.5 text-[11px] text-mist-500">
              Into <span className="text-mist-300">{portfolioName ?? "current portfolio"}</span>
            </p>
          </div>
          <button onClick={onClose} className="text-mist-500 hover:text-mist-200" aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div role="tablist" className="mb-3 flex gap-1 border-b border-white/[0.06]">
          {(
            [
              ["csv", "CSV"],
              ["alpaca", "Alpaca paper"],
            ] as const
          ).map(([t, label]) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => switchTab(t)}
              className={cn(
                "-mb-px border-b-2 px-3 py-1.5 text-xs font-semibold transition",
                tab === t
                  ? "border-mint-400 text-mist-100"
                  : "border-transparent text-mist-500 hover:text-mist-300",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
          {tab === "csv" ? (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-[10px] font-semibold uppercase tracking-wider text-mist-500" htmlFor="csv-input">
                  Paste CSV (symbol, shares, cost_basis, notes)
                </label>
                <button type="button" onClick={() => fileRef.current?.click()} className="btn-ghost h-7 px-2.5 py-0 text-[11px]">
                  <FileUp className="h-3.5 w-3.5" /> Choose file
                </button>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".csv,text/csv,text/plain"
                  className="hidden"
                  onChange={onFile}
                />
              </div>
              <textarea
                id="csv-input"
                className="input h-36 resize-y font-mono text-[11px]"
                placeholder={CSV_PLACEHOLDER}
                value={csv}
                onChange={(e) => {
                  setCsv(e.target.value);
                  resetPreview();
                }}
                spellCheck={false}
              />
            </div>
          ) : (
            <p className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2.5 text-[11px] text-mist-400">
              Pulls current positions (quantity and average entry price) from the configured Alpaca paper-trading
              account. Preview first to review what will be imported.
            </p>
          )}

          <label className="flex cursor-pointer items-center gap-2 text-xs text-mist-300">
            <input
              type="checkbox"
              checked={replace}
              onChange={(e) => {
                setReplace(e.target.checked);
                resetPreview();
              }}
              className="accent-mint-400"
            />
            Replace existing positions
          </label>

          {failure && (
            <div className="space-y-2">
              <div className="flex items-start gap-2 rounded-xl border border-rose-400/20 bg-rose-400/[0.06] px-3 py-2 text-[11px] text-rose-300">
                <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" />
                <span>{failure.message}</span>
              </div>
              {failure.errors.length > 0 && <ErrorList errors={failure.errors} />}
            </div>
          )}

          {preview && <PreviewTable result={preview} />}
        </div>

        <div className="mt-4 flex items-center justify-end gap-2 border-t border-white/[0.06] pt-3">
          <button onClick={onClose} className="btn-ghost h-8 px-3 py-0 text-xs">
            Cancel
          </button>
          <button onClick={() => run(true)} disabled={!canPreview} className="btn-ghost h-8 px-3 py-0 text-xs">
            {pending && !preview ? "Loading..." : "Preview"}
          </button>
          <button
            onClick={() => run(false)}
            disabled={!canImport}
            className="btn-primary h-8 px-3 py-0 text-xs"
            title={preview ? undefined : "Preview first"}
          >
            <Upload className="h-3.5 w-3.5" />
            {pending && preview ? "Importing..." : `Import${preview ? ` ${preview.rows?.length ?? 0}` : ""}`}
          </button>
        </div>
      </div>
    </div>
  );
}
