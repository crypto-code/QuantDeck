import { beforeEach, describe, expect, it, vi } from "vitest";

const TOKEN_KEY = "alphascope.token";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

async function loadClient() {
  vi.resetModules();
  return import("./client");
}

describe("token refresh lock", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  it("issues a single refresh for concurrent 401s, then retries each request", async () => {
    localStorage.setItem(TOKEN_KEY, "old");
    let refreshes = 0;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/auth/refresh") {
        refreshes += 1;
        await new Promise((r) => setTimeout(r, 10));
        return jsonResponse({ access_token: "new" });
      }
      const auth = new Headers(init?.headers).get("Authorization");
      return auth === "Bearer new" ? jsonResponse({ ok: url }) : jsonResponse({ detail: "expired" }, 401);
    });
    vi.stubGlobal("fetch", fetchMock);
    const { api, getToken } = await loadClient();

    const results = await Promise.all([api.get("/api/a"), api.get("/api/b"), api.get("/api/c")]);
    expect(results).toEqual([{ ok: "/api/a" }, { ok: "/api/b" }, { ok: "/api/c" }]);
    expect(refreshes).toBe(1);
    expect(getToken()).toBe("new");
    expect(localStorage.getItem(TOKEN_KEY)).toBe("new");
  });

  it("adopts a token another window already refreshed instead of rotating the cookie again", async () => {
    localStorage.setItem(TOKEN_KEY, "old");
    const fetchMock = vi.fn(async () => jsonResponse({ access_token: "should-not-be-used" }));
    vi.stubGlobal("fetch", fetchMock);
    const { refreshToken, getToken } = await loadClient();

    localStorage.setItem(TOKEN_KEY, "from-other-window");
    await expect(refreshToken("old")).resolves.toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(getToken()).toBe("from-other-window");
  });

  it("runs the refresh inside the cross-window Web Lock when available", async () => {
    const request = vi.fn((_name: string, cb: () => Promise<boolean>) => cb());
    vi.stubGlobal("navigator", { ...navigator, locks: { request } });
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ access_token: "t2" })));
    const { refreshToken } = await loadClient();

    await expect(refreshToken(null)).resolves.toBe(true);
    expect(request).toHaveBeenCalledWith("alphascope.refresh", expect.any(Function));
  });

  it("clears the session and signals logout when refresh fails", async () => {
    localStorage.setItem(TOKEN_KEY, "old");
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url === "/api/auth/refresh" ? new Response("", { status: 401 }) : jsonResponse({ detail: "expired" }, 401),
    ));
    const { api, getToken } = await loadClient();
    const onUnauthorized = vi.fn();
    window.addEventListener("alphascope:unauthorized", onUnauthorized);

    await expect(api.get("/api/a")).rejects.toMatchObject({ status: 401 });
    expect(getToken()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    window.removeEventListener("alphascope:unauthorized", onUnauthorized);
  });
});
