import { useEffect, useMemo, useRef, useState } from "react";

import type { WorkflowEvent } from "../api/types";
import { EDGES, NODE, NODES, VIEW, boxOf, edgeKey, edgePath } from "../workflow/layout";
import {
  KIND_TEXT,
  type StepState,
  cardFacts,
  envelopeLook,
  stepInfo,
  stepStates,
  travelledEdges,
  visitedBoxes,
} from "../workflow/steps";

const HOP_MS = 650;
const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

type Point = { x: number; y: number };

function entryPoint(box: string): Point {
  const n = NODES.find((item) => item.id === box);
  return n ? { x: n.x - NODE.w / 2, y: n.y } : { x: 0, y: 0 };
}

function boxLabel(box: string) {
  return box === "other_intents" ? { label: "Other intents", kind: "human" as const } : stepInfo(box);
}

/** One state per box: the stub branches share the "other intents" box. */
function boxStates(events: WorkflowEvent[]): Record<string, StepState> {
  const states = stepStates(events);
  const result: Record<string, StepState> = {};
  for (const [node, state] of Object.entries(states)) {
    result[boxOf(node)] = state;
  }
  return result;
}

/** Seconds since `since`, ticking while `running`. */
function useElapsed(since: string | undefined, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, [running]);
  return since ? Math.max(0, (now - new Date(since).getTime()) / 1000) : 0;
}

type Props = {
  events: WorkflowEvent[];
  historySeq: number; // events up to this seq were replayed on load: the envelope jumps through them, no flight
  inspected: string | null;
  onInspect: (box: string) => void;
};

