import { create } from "zustand";
import { api, getToken, setToken } from "@/api/client";
import type { AuthResponse, User } from "@/lib/types";

export interface UserWithSettings extends User {
  settings?: { theme?: string; default_horizon?: number; alert_prefs?: Record<string, unknown> };
}

type Status = "booting" | "authed" | "guest";

interface AuthStore {
  user: UserWithSettings | null;
  status: Status;
  setAuth: (auth: AuthResponse) => void;
  clear: () => void;
  bootstrap: () => Promise<void>;
  reload: () => Promise<void>;
}

export const useAuth = create<AuthStore>((set) => ({
  user: null,
  status: "booting",
  setAuth: (auth) => {
    setToken(auth.access_token);
    set({ user: auth.user, status: "authed" });
  },
  clear: () => {
    setToken(null);
    set({ user: null, status: "guest" });
  },
  bootstrap: async () => {
    if (!getToken()) {
      set({ status: "guest" });
      return;
    }
    try {
      const user = await api.get<UserWithSettings>("/api/auth/me");
      set({ user, status: "authed" });
    } catch {
      setToken(null);
      set({ status: "guest" });
    }
  },
  reload: async () => {
    try {
      const user = await api.get<UserWithSettings>("/api/auth/me");
      set({ user, status: "authed" });
    } catch {
      /* keep current */
    }
  },
}));
