import { useEffect, useRef, useState } from "react";

import type { WorkflowEvent } from "../api/types";

const REPLAY_WINDOW_MS = 1_000; // what arrives this soon after the first connection is the replayed history

/**
 * Every workflow event of the sandbox, live. The server replays the history first, then pushes new events.
 * EventSource reconnects by itself (the server closes each stream after 10 minutes) and sends Last-Event-ID,
 * so nothing is missed or repeated; the seq check below is only a safety net.
 *
 * historySeq: the last event of the initial replay. The page animates only what comes after it, and it decides
 * by arrival, not by the events' timestamps: a visitor's clock can be minutes off the server's.
 */
export function useEventStream(): { events: WorkflowEvent[]; connected: boolean; historySeq: number } {
  const [events, setEvents] = useState<WorkflowEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [historySeq, setHistorySeq] = useState(0);
  const replayUntil = useRef<number | null>(null);

  useEffect(() => {
    const source = new EventSource("/api/events");
    source.onopen = () => {
      setConnected(true);
      replayUntil.current ??= Date.now() + REPLAY_WINDOW_MS; // only the first connection replays the history
    };
    source.onerror = () => setConnected(false);
    source.onmessage = (message) => {
      const event = JSON.parse(message.data) as WorkflowEvent;
      if (replayUntil.current !== null && Date.now() < replayUntil.current) {
        setHistorySeq((seen) => Math.max(seen, event.seq));
      }
      setEvents((previous) => {
        const last = previous[previous.length - 1];
        return last !== undefined && event.seq <= last.seq ? previous : [...previous, event];
      });
    };
    return () => source.close();
  }, []);

  return { events, connected, historySeq };
}
