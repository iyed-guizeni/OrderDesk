import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import type { EmailSummary, Quotation } from "../api/types";

const POLL_MS = 3_000; // only while an email waits for the worker (it may not have sent an event yet)

/** The sandbox's emails and ERP quotations, refreshed after each workflow event and each action. */
export function useSandboxData(eventCount: number) {
  const [emails, setEmails] = useState<EmailSummary[]>([]);
  const [quotations, setQuotations] = useState<Quotation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const [nextEmails, nextQuotations] = await Promise.all([api.emails(), api.quotations()]);
      setEmails(nextEmails);
      setQuotations(nextQuotations);
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh, eventCount]);

  const waitingForWorker = emails.some((email) => email.job_status === "pending" || email.job_status === "running");
  useEffect(() => {
    if (!waitingForWorker) return;
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [waitingForWorker, refresh]);

  return { emails, quotations, error, refresh };
}
