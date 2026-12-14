import { useState } from "react";
import { Bookmark, Check, Save, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { useDeleteScreen, useSaveScreen, useSavedScreens } from "@/api/queries";
import { cn } from "@/lib/utils";
import type { SavedScreen, ScreenFilters } from "@/lib/types";
import { errorDetail } from "./screenerUtils";

const smallBtn =
  "inline-flex h-8 items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.02] px-2.5 text-[11px] font-semibold text-mist-300 transition hover:border-white/20 hover:text-mist-100 disabled:cursor-not-allowed disabled:opacity-40";

export function SavedScreens({
  filters,
  currentId,
  disabled,
  onLoad,
  onCurrentChange,
}: {
  /** Live (un-debounced) filters, in API units. */
  filters: ScreenFilters;
  currentId: number | null;
  disabled?: boolean;
  onLoad: (screen: SavedScreen) => void;
  onCurrentChange: (id: number | null) => void;
}) {
  const { data } = useSavedScreens();
  const save = useSaveScreen();
  const del = useDeleteScreen();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const screens = data?.screens ?? [];
  const current = screens.find((s) => s.id === currentId) ?? null;

  const submitSaveAs = () => {
    const trimmed = name.trim();
    if (!trimmed) return;
    save.mutate(
      { name: trimmed, filters },
      {
        onSuccess: (saved) => {
          toast.success(`Saved "${saved.name}"`);
          onCurrentChange(saved.id);
          setNaming(false);
          setName("");
        },
        onError: (err) => toast.error("Could not save screen", { description: errorDetail(err) }),
      },
    );
  };

  const update = () => {
    if (!current) return;
    save.mutate(
      { id: current.id, name: current.name, filters },
      {
        onSuccess: () => toast.success(`Updated "${current.name}"`),
        onError: (err) => toast.error("Could not update screen", { description: errorDetail(err) }),
      },
    );
  };

  const remove = () => {
    if (!current) return;
    if (!confirmDelete) {
      setConfirmDelete(true);
      setTimeout(() => setConfirmDelete(false), 4000);
      return;
    }
    del.mutate(current.id, {
      onSuccess: () => {
        toast.success(`Deleted "${current.name}"`);
        onCurrentChange(null);
        setConfirmDelete(false);
      },
      onError: (err) => toast.error("Could not delete screen", { description: errorDetail(err) }),
    });
  };

  if (naming) {
    return (
      <form
        className="flex items-center gap-1.5"
        onSubmit={(e) => {
          e.preventDefault();
          submitSaveAs();
        }}
      >
        <input
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && setNaming(false)}
          placeholder="Screen name"
          maxLength={80}
          className="input h-8 w-44 px-2.5 py-0 text-[11px]"
        />
        <button type="submit" disabled={!name.trim() || save.isPending} className={smallBtn} title="Save">
          <Check className="h-3.5 w-3.5" /> Save
        </button>
        <button type="button" onClick={() => setNaming(false)} className={smallBtn} title="Cancel">
          <X className="h-3.5 w-3.5" />
        </button>
      </form>
    );
  }

  return (
    <div className="flex items-center gap-1.5">
      <div className="flex h-8 items-center gap-1.5 rounded-lg border border-white/10 px-2">
        <Bookmark className="h-3 w-3 text-mist-500" />
        <select
          value={currentId ?? ""}
          disabled={disabled}
          onChange={(e) => {
            const id = e.target.value ? Number(e.target.value) : null;
            setConfirmDelete(false);
            const screen = screens.find((s) => s.id === id);
            if (screen) onLoad(screen);
            onCurrentChange(id);
          }}
          className="max-w-[160px] bg-transparent text-[11px] font-semibold text-mist-300 outline-none disabled:opacity-50"
          aria-label="Saved screens"
        >
          <option value="" className="bg-ink-900">
            {screens.length ? "Saved screens..." : "No saved screens"}
          </option>
          {screens.map((s) => (
            <option key={s.id} value={s.id} className="bg-ink-900">
              {s.name}
            </option>
          ))}
        </select>
      </div>
      <button
        onClick={() => {
          setName("");
          setNaming(true);
        }}
        className={smallBtn}
        title="Save current filters as a new screen"
      >
        <Save className="h-3.5 w-3.5" /> Save as
      </button>
      {current && (
        <>
          <button onClick={update} disabled={save.isPending} className={smallBtn} title={`Overwrite "${current.name}" with current filters`}>
            Update
          </button>
          <button
            onClick={remove}
            disabled={del.isPending}
            className={cn(smallBtn, confirmDelete && "border-rose-400/40 text-rose-400")}
            title={`Delete "${current.name}"`}
          >
            <Trash2 className="h-3.5 w-3.5" />
            {confirmDelete ? "Confirm" : null}
          </button>
        </>
      )}
    </div>
  );
}
