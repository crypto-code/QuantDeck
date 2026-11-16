import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

interface Props {
  children: ReactNode;
  /** Short label shown in the fallback, e.g. "Options" */
  label?: string;
  /** Compact inline fallback for panels instead of the full-page card */
  compact?: boolean;
}

interface State {
  error: Error | null;
}

/**
 * Catches render errors so a single broken page/panel shows an inline card
 * instead of unmounting the whole app (React's default on uncaught errors).
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[ErrorBoundary${this.props.label ? `:${this.props.label}` : ""}]`, error, info.componentStack);
  }

  private reset = () => this.setState({ error: null });

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    if (this.props.compact) {
      return (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-rose-400/20 bg-rose-400/[0.04] px-3 py-2.5 text-[11px] text-rose-300">
          <span className="flex min-w-0 items-center gap-2">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {this.props.label ? `${this.props.label} failed to render` : "Failed to render"}: {error.message}
            </span>
          </span>
          <button onClick={this.reset} className="shrink-0 text-mist-400 hover:text-mist-100">
            Retry
          </button>
        </div>
      );
    }

    return (
      <div className="panel mx-auto mt-10 max-w-lg p-6 text-center">
        <AlertTriangle className="mx-auto h-6 w-6 text-rose-400" />
        <h2 className="mt-3 font-display text-sm font-semibold text-mist-100">
          {this.props.label ? `${this.props.label} hit an error` : "Something went wrong"}
        </h2>
        <p className="mt-1.5 break-words font-mono text-[11px] text-mist-500">{error.message}</p>
        <button onClick={this.reset} className="btn-ghost mx-auto mt-4 h-8 px-3 text-xs">
          <RotateCcw className="h-3.5 w-3.5" /> Try again
        </button>
      </div>
    );
  }
}
