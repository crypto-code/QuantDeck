import { type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { LoginPage } from "@/pages/LoginPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { TickerPage } from "@/pages/TickerPage";
import { MarketsPage } from "@/pages/MarketsPage";
import { NewsPage } from "@/pages/NewsPage";
import { AlertsPage } from "@/pages/AlertsPage";
import { ModelsPage } from "@/pages/ModelsPage";
import { GuidesPage } from "@/pages/GuidesPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { useAuth } from "@/store/auth";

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
        <Route path="/" element={<DashboardPage />} />
        <Route path="/ticker/:symbol" element={<TickerPage />} />
        <Route path="/markets" element={<MarketsPage />} />
        <Route path="/news" element={<NewsPage />} />
        <Route path="/alerts" element={<AlertsPage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/guides" element={<GuidesPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
