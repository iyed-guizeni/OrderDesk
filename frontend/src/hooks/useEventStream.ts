import { useEffect, useState } from "react";

import type { WorkflowEvent } from "../api/types";

/**
 * Every workflow event of the sandbox, live. The server replays the history first, then pushes new events.
 * EventSource reconnects by itself (the server closes each stream after 10 minutes) and sends Last-Event-ID,
 * so nothing is missed or repeated; the seq check below is only a safety net.
 */
export function useEventStream(): { events: WorkflowEvent[]; connected: boolean } {
  const [events, setEvents] = useState<WorkflowEvent[]>([]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    const source = new EventSource("/api/events");
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);
    source.onmessage = (message) => {
      const event = JSON.parse(message.data) as WorkflowEvent;
      setEvents((previous) => {
        const last = previous[previous.length - 1];
        return last !== undefined && event.seq <= last.seq ? previous : [...previous, event];
      });
    };
    return () => source.close();
  }, []);

  return { events, connected };
}
