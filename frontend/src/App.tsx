import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { LoginPage } from "@/pages/LoginPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { useAuth } from "@/store/auth";

// Heavy routes lazy-loaded - not part of the initial bundle
const TickerPage     = lazy(() => import("@/pages/TickerPage").then((m) => ({ default: m.TickerPage })));
const MarketsPage    = lazy(() => import("@/pages/MarketsPage").then((m) => ({ default: m.MarketsPage })));
const NewsPage       = lazy(() => import("@/pages/NewsPage").then((m) => ({ default: m.NewsPage })));
const AlertsPage     = lazy(() => import("@/pages/AlertsPage").then((m) => ({ default: m.AlertsPage })));
const ModelsPage     = lazy(() => import("@/pages/ModelsPage").then((m) => ({ default: m.ModelsPage })));
const GuidesPage     = lazy(() => import("@/pages/GuidesPage").then((m) => ({ default: m.GuidesPage })));
const SettingsPage   = lazy(() => import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const PortfolioPage  = lazy(() => import("@/pages/PortfolioPage").then((m) => ({ default: m.PortfolioPage })));
const MacroPage      = lazy(() => import("@/pages/MacroPage").then((m) => ({ default: m.MacroPage })));
const CalendarPage   = lazy(() => import("@/pages/CalendarPage").then((m) => ({ default: m.CalendarPage })));
const SimulatorPage  = lazy(() => import("@/pages/SimulatorPage").then((m) => ({ default: m.SimulatorPage })));

function PageFallback() {
  return (
    <div className="flex h-48 items-center justify-center text-mist-500 text-sm">
      Loading...
    </div>
  );
}

/** Error boundary + suspense for every routed page. Keyed by path so navigating resets it. */
function Page({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary key={pathname} label="This page">
      <Suspense fallback={<PageFallback />}>{children}</Suspense>
    </ErrorBoundary>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const status = useAuth((s) => s.status);
  const location = useLocation();
  if (status !== "authed") {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}

function GuestOnly({ children }: { children: ReactNode }) {
  const status = useAuth((s) => s.status);
  if (status === "authed") return <Navigate to="/" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route
        path="/login"
        element={
          <GuestOnly>
            <LoginPage />
          </GuestOnly>
        }
      />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        {/* Dashboard is critical - eagerly loaded */}
        <Route path="/" element={<Page><DashboardPage /></Page>} />

        {/* All other routes are code-split */}
        <Route
          path="/ticker/:symbol"
          element={
            <Page><TickerPage /></Page>
          }
        />
        <Route
          path="/markets"
          element={
            <Page><MarketsPage /></Page>
          }
        />
        <Route
          path="/news"
          element={
            <Page><NewsPage /></Page>
          }
        />
        <Route
          path="/alerts"
          element={
            <Page><AlertsPage /></Page>
          }
        />
        <Route
          path="/models"
          element={
            <Page><ModelsPage /></Page>
          }
        />
        <Route
          path="/guides"
          element={
            <Page><GuidesPage /></Page>
          }
        />
        <Route
          path="/settings"
          element={
            <Page><SettingsPage /></Page>
          }
        />
        <Route
          path="/portfolio"
          element={
            <Page><PortfolioPage /></Page>
          }
        />
        <Route
          path="/macro"
          element={
            <Page><MacroPage /></Page>
          }
        />
        <Route
          path="/calendar"
          element={
            <Page><CalendarPage /></Page>
          }
        />
        <Route
          path="/simulator"
          element={
            <Page><SimulatorPage /></Page>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
