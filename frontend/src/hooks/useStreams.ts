import { useEffect, useRef, useState } from "react";
import { wsUrl } from "@/api/client";
import type { Quote } from "@/lib/types";

type QuoteMessage = { type: string; data: Quote | Quote[] | unknown };

export function useQuoteStream(symbols: string[]) {
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const key = symbols.join(",");
  const retryRef = useRef(0);

  useEffect(() => {
    if (!key) return;
    let socket: WebSocket | null = null;
    let closed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      socket = new WebSocket(wsUrl("/ws/quotes", { symbols: key }));

      socket.onopen = () => {
        retryRef.current = 0;
      };

      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data as string) as QuoteMessage;
          if (message.type === "quote") {
            const quote = message.data as Quote;
            setQuotes((prev) => ({ ...prev, [quote.symbol]: quote }));
          } else if (message.type === "quotes") {
            const list = message.data as Quote[];
            setQuotes((prev) => {
              const next = { ...prev };
              for (const quote of list) next[quote.symbol] = quote;
              return next;
            });
          }
        } catch {
          /* ignore malformed frames */
        }
      };

      socket.onclose = () => {
        if (closed) return;
        retryRef.current = Math.min(retryRef.current + 1, 6);
        timer = setTimeout(connect, 1000 * retryRef.current);
      };

      socket.onerror = () => socket?.close();
    };

    connect();

    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      socket?.close();
    };
  }, [key]);

  return quotes;
}

export function useAlertStream(onAlert: (data: unknown) => void) {
  const handler = useRef(onAlert);
  handler.current = onAlert;

  useEffect(() => {
    let socket: WebSocket | null = null;
    let closed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let retry = 0;

    const connect = () => {
      socket = new WebSocket(wsUrl("/ws/alerts"));
      socket.onopen = () => {
        retry = 0;
      };
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data as string);
          if (message.type === "alert") handler.current(message.data);
        } catch {
          /* ignore */
        }
      };
      socket.onclose = () => {
        if (closed) return;
        retry = Math.min(retry + 1, 6);
        timer = setTimeout(connect, 1500 * retry);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      socket?.close();
    };
  }, []);
}

export interface TrainingEvent {
  id: string;
  status: string;
  progress: number;
  message: string;
  preset?: string;
  device?: string;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export function useTrainingStream(jobId: string | null, onUpdate: (event: TrainingEvent) => void) {
  const handler = useRef(onUpdate);
  handler.current = onUpdate;

  useEffect(() => {
    if (!jobId) return;
    let socket: WebSocket | null = null;
    let closed = false;

    const connect = () => {
      socket = new WebSocket(wsUrl(`/ws/training/${jobId}`));
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data as string);
          if (message.type === "training") handler.current(message.data);
        } catch {
          /* ignore */
        }
      };
      socket.onclose = () => {
        if (!closed) setTimeout(connect, 2500);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      closed = true;
      socket?.close();
    };
  }, [jobId]);
}
