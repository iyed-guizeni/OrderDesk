import { Suspense, lazy, useEffect, useState } from "react";

import { ApiError, api } from "./api/client";
import type { PublicConfig, Sandbox } from "./api/types";

// Two chunks: the home page carries the animation libraries (GSAP, Motion), the workspace never loads them.
const Landing = lazy(() => import("./components/Landing").then((module) => ({ default: module.Landing })));
const Workspace = lazy(() => import("./components/Workspace").then((module) => ({ default: module.Workspace })));

type Session =
  | { state: "loading" }
  | { state: "none" }
  | { state: "down"; message: string }
  | { state: "ready"; sandbox: Sandbox };

export function App() {
  const [session, setSession] = useState<Session>({ state: "loading" });
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [configFailed, setConfigFailed] = useState(false);

  useEffect(() => {
    api
      .config()
      .then(setConfig)
      .catch(() => setConfigFailed(true));
    api
      .sandbox()
      .then((sandbox) => setSession({ state: "ready", sandbox }))
      .catch((error) =>
        setSession(
          error instanceof ApiError && error.status === 401
            ? { state: "none" } // no sandbox for this browser yet, or it expired
            : { state: "down", message: "The demo is not reachable right now. Try again in a minute." },
        ),
      );
  }, []);

  if (session.state === "down") return <p className="loading">{session.message}</p>;
  if (configFailed) return <p className="loading">The demo is not reachable right now. Try again in a minute.</p>;
  if (session.state === "loading" || config === null) return <p className="loading">Loading…</p>;
  return (
    <Suspense fallback={<p className="loading">Loading…</p>}>
      {session.state === "none" ? (
        <Landing config={config} onReady={(sandbox) => setSession({ state: "ready", sandbox })} />
      ) : (
        <Workspace sandbox={session.sandbox} config={config} onGone={() => setSession({ state: "none" })} />
      )}
    </Suspense>
  );
}
