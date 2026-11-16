import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/components/layout/Sidebar", () => ({
  Sidebar: () => <nav data-testid="sidebar" />,
  MobileNav: () => <nav data-testid="mobile-nav" />,
}));
vi.mock("@/components/layout/Topbar", () => ({ Topbar: () => <header data-testid="topbar" /> }));
vi.mock("@/components/AddTickerDialog", () => ({ AddTickerDialog: () => null }));
vi.mock("@/hooks/useStreams", () => ({ useAlertStream: () => undefined }));

import { AppShell } from "./AppShell";

function renderAt(url: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/ticker/:symbol" element={<div>ticker body</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("AppShell", () => {
  it("renders chromeless (no sidebar/topbar) for detached ?window=1 windows", () => {
    renderAt("/ticker/AAPL?window=1");
    expect(screen.getByText("ticker body")).toBeInTheDocument();
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument();
    expect(screen.queryByTestId("topbar")).not.toBeInTheDocument();
  });

  it("renders the full chrome for normal navigation", () => {
    renderAt("/ticker/AAPL");
    expect(screen.getByText("ticker body")).toBeInTheDocument();
    expect(screen.getByTestId("sidebar")).toBeInTheDocument();
    expect(screen.getByTestId("topbar")).toBeInTheDocument();
  });
});
