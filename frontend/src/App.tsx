import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { LoginPage } from "@/pages/LoginPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { useAuth } from "@/store/auth";

// Heavy routes lazy-loaded — not part of the initial bundle
const TickerPage   = lazy(() => import("@/pages/TickerPage").then((m) => ({ default: m.TickerPage })));
const MarketsPage  = lazy(() => import("@/pages/MarketsPage").then((m) => ({ default: m.MarketsPage })));
const NewsPage     = lazy(() => import("@/pages/NewsPage").then((m) => ({ default: m.NewsPage })));
const AlertsPage   = lazy(() => import("@/pages/AlertsPage").then((m) => ({ default: m.AlertsPage })));
const ModelsPage   = lazy(() => import("@/pages/ModelsPage").then((m) => ({ default: m.ModelsPage })));
const GuidesPage   = lazy(() => import("@/pages/GuidesPage").then((m) => ({ default: m.GuidesPage })));
const SettingsPage = lazy(() => import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));

function PageFallback() {
  return (
    <div className="flex h-48 items-center justify-center text-mist-500 text-sm">
      Loading…
    </div>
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
        {/* Dashboard is critical — eagerly loaded */}
        <Route path="/" element={<DashboardPage />} />

        {/* All other routes are code-split */}
        <Route
          path="/ticker/:symbol"
          element={
            <Suspense fallback={<PageFallback />}>
              <TickerPage />
            </Suspense>
          }
        />
        <Route
          path="/markets"
          element={
            <Suspense fallback={<PageFallback />}>
              <MarketsPage />
            </Suspense>
          }
        />
        <Route
          path="/news"
          element={
            <Suspense fallback={<PageFallback />}>
              <NewsPage />
            </Suspense>
          }
        />
        <Route
          path="/alerts"
          element={
            <Suspense fallback={<PageFallback />}>
              <AlertsPage />
            </Suspense>
          }
        />
        <Route
          path="/models"
          element={
            <Suspense fallback={<PageFallback />}>
              <ModelsPage />
            </Suspense>
          }
        />
        <Route
          path="/guides"
          element={
            <Suspense fallback={<PageFallback />}>
              <GuidesPage />
            </Suspense>
          }
        />
        <Route
          path="/settings"
          element={
            <Suspense fallback={<PageFallback />}>
              <SettingsPage />
            </Suspense>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
