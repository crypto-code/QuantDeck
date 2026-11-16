/** Bridge to the Electron shell (desktop/src/preload.ts). Absent in a normal browser. */
export interface DesktopBridge {
  isDesktop: true;
  openTicker: (symbol: string) => Promise<boolean>;
  notify: (title: string, body: string) => Promise<void>;
  backendStatus: () => Promise<Record<string, string>>;
  version: () => Promise<string>;
}

declare global {
  interface Window {
    alphascope?: DesktopBridge;
  }
}

export const desktop: DesktopBridge | undefined = typeof window !== "undefined" ? window.alphascope : undefined;

/** True when this page is a chromeless detached window (`?window=1`). */
export function isChromeless(search: string = typeof window !== "undefined" ? window.location.search : ""): boolean {
  return new URLSearchParams(search).get("window") === "1";
}

/** Open a ticker in its own window: native window on desktop, popup in the browser. */
export function openTickerWindow(symbol: string): void {
  if (desktop) {
    void desktop.openTicker(symbol);
    return;
  }
  window.open(
    `/ticker/${encodeURIComponent(symbol)}?window=1`,
    `alphascope-${symbol}`,
    "popup,width=1100,height=760",
  );
}
