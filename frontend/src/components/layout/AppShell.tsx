import { useEffect } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowUpRight } from "lucide-react";
import { Sidebar, MobileNav } from "@/components/layout/Sidebar";
import { Topbar } from "@/components/layout/Topbar";
import { AddTickerDialog } from "@/components/AddTickerDialog";
import { useAlertStream } from "@/hooks/useStreams";
import { useQueryClient } from "@tanstack/react-query";
import { keys } from "@/api/queries";
import { toast } from "sonner";
import { desktop, isChromeless } from "@/lib/desktop";

export function AppShell() {
  const location = useLocation();
  const qc = useQueryClient();

  useAlertStream((data) => {
    const alert = data as { message?: string; symbol?: string; severity?: string };
    qc.invalidateQueries({ queryKey: keys.alerts });
    if (alert?.message) {
      toast(alert.message, {
        description: alert.symbol ? `${alert.symbol} · ${alert.severity ?? "alert"}` : undefined,
      });
      // Desktop shell: also raise a native notification when the window isn't focused.
      if (desktop && !document.hasFocus()) {
        void desktop.notify(alert.symbol ? `AlphaScope · ${alert.symbol}` : "AlphaScope", alert.message);
      }
    }
  });

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [location.pathname]);

  // Detached ticker windows (`?window=1`): content only, no sidebar/topbar/footer.
  if (isChromeless(location.search)) {
    return (
      <div className="min-h-screen">
        <main className="mx-auto w-full max-w-[1440px] px-4 pb-8 pt-4 md:px-6">
          <Outlet />
        </main>
        <AddTickerDialog />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 pb-24 pt-6 md:px-8 lg:pb-10">
          <motion.div
            key={location.pathname}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
          >
            <Outlet />
          </motion.div>
        </main>
        <footer className="hidden items-center justify-between px-8 pb-6 text-[10px] text-mist-500 lg:flex">
          <span>AlphaScope · local-first research terminal</span>
          <span className="flex items-center gap-3">
            <Link to="/models" className="inline-flex items-center gap-1 hover:text-mist-300">
              Model registry <ArrowUpRight className="h-3 w-3" />
            </Link>
            <span>Forecasts are research signals, not investment advice.</span>
          </span>
        </footer>
      </div>
      <MobileNav />
      <AddTickerDialog />
    </div>
  );
}
