import { type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";

export function SectionHeader({
  title,
  subtitle,
  action,
  className,
  info,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  className?: string;
  /** Adds an "i" explainer next to the title. */
  info?: InfoTipProps;
}) {
  return (
    <div className={cn("mb-4 flex items-end justify-between gap-3", className)}>
      <div>
        <h2 className="flex items-center gap-1.5 font-display text-[15px] font-semibold tracking-tight text-mist-100">
          {title}
          {info && <InfoTip {...info} />}
        </h2>
        {subtitle && <p className="mt-0.5 text-[11px] text-mist-500">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-dashed border-white/10 px-6 py-12 text-center",
        className,
      )}
    >
      {icon && (
        <div className="mb-3 grid h-10 w-10 place-items-center rounded-xl border border-white/10 bg-white/[0.03] text-mist-400">
          {icon}
        </div>
      )}
      <p className="text-sm font-semibold text-mist-200">{title}</p>
      {description && <p className="mt-1 max-w-sm text-xs text-mist-500">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
