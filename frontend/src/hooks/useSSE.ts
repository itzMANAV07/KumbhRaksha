/**
 * useSSE : subscribes to GET /events with exponential backoff (1s to 30s)
 * and tracks lastEventAt for stale-telemetry detection.
 */
import { useEffect, useRef, useState } from "react";
import { BASE } from "../api/client";

const SSE_URL = `${BASE}/events`;
const INITIAL_BACKOFF_MS = 1000;
const MAX_BACKOFF_MS = 30_000;

export interface SSEEvent {
  type: "init" | "tick" | "reset" | "incident";
  [key: string]: unknown;
}

export interface UseSSEResult {
  connected: boolean;
  lastEventAt: number | null;
}

export function useSSE(onMessage: (event: SSEEvent) => void): UseSSEResult {
  const onMessageRef = useRef(onMessage);

  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  const [connected, setConnected] = useState(false);
  const [lastEventAt, setLastEventAt] = useState<number | null>(null);

  useEffect(() => {
    let es: EventSource | null = null;
    let retryTimeout: ReturnType<typeof setTimeout> | undefined;
    let backoffMs = INITIAL_BACKOFF_MS;
    let cancelled = false;

    function connect() {
      if (cancelled) return;
      es = new EventSource(SSE_URL);

      es.onopen = () => {
        if (cancelled) return;
        backoffMs = INITIAL_BACKOFF_MS;
        setConnected(true);
      };

      es.onmessage = (e) => {
        if (cancelled) return;
        backoffMs = INITIAL_BACKOFF_MS;
        setLastEventAt(Date.now());
        try {
          const data = JSON.parse(e.data) as SSEEvent;
          onMessageRef.current(data);
        } catch {
          // malformed event : ignore
        }
      };

      es.onerror = () => {
        if (cancelled) return;
        setConnected(false);
        es?.close();
        const delay = backoffMs;
        backoffMs = Math.min(MAX_BACKOFF_MS, backoffMs * 2);
        retryTimeout = setTimeout(connect, delay);
      };
    }

    connect();

    return () => {
      cancelled = true;
      es?.close();
      if (retryTimeout !== undefined) {
        clearTimeout(retryTimeout);
      }
    };
  }, []);

  return { connected, lastEventAt };
}
