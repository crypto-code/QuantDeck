import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowRight, Lock, Mail, Sparkles, User } from "lucide-react";
import { toast } from "sonner";
import { Logo } from "@/components/Logo";
import { useLogin, useRegister } from "@/api/queries";
import { useAuth } from "@/store/auth";
import { cn } from "@/lib/utils";

const FEATURES = [
  "PatchTST · ModernTCN · LightGBM ensemble forecasts",
  "FinBERT-scored headlines with novelty signals",
  "30 days of context synced on every new ticker",
];

export function LoginPage() {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const login = useLogin();
  const register = useRegister();
  const setAuth = useAuth((s) => s.setAuth);
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from || "/";
  const pending = login.isPending || register.isPending;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const auth =
        mode === "login"
          ? await login.mutateAsync({ email, password })
          : await register.mutateAsync({
              email,
              password,
              display_name: displayName || email.split("@")[0],
            });
      setAuth(auth);
      toast.success(mode === "login" ? "Welcome back" : "Account created", {
        description: "Syncing your default watchlist in the background.",
      });
      navigate(from, { replace: true });
    } catch (error) {
      toast.error("Authentication failed", {
        description: error instanceof Error ? error.message : "Check your credentials.",
      });
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <div className="relative hidden overflow-hidden border-r border-white/[0.06] lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.18]"
          style={{
            backgroundImage:
              "linear-gradient(rgba(255,255,255,0.08) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.08) 1px, transparent 1px)",
            backgroundSize: "56px 56px",
            maskImage: "radial-gradient(ellipse at 40% 30%, black, transparent 75%)",
          }}
        />
        <div className="pointer-events-none absolute -left-24 top-24 h-80 w-80 rounded-full bg-mint-400/10 blur-[100px]" />
        <div className="pointer-events-none absolute bottom-10 right-0 h-72 w-72 rounded-full bg-sky-400/10 blur-[100px]" />

        <div className="relative">
          <Logo />
        </div>

        <div className="relative max-w-md">
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
          >
            <span className="chip border-mint-400/20 bg-mint-400/[0.06] text-mint-300">
              <Sparkles className="h-3 w-3" /> Local-first quant terminal
            </span>
            <h1 className="mt-5 font-display text-[42px] font-semibold leading-[1.08] tracking-tight text-mist-100">
              See the signal
              <br />
              <span className="bg-gradient-to-r from-mint-400 to-sky-400 bg-clip-text text-transparent">
                before the move.
              </span>
            </h1>
            <p className="mt-4 text-sm leading-relaxed text-mist-400">
              A private research desk: live quotes, scored news, technicals and multi-model
              forecasts - all running on your machine.
            </p>
            <ul className="mt-7 space-y-2.5">
              {FEATURES.map((feature) => (
                <li key={feature} className="flex items-center gap-2.5 text-xs text-mist-300">
                  <span className="h-1 w-1 rounded-full bg-mint-400" />
                  {feature}
                </li>
              ))}
            </ul>
          </motion.div>

          <div className="relative mt-10 h-44">
            <svg viewBox="0 0 420 160" className="h-full w-full" fill="none">
              <defs>
                <linearGradient id="hero-line" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0" stopColor="#5EF2C0" stopOpacity="0.1" />
                  <stop offset="0.6" stopColor="#5EF2C0" />
                  <stop offset="1" stopColor="#3ED1FF" />
                </linearGradient>
                <linearGradient id="hero-fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="#5EF2C0" stopOpacity="0.22" />
                  <stop offset="1" stopColor="#5EF2C0" stopOpacity="0" />
                </linearGradient>
              </defs>
              {[24, 56, 88, 120].map((y) => (
                <line key={y} x1="0" y1={y} x2="420" y2={y} stroke="rgba(255,255,255,0.05)" />
              ))}
              <motion.path
                d="M0 128 L42 120 L78 126 L112 106 L148 112 L182 88 L214 96 L248 68 L282 78 L316 52 L352 62 L388 34 L420 42"
                stroke="url(#hero-line)"
                strokeWidth="2.5"
                strokeLinecap="round"
                initial={{ pathLength: 0 }}
                animate={{ pathLength: 1 }}
                transition={{ duration: 2.4, ease: "easeInOut" }}
              />
              <motion.path
                d="M0 128 L42 120 L78 126 L112 106 L148 112 L182 88 L214 96 L248 68 L282 78 L316 52 L352 62 L388 34 L420 42 L420 160 L0 160 Z"
                fill="url(#hero-fill)"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: 1.4, duration: 1.2 }}
              />
              <motion.circle
                cx="388"
                cy="34"
                r="4"
                fill="#5EF2C0"
                initial={{ opacity: 0 }}
                animate={{ opacity: [0, 1, 0.6, 1] }}
                transition={{ delay: 2, duration: 2, repeat: Infinity }}
              />
            </svg>
            <motion.div
              className="panel absolute right-2 top-2 px-3 py-2"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 1.8 }}
            >
              <div className="text-[9px] uppercase tracking-wider text-mist-500">Ensemble · 5D</div>
              <div className="num text-sm font-semibold text-mint-400">+2.41%</div>
            </motion.div>
          </div>
        </div>

        <div className="relative text-[10px] text-mist-500">
          Data via Alpaca · Finnhub · Yahoo Finance. For research only.
        </div>
      </div>

      <div className="flex items-center justify-center px-5 py-12">
        <div className="w-full max-w-[380px]">
          <div className="mb-8 lg:hidden">
            <Logo />
          </div>

          <div className="mb-6">
            <h2 className="font-display text-2xl font-semibold tracking-tight text-mist-100">
              {mode === "login" ? "Sign in to your desk" : "Create your desk"}
            </h2>
            <p className="mt-1 text-xs text-mist-500">
              {mode === "login"
                ? "Your watchlist and models are waiting."
                : "Four starter tickers are synced automatically."}
            </p>
          </div>

          <div className="mb-6 grid grid-cols-2 gap-1 rounded-xl border border-white/[0.08] bg-white/[0.02] p-1">
            {(["login", "register"] as const).map((option) => (
              <button
                key={option}
                onClick={() => setMode(option)}
                className={cn(
                  "relative rounded-lg py-2 text-xs font-semibold transition",
                  mode === option ? "text-ink-950" : "text-mist-400 hover:text-mist-200",
                )}
              >
                {mode === option && (
                  <motion.span
                    layoutId="auth-tab"
                    className="absolute inset-0 rounded-lg bg-mint-400"
                    transition={{ type: "spring", stiffness: 400, damping: 32 }}
                  />
                )}
                <span className="relative">{option === "login" ? "Sign in" : "Register"}</span>
              </button>
            ))}
          </div>

          <form onSubmit={submit} className="space-y-4">
            {mode === "register" && (
              <div>
                <label className="label">Name</label>
                <div className="relative">
                  <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500" />
                  <input
                    value={displayName}
                    onChange={(event) => setDisplayName(event.target.value)}
                    placeholder="Ada Lovelace"
                    className="input pl-10"
                    autoComplete="name"
                  />
                </div>
              </div>
            )}
            <div>
              <label className="label">Email</label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@example.com"
                  className="input pl-10"
                  autoComplete="email"
                />
              </div>
            </div>
            <div>
              <label className="label">Password</label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500" />
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="At least 8 characters"
                  className="input pl-10"
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                />
              </div>
            </div>

            <button type="submit" disabled={pending} className="btn-primary w-full py-3">
              {pending ? (
                <span className="flex items-center gap-2">
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-ink-950/30 border-t-ink-950" />
                  {mode === "login" ? "Signing in..." : "Creating..."}
                </span>
              ) : (
                <>
                  {mode === "login" ? "Enter terminal" : "Create account"}
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </form>

          <p className="mt-6 text-center text-[10px] leading-relaxed text-mist-500">
            Everything stays on this machine. Market forecasts are probabilistic research
            signals, not financial advice.
          </p>
        </div>
      </div>
    </div>
  );
}
