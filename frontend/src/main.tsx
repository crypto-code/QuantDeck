import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "sonner";
import App from "./App";
import "./index.css";
import { useAuth } from "@/store/auth";
import { Logo } from "@/components/Logo";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 10_000,
    },
  },
});

window.addEventListener("alphascope:unauthorized", () => {
  useAuth.getState().clear();
});

function Splash() {
  return (
    <div className="grid min-h-screen place-items-center">
      <div className="flex flex-col items-center gap-6">
        <div className="relative">
          <span className="absolute -inset-6 rounded-full border border-mint-400/10 [animation:pulse-ring_2.4s_infinite]" />
          <Logo />
        </div>
        <div className="flex gap-1.5">
          {[0, 1, 2].map((dot) => (
            <span
              key={dot}
              className="h-1.5 w-1.5 animate-pulse rounded-full bg-mint-400/70"
              style={{ animationDelay: `${dot * 200}ms` }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

function Root() {
  const status = useAuth((s) => s.status);
  const bootstrap = useAuth((s) => s.bootstrap);

  useEffect(() => {
    bootstrap();
  }, [bootstrap]);

  if (status === "booting") return <Splash />;
  return <App />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Root />
        <Toaster
          theme="dark"
          position="bottom-right"
          toastOptions={{
            style: {
              background: "#0E141D",
              border: "1px solid rgba(255,255,255,0.08)",
              color: "#E6EDF7",
            },
          }}
        />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
