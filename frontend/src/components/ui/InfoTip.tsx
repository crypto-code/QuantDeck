/**
 * Small "i" button that explains an indicator or result: what it is, how to read it, and
 * (optionally) what the current value means. Content comes from the shared glossary so the
 * same term reads the same everywhere; pass `title`/`body` for one-off explanations.
 *
 * Opens on hover, keyboard focus or tap; closes on Escape, blur or pointer leave.
 * Rendered in a portal with fixed positioning so panels with overflow never clip it.
 */
import { Info } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { GLOSSARY, type GlossaryKey } from "@/lib/glossary";
import { cn } from "@/lib/utils";

const WIDTH = 280;
const GAP = 6;
const MARGIN = 8;

export interface InfoTipProps {
  /** Glossary key; supplies title/what/read unless overridden. */
  term?: GlossaryKey;
  title?: string;
  /** Replaces the glossary "what it is" text. */
  body?: ReactNode;
  /** Interpretation of the value currently on screen, e.g. "0.031 -> weak but usable edge". */
  current?: ReactNode;
  className?: string;
  /** Icon size in px (default 12). */
  size?: number;
  label?: string;
}

export function InfoTip({ term, title, body, current, className, size = 12, label }: InfoTipProps) {
  const entry = term ? GLOSSARY[term] : undefined;
  const heading = title ?? entry?.title ?? "";
  const what = body ?? entry?.what;
  const read = entry?.read;
  const caveat = entry?.caveat;

  const id = useId();
  const btn = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; above: boolean } | null>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const place = useCallback(() => {
    const el = btn.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const left = Math.min(Math.max(MARGIN, r.right - WIDTH), vw - WIDTH - MARGIN);
    const above = r.bottom + 180 > vh && r.top > 200;
    setPos({ top: above ? r.top - GAP : r.bottom + GAP, left, above });
  }, []);

  useLayoutEffect(() => {
    if (open) place();
  }, [open, place]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setPinned(false);
        btn.current?.focus();
      }
    };
    const onScroll = () => place();
    const onDown = (e: PointerEvent) => {
      if (pinned && btn.current && !btn.current.contains(e.target as Node)) {
        setOpen(false);
        setPinned(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [open, pinned, place]);

  const show = () => {
    if (closeTimer.current) clearTimeout(closeTimer.current);
    setOpen(true);
  };
  const hide = () => {
    if (pinned) return;
    closeTimer.current = setTimeout(() => setOpen(false), 80);
  };

  if (!heading && !what) return null;

  return (
    <>
      <button
        ref={btn}
        type="button"
        aria-label={label ?? `About ${heading || "this metric"}`}
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={() => {
          setPinned(false);
          setOpen(false);
        }}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setPinned((p) => !p || !open);
          setOpen(true);
        }}
        className={cn(
          "inline-grid shrink-0 place-items-center rounded-full text-mist-500 outline-none transition hover:text-mist-200 focus-visible:text-mint-300 focus-visible:ring-2 focus-visible:ring-mint-400/40",
          className,
        )}
      >
        <Info style={{ width: size, height: size }} aria-hidden />
      </button>
      {open && pos &&
        createPortal(
          <div
            id={id}
            role="tooltip"
            onMouseEnter={show}
            onMouseLeave={hide}
            style={{
              position: "fixed",
              top: pos.top,
              left: pos.left,
              width: WIDTH,
              transform: pos.above ? "translateY(-100%)" : undefined,
              zIndex: 1000,
            }}
            className="rounded-lg border border-white/10 bg-ink-900/95 px-3 py-2.5 text-left text-[11px] font-normal normal-case leading-relaxed tracking-normal text-mist-300 shadow-xl shadow-black/40 backdrop-blur"
          >
            {heading && <div className="mb-1 text-[11.5px] font-semibold text-mist-100">{heading}</div>}
            {what && <div>{what}</div>}
            {read && (
              <div className="mt-1.5">
                <span className="font-semibold text-mist-200">How to read: </span>
                {read}
              </div>
            )}
            {current && (
              <div className="mt-1.5 rounded-md border border-white/[0.06] bg-white/[0.03] px-2 py-1 text-mist-200">
                {current}
              </div>
            )}
            {caveat && <div className="mt-1.5 text-[10.5px] text-mist-500">{caveat}</div>}
          </div>,
          document.body,
        )}
    </>
  );
}
