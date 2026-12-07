import type { PersonaKey, Personas, Sandbox } from "../api/types";
import { money } from "../workflow/steps";

type Props = {
  sandbox: Sandbox;
  personas: Personas | null;
  persona: PersonaKey;
  onPersona: (key: PersonaKey) => void;
  onReset: () => void;
  connected: boolean;
};

function hoursLeft(expiresAt: string): number {
  return Math.max(0, Math.round((new Date(expiresAt).getTime() - Date.now()) / 3_600_000));
}

export function Header({ sandbox, personas, persona, onPersona, onReset, connected }: Props) {
  const acting = personas?.personas.find((p) => p.key === persona);
  return (
    <header className="top">
      <div className="brand">
        <h1>OrderDesk</h1>
        <span className="pill">Live demo · synthetic data</span>
        <span className={`pill ${connected ? "" : "warn"}`} title="Live workflow events">
          {connected ? "live" : "reconnecting…"}
        </span>
      </div>
      <div className="spacer" />
      {personas && (
        <div className="persona">
          <span className="eyebrow">Acting as</span>
          <div className="seg" role="group" aria-label="Acting as">
            {personas.personas.map((p) => (
              <button key={p.key} aria-pressed={p.key === persona} onClick={() => onPersona(p.key)}>
                {p.name}
              </button>
            ))}
          </div>
          {acting && (
            <span className="role">
              {acting.role === "sales_manager" ? "sales manager, no limit" : `sales assistant, approves up to ${money(acting.approval_limit)}`}
            </span>
          )}
        </div>
      )}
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
