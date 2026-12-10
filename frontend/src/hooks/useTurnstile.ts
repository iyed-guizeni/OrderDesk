// Cloudflare Turnstile in front of "Try the demo". The server checks the token (api/captcha.py); this only shows the
// widget and hands its one-time token over. No site key (local development) → no script is loaded at all.
import { useCallback, useEffect, useRef, useState } from "react";

type TurnstileApi = {
  render: (element: HTMLElement, options: Record<string, unknown>) => string;
  reset: (widgetId: string) => void;
  remove: (widgetId: string) => void;
};

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

const SCRIPT_URL = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
let loading: Promise<TurnstileApi> | null = null;

function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT_URL;
    script.async = true;
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error("the captcha did not start")));
    script.onerror = () => {
      loading = null; // allow a retry on the next mount
      reject(new Error("The captcha could not load. An ad blocker may be stopping it."));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** `token` is null until the visitor passes; after a refused attempt call `reset()` (a token works only once). */
export function useTurnstile(siteKey: string | null) {
  const box = useRef<HTMLDivElement>(null);
  const widget = useRef<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const element = box.current;
    if (!siteKey || !element) return;
    let cancelled = false;
    loadTurnstile()
      .then((turnstile) => {
        if (cancelled) return;
        widget.current = turnstile.render(element, {
          sitekey: siteKey,
          action: "create_sandbox",
          appearance: "interaction-only", // invisible unless Cloudflare needs the visitor to click
          callback: (value: string) => {
            setToken(value);
            setError(null);
          },
          "expired-callback": () => setToken(null),
          "error-callback": () => {
            setToken(null);
            setError("The captcha failed. Reload the page to try again.");
            return true; // handled: no console noise
          },
        });
      })
      .catch((caught: Error) => {
        if (!cancelled) setError(caught.message);
      });
    return () => {
      cancelled = true;
      if (widget.current && window.turnstile) window.turnstile.remove(widget.current);
      widget.current = null;
    };
  }, [siteKey]);

  const reset = useCallback(() => {
    setToken(null);
    if (widget.current && window.turnstile) window.turnstile.reset(widget.current);
  }, []);

  return { box, token, error, reset, needed: siteKey !== null };
}
