import { useEffect, useState } from "react";

import { ApiError, api } from "./api/client";
import type { Sandbox } from "./api/types";
import { Landing } from "./components/Landing";
import { Workspace } from "./components/Workspace";

type Session =
  | { state: "loading" }
  | { state: "none" }
  | { state: "down"; message: string }
  | { state: "ready"; sandbox: Sandbox };

export function App() {
  const [session, setSession] = useState<Session>({ state: "loading" });

  useEffect(() => {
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

  switch (session.state) {
    case "loading":
      return <p className="loading">Loading…</p>;
    case "down":
      return <p className="loading">{session.message}</p>;
    case "none":
      return <Landing onReady={(sandbox) => setSession({ state: "ready", sandbox })} />;
    case "ready":
      return <Workspace sandbox={session.sandbox} onGone={() => setSession({ state: "none" })} />;
  }
}