/** The live workflow: lit edges, step states, and the envelope travelling the real path of this email. */
export function WorkflowGraph({ events, historySeq, inspected, onInspect }: Props) {
  const states = useMemo(() => boxStates(events), [events]);
  const lit = useMemo(() => travelledEdges(events), [events]);
  const visited = useMemo(() => visitedBoxes(events), [events]);
  const look = envelopeLook(events);
  const at = visited[visited.length - 1];

  // ---- the envelope: animate new hops one after another, jump through history ----
  const paths = useRef<Record<string, SVGPathElement | null>>({});
  const [envelope, setEnvelope] = useState<Point | null>(null);
  const shown = useRef(0); // how many visited boxes the envelope has already been to
  const queue = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    if (visited.length === 0) {
      shown.current = 0;
      setEnvelope(null);
      return;
    }
    if (visited.length <= shown.current) return;
    const last = events[events.length - 1];
    const live = last !== undefined && last.seq > historySeq;
    const firstPlacement = shown.current === 0; // just mounted (page load, or another email picked)
    const hops = visited.slice(Math.max(0, shown.current - 1));
    shown.current = visited.length;

    if (firstPlacement || !live || reducedMotion() || hops.length < 2) {
      setEnvelope(entryPoint(visited[visited.length - 1] as string));
      return;
    }
    for (let i = 1; i < hops.length; i += 1) {
      const path = paths.current[edgeKey(hops[i - 1] as string, hops[i] as string)];
      const target = hops[i] as string;
      queue.current = queue.current.then(
        () =>
          new Promise<void>((done) => {
            if (!path) {
              setEnvelope(entryPoint(target));
              done();
              return;
            }
            const length = path.getTotalLength();
            const start = performance.now();
            const frame = (now: number) => {
              const t = Math.min(1, (now - start) / HOP_MS);
              const eased = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
              const point = path.getPointAtLength(eased * length);
              setEnvelope({ x: point.x, y: point.y });
              if (t < 1) requestAnimationFrame(frame);
              else done();
            };
            requestAnimationFrame(frame);
          }),
      );
    }
  }, [visited, events, historySeq]);

  // ---- the card above the envelope ----
  const atState = at ? states[at] : undefined;
  const startedHere = [...events].reverse().find((e) => e.type === "node_started" && e.node && boxOf(e.node) === at);
  const elapsed = useElapsed(startedHere?.at, atState === "active");
  const lastFinished = [...events].reverse().find((e) => e.type === "node_finished");
  const facts = cardFacts(lastFinished);
  const toolCall = atState === "active" && at === "resolve_agent" ? [...events].reverse().find((e) => e.type === "tool_call") : undefined;
  const agentNode = NODES.find((n) => n.id === "resolve_agent");

  const pct = (p: Point) => ({ left: `${(p.x / VIEW.width) * 100}%`, top: `${(p.y / VIEW.height) * 100}%` });

  return (
    <div className="graph-scroll">
      <div className="graph" style={{ aspectRatio: `${VIEW.width} / ${VIEW.height}` }}>
        <svg viewBox={`0 0 ${VIEW.width} ${VIEW.height}`} role="img" aria-label="Workflow graph">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0 L10 5 L0 10 z" className="arrowhead" />
            </marker>
          </defs>
          <g className="sub">
            <rect x={150} y={130} width={590} height={225} rx={14} />
            <text x={162} y={122}>
              new order
            </text>
          </g>
          {EDGES.map(([from, to]) => {
            const key = edgeKey(from, to);
            return (
              <path
                key={key}
                ref={(element) => {
                  paths.current[key] = element;
                }}
                className={`edge ${lit.has(key) ? "lit" : ""}`}
                d={edgePath(from, to)}
                markerEnd="url(#arrow)"
              />
            );
          })}
          {NODES.map((n) => {
            const info = boxLabel(n.id);
            const state = states[n.id] ?? "todo";
            const x = n.x - NODE.w / 2;
            const y = n.y - NODE.h / 2;
            return (
              <g
                key={n.id}
                className={`node k-${info.kind} ${state} ${inspected === n.id ? "inspected" : ""}`}
                tabIndex={0}
                role="button"
                aria-label={`${info.label}, ${KIND_TEXT[info.kind].name}, ${state === "todo" ? "not reached" : state}`}
                onClick={() => onInspect(n.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onInspect(n.id);
                  }
                }}
              >
                <rect className="halo" x={x - 4} y={y - 4} width={NODE.w + 8} height={NODE.h + 8} rx={14} />
                <rect className="box" x={x} y={y} width={NODE.w} height={NODE.h} rx={11} />
                <circle className="dot" cx={x + NODE.w - 11} cy={y + 11} r={4} />
                <text className="lbl" x={n.x} y={n.y + 1} textAnchor="middle">
                  {info.label}
                </text>
                <text className="kind" x={n.x} y={n.y + 17} textAnchor="middle">
                  {KIND_TEXT[info.kind].name}
                </text>
                <path className="tick" d={`M${x + NODE.w - 17} ${y + NODE.h - 12} l3.5 3.5 l6 -7`} />
              </g>
            );
          })}
          {envelope && (
            <g className={`envelope ${look}`} transform={`translate(${envelope.x} ${envelope.y})`} aria-hidden="true">
              <rect className="env-body" x={-15} y={-10.5} width={30} height={21} rx={3} />
              <path className="env-flap" d="M-15 -9 L0 2 L15 -9" />
              <path className="env-flap-open" d="M-15 -10.5 L0 -22 L15 -10.5 Z" />
              <circle className="env-seal" cx={0} cy={1} r={4.5} />
              <path className="env-tick" d="M-6 0 l4 4 l8 -9" />
            </g>
          )}
        </svg>
        <div className="overlay">
          {envelope && at && (
            <div className={`card ${envelope.x < 170 ? "left" : envelope.x > 830 ? "right" : ""}`} style={pct(envelope)}>
              <div className="ct">
                <span>{boxLabel(at).label}</span>
                <small>
                  {KIND_TEXT[boxLabel(at).kind].name}
                  {atState === "active" && ` · ${elapsed.toFixed(1)} s`}
                </small>
              </div>
              {facts.length > 0 && (
                <dl>
                  {facts.map(([key, value]) => (
                    <div key={key} className="row">
                      <dt>{key}</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {atState === "waiting" && <span className="stamp human">Waiting for you</span>}
            </div>
          )}
          {toolCall && agentNode && (
            <div className="bubble" style={pct({ x: agentNode.x, y: agentNode.y + NODE.h / 2 + 10 })} role="status">
              <div className="bh">
                tool call {String(toolCall.facts.call)} / {String(toolCall.facts.max_calls)} · read-only
              </div>
              <code>
                {String(toolCall.facts.tool)}(
                {Object.entries((toolCall.facts.args as Record<string, string>) ?? {})
                  .map(([k, v]) => `${k}=${v}`)
                  .join(", ")}
                )
              </code>
              <div className="res">→ {String(toolCall.facts.result)}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
