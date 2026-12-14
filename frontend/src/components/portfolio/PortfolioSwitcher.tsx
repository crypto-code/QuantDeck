import { useEffect, useState } from "react";
import { Check, Edit2, Plus, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import {
  useCreatePortfolio,
  useDeletePortfolio,
  usePortfolios,
  useRenamePortfolio,
} from "@/api/queries";
import { ApiError } from "@/api/client";
import type { PortfolioInfo } from "@/lib/types";

const STORAGE_KEY = "alphascope.portfolioId";

function readStored(): number | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const n = raw != null ? Number(raw) : NaN;
    return Number.isFinite(n) ? n : null;
  } catch {
    return null;
  }
}

function writeStored(id: number | null) {
  try {
    if (id == null) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, String(id));
  } catch {
    /* storage unavailable */
  }
}

/** Human-readable message from an ApiError / Error (handles {message} and {detail} shapes). */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const d = err.detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object") {
      const o = d as Record<string, unknown>;
      if (typeof o.message === "string") return o.message;
      if (typeof o.detail === "string") return o.detail;
    }
    return err.message;
  }
  if (err instanceof Error) return err.message;
  return "Unknown error";
}

/**
 * Selected portfolio, persisted in localStorage. Falls back to the first portfolio when the
 * stored one no longer exists. While the list loads, the stored id (or undefined -> server default) is used.
 */
export function useSelectedPortfolio() {
  const { data, isLoading } = usePortfolios();
  const [stored, setStored] = useState<number | null>(() => readStored());
  const portfolios: PortfolioInfo[] = data?.portfolios ?? [];

  let selectedId: number | null = stored;
  if (data) {
    const exists = stored != null && portfolios.some((p) => p.id === stored);
    selectedId = exists ? stored : (portfolios[0]?.id ?? null);
  }

  useEffect(() => {
    if (data && selectedId !== stored) {
      setStored(selectedId);
      writeStored(selectedId);
    }
  }, [data, selectedId, stored]);

  const select = (id: number | null) => {
    setStored(id);
    writeStored(id);
  };

  const selected = portfolios.find((p) => p.id === selectedId) ?? null;
  return { portfolios, selectedId, selected, select, isLoading };
}

type Mode = "idle" | "create" | "rename" | "delete";

export function PortfolioSwitcher({
  portfolios,
  selectedId,
  onSelect,
  isLoading,
}: {
  portfolios: PortfolioInfo[];
  selectedId: number | null;
  onSelect: (id: number | null) => void;
  isLoading?: boolean;
}) {
  const [mode, setMode] = useState<Mode>("idle");
  const [name, setName] = useState("");
  const create = useCreatePortfolio();
  const rename = useRenamePortfolio();
  const del = useDeletePortfolio();

  const selected = portfolios.find((p) => p.id === selectedId) ?? null;

  // Reset inline editors when the selection changes.
  useEffect(() => {
    setMode("idle");
  }, [selectedId]);

  const start = (m: Mode) => {
    setName(m === "rename" ? (selected?.name ?? "") : "");
    setMode(m);
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    if (mode === "create") {
      create.mutate(trimmed, {
        onSuccess: (p) => {
          toast.success(`Portfolio "${p?.name ?? trimmed}" created`);
          if (p?.id != null) onSelect(p.id);
          setMode("idle");
        },
        onError: (err) => toast.error("Create failed", { description: errorMessage(err) }),
      });
    } else if (mode === "rename" && selected) {
      rename.mutate(
        { id: selected.id, name: trimmed },
        {
          onSuccess: () => {
            toast.success(`Renamed to "${trimmed}"`);
            setMode("idle");
          },
          onError: (err) => toast.error("Rename failed", { description: errorMessage(err) }),
        },
      );
    }
  };

  const confirmDelete = () => {
    if (!selected) return;
    const target = selected;
    del.mutate(target.id, {
      onSuccess: () => {
        toast.success(`Portfolio "${target.name}" deleted`);
        const next = portfolios.find((p) => p.id !== target.id);
        onSelect(next?.id ?? null);
        setMode("idle");
      },
      onError: (err) => {
        toast.error("Delete failed", { description: errorMessage(err) });
        setMode("idle");
      },
    });
  };

  const busy = create.isPending || rename.isPending || del.isPending;

  return (
    <div className="panel flex flex-wrap items-center gap-2 px-3 py-2.5">
      <span className="text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">
        Portfolio
      </span>

      {mode === "create" || mode === "rename" ? (
        <form onSubmit={submit} className="flex flex-1 flex-wrap items-center gap-2">
          <input
            autoFocus
            className="input h-8 max-w-[260px] py-1 text-xs"
            placeholder={mode === "create" ? "New portfolio name" : "Portfolio name"}
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setMode("idle");
            }}
          />
          <button
            type="submit"
            disabled={busy || !name.trim()}
            className="btn-primary h-8 px-3 py-0 text-xs"
          >
            <Check className="h-3.5 w-3.5" />
            {mode === "create" ? "Create" : "Save"}
          </button>
          <button type="button" onClick={() => setMode("idle")} className="btn-ghost h-8 px-3 py-0 text-xs">
            Cancel
          </button>
        </form>
      ) : mode === "delete" ? (
        <div className="flex flex-1 flex-wrap items-center gap-2 text-xs">
          <span className="text-mist-300">
            Delete <span className="font-semibold text-mist-100">{selected?.name ?? "portfolio"}</span>
            {selected?.positions ? ` and its ${selected.positions} position${selected.positions === 1 ? "" : "s"}` : ""}?
          </span>
          <button
            onClick={confirmDelete}
            disabled={busy}
            className="btn h-8 border border-rose-400/30 bg-rose-400/10 px-3 py-0 text-xs text-rose-300 hover:bg-rose-400/20"
          >
            <Trash2 className="h-3.5 w-3.5" /> Delete
          </button>
          <button onClick={() => setMode("idle")} className="btn-ghost h-8 px-3 py-0 text-xs">
            Cancel
          </button>
        </div>
      ) : (
        <>
          <select
            aria-label="Select portfolio"
            className="input h-8 w-auto min-w-[180px] max-w-[280px] py-1 text-xs"
            value={selectedId ?? ""}
            disabled={isLoading || portfolios.length === 0}
            onChange={(e) => onSelect(e.target.value ? Number(e.target.value) : null)}
          >
            {portfolios.length === 0 && <option value="">{isLoading ? "Loading..." : "Default"}</option>}
            {portfolios.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.positions ?? 0})
              </option>
            ))}
          </select>
          <div className="flex items-center gap-1">
            <button onClick={() => start("create")} className="btn-ghost h-8 px-2.5 py-0 text-xs" title="New portfolio">
              <Plus className="h-3.5 w-3.5" /> New
            </button>
            <button
              onClick={() => start("rename")}
              disabled={!selected}
              className="btn-ghost h-8 px-2.5 py-0 text-xs"
              title="Rename portfolio"
            >
              <Edit2 className="h-3 w-3" /> Rename
            </button>
            <button
              onClick={() => start("delete")}
              disabled={!selected || portfolios.length <= 1}
              className="btn-ghost h-8 px-2.5 py-0 text-xs hover:border-rose-400/30 hover:text-rose-300"
              title={portfolios.length <= 1 ? "Cannot delete your only portfolio" : "Delete portfolio"}
            >
              <X className="h-3.5 w-3.5" /> Delete
            </button>
          </div>
        </>
      )}
    </div>
  );
}
