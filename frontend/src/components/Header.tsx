import type { Sandbox } from "../api/types";

export type Env = "client" | "company";

type Props = {
  sandbox: Sandbox;
  env: Env;
  onEnv: (env: Env) => void;
  unread: number; // replies the client has not opened yet
  todo: number; // emails waiting for a person at the company
  onReset: () => void;
  connected: boolean;
};

function hoursLeft(expiresAt: string): number {
  return Math.max(0, Math.round((new Date(expiresAt).getTime() - Date.now()) / 3_600_000));
}

export function Header({ sandbox, env, onEnv, unread, todo, onReset, connected }: Props) {
  return (
    <header className="top">
      <div className="brand">
        <h1>OrderDesk</h1>
        <span className="pill">Live demo · synthetic data</span>
        <span className={`pill ${connected ? "" : "warn"}`} title="Live workflow events">
          {connected ? "live" : "reconnecting…"}
        </span>
      </div>
      <div className="env-switch" role="group" aria-label="Whose side you are on">
        <button aria-pressed={env === "client"} onClick={() => onEnv("client")}>
          <span className="who">Client mailbox</span>
          <span className="sub">you are the customer</span>
          {unread > 0 && <span className="badge">{unread === 1 ? "1 reply" : `${unread} replies`}</span>}
        </button>
        <button aria-pressed={env === "company"} onClick={() => onEnv("company")}>
          <span className="who">Company desk</span>
          <span className="sub">you are the sales team</span>
          {todo > 0 && <span className="badge todo">{todo} to do</span>}
        </button>
      </div>
      <div className="spacer" />
      <span className="note">Sandbox #{sandbox.id} · deleted in {hoursLeft(sandbox.expires_at)} h</span>
      <button
        className="btn ghost"
        onClick={() => {
          if (confirm("Delete this sandbox and everything in it?")) onReset();
        }}
      >
        Delete sandbox
      </button>
    </header>
  );
}
