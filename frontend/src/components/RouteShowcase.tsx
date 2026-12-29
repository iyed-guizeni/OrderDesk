import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";

import { EDGES, NODE, NODES, edgeKey, edgePath } from "../workflow/layout";
import { GATES, ROUTES } from "../workflow/showcase";
import { KIND_TEXT, stepInfo } from "../workflow/steps";
import { SPRING } from "./home/motion";

// The home page's animated workflow graph: the same boxes and edges as the live demo (layout.ts), playing four real
// routes one after another. The envelope flies along each edge and draws it; the boxes off the route fade away.
// The envelope keeps its own frame loop (it follows the real edge paths); Motion only moves the tabs' pill and swaps
// the email and the caption.

const HOP_MS = 720;
const DWELL_MS = 950; // time on each step
const GATE_MS = 1800; // a person decides: the envelope waits longer
const START_MS = 500;
const END_MS = 2400; // the finished route stays on screen before the next one

/** Who does each step, in a few words (the box colours). */
const LEGEND: [string, string, string][] = [
  ["code", "code", "no AI"],
  ["llm", "LLM", "reads and writes text"],
  ["agent", "agent", "searches, read-only"],
  ["human", "you", "decide"],
  ["erp", "ERP", "written only after approval"],
];

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function routeDuration(steps: number, gates: number): number {
  return START_MS + (steps - 1) * (HOP_MS + 500) + (steps - gates) * DWELL_MS + gates * GATE_MS + END_MS;
}

type Point = { x: number; y: number };

/** Where the envelope waits on a box: on its top-left corner, clear of the label. */
function dock(id: string): Point {
  const box = NODES.find((n) => n.id === id);
  return box ? { x: box.x - NODE.w / 2 + 4, y: box.y - NODE.h / 2 - 6 } : { x: 0, y: 0 };
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);

/** True while the element is on screen. */
function useOnScreen(element: React.RefObject<HTMLElement | null>): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const target = element.current;
    if (!target || typeof IntersectionObserver === "undefined") {
      setOn(true);
      return;
    }
    const observer = new IntersectionObserver((entries) => setOn(entries.some((e) => e.isIntersecting)), {
      threshold: 0.25,
    });
    observer.observe(target);
    return () => observer.disconnect();
  }, [element]);
  return on;
}

export function RouteShowcase() {
  const [routeIndex, setRouteIndex] = useState(0);
  const [run, setRun] = useState(0); // bumped by a click, so picking the current route replays it
  const [reached, setReached] = useState(-1); // the last step the envelope arrived at
  const root = useRef<HTMLDivElement>(null);
  const envelope = useRef<SVGGElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const traces = useRef<Record<string, SVGPathElement | null>>({});
  const onScreen = useOnScreen(root);
  const route = ROUTES[routeIndex]!;
  const path = route.steps.map((step) => step.node);
  const gates = path.filter((node) => GATES.has(node)).length;

  useEffect(() => {
    let at: Point = dock(path[0]!);
    const place = (point: Point) => {
      at = point;
      envelope.current?.setAttribute("transform", `translate(${point.x} ${point.y})`);
      const view = scroller.current; // on a narrow screen the graph scrolls sideways: keep the envelope in view
      if (view && view.scrollWidth > view.clientWidth) {
        view.scrollLeft = (point.x / 1000) * view.scrollWidth - view.clientWidth / 2;
      }
    };
    const draw = (key: string, share: number) => {
      const trace = traces.current[key];
      if (!trace) return;
      const length = trace.getTotalLength();
      trace.style.strokeDasharray = `${length}`;
      trace.style.strokeDashoffset = `${length * (1 - share)}`;
    };
    for (const key of Object.keys(traces.current)) draw(key, 0);

    if (reducedMotion()) {
      for (let i = 1; i < path.length; i += 1) draw(edgeKey(path[i - 1]!, path[i]!), 1);
      place(dock(path[path.length - 1]!));
      setReached(path.length - 1);
      return;
    }
    setReached(-1);
    place(at);
    if (!onScreen) return;

    let cancelled = false;
    const sleep = (ms: number) => new Promise((done) => window.setTimeout(done, ms));
    /** Runs step(eased share) once per frame for ms. */
    const animate = (ms: number, step: (share: number) => void) =>
      new Promise<void>((done) => {
        const began = performance.now();
        const frame = (now: number) => {
          if (cancelled) return done();
          const t = Math.min(1, (now - began) / ms);
          step(ease(t));
          if (t < 1) requestAnimationFrame(frame);
          else done();
        };
        requestAnimationFrame(frame);
      });
    const slide = (to: Point, ms: number) => {
      const from = at;
      return animate(ms, (k) => place({ x: from.x + (to.x - from.x) * k, y: from.y + (to.y - from.y) * k }));
    };
    const hop = async (from: string, to: string) => {
      const key = edgeKey(from, to);
      const trace = traces.current[key];
      if (!trace) return place(dock(to));
      const length = trace.getTotalLength();
      const start = trace.getPointAtLength(0);
      await slide({ x: start.x, y: start.y }, 260); // from the dock to the start of the edge
      await animate(HOP_MS, (k) => {
        const point = trace.getPointAtLength(k * length);
        place({ x: point.x, y: point.y });
        draw(key, k);
      });
      await slide(dock(to), 240); // settle on the next box
    };

    (async () => {
      await sleep(START_MS);
      if (cancelled) return;
      setReached(0);
      await sleep(DWELL_MS);
      for (let i = 1; i < path.length; i += 1) {
        if (cancelled) return;
        await hop(path[i - 1]!, path[i]!);
        if (cancelled) return;
        setReached(i);
        await sleep(GATES.has(path[i]!) ? GATE_MS : DWELL_MS);
      }
      await sleep(END_MS);
      if (!cancelled) setRouteIndex((index) => (index + 1) % ROUTES.length);
    })();
    return () => {
      cancelled = true;
    };
  }, [routeIndex, run, onScreen]); // path comes from routeIndex

  const travelled = new Set(path.slice(1, reached + 1).map((node, i) => edgeKey(path[i]!, node)));
  const current = route.steps[reached];
  const currentInfo = current ? stepInfo(current.node) : null;

  function state(node: string): string {
    const index = path.indexOf(node);
    if (index < 0) return "off";
    if (index < reached) return "done";
    if (index === reached) return GATES.has(node) ? "wait" : "on";
    return "todo";
  }

  return (
    <div className="routes" ref={root}>
      <div className="route-tabs" role="group" aria-label="Pick an email">
        {ROUTES.map((item, index) => (
          <button
            key={item.key}
            type="button"
            aria-pressed={index === routeIndex}
            onClick={() => {
              setRouteIndex(index);
              setRun((n) => n + 1);
            }}
          >
            {index === routeIndex && (
              <motion.span layoutId="route-pill" className="route-pill" transition={SPRING} aria-hidden="true" />
            )}
            <span className="route-tab-label">{item.label}</span>
            {index === routeIndex && (
              <span
                key={`${item.key}-${run}-${onScreen}`}
                className="route-progress"
                style={{ "--d": `${routeDuration(path.length, gates)}ms` } as React.CSSProperties}
              />
            )}
          </button>
        ))}
      </div>

      <div className="route-panel">
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            className="route-email"
            key={route.key}
            initial={{ opacity: 0, x: -28 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 28 }}
            transition={{ duration: 0.3, ease: [0.2, 0.7, 0.2, 1] }}
          >
            {route.email}
          </motion.p>
        </AnimatePresence>
        <div className="route-scroll" ref={scroller}>
          <svg className="route-graph" viewBox="0 95 1000 485" role="img" aria-label={`The route of a ${route.label.toLowerCase()} email through the workflow`}>
            <defs>
              <marker id="rs-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M0 0 L10 5 L0 10 z" />
              </marker>
            </defs>
            <g className="rs-sub">
              <rect x={150} y={130} width={590} height={225} rx={16} />
              <text x={164} y={121}>
                order or quote
              </text>
            </g>
            {EDGES.map(([from, to]) => {
              const key = edgeKey(from, to);
              const onRoute = path.includes(from) && path.includes(to) && path.indexOf(to) === path.indexOf(from) + 1;
              return (
                <g key={key} className={`rs-edge ${onRoute ? "route" : "off"} ${travelled.has(key) ? "lit" : ""}`}>
                  <path className="base" d={edgePath(from, to)} markerEnd="url(#rs-arrow)" />
                  <path
                    className="trace"
                    d={edgePath(from, to)}
                    ref={(element) => {
                      traces.current[key] = element;
                    }}
                  />
                  <path className="flow" d={edgePath(from, to)} />
                </g>
              );
            })}
            {NODES.map((n) => {
              const info = stepInfo(n.id);
              const x = n.x - NODE.w / 2;
              const y = n.y - NODE.h / 2;
              return (
                <g key={n.id} className={`rs-node k-${info.kind} ${state(n.id)}`}>
                  <rect className="halo" x={x - 5} y={y - 5} width={NODE.w + 10} height={NODE.h + 10} rx={16} />
                  <rect className="box" x={x} y={y} width={NODE.w} height={NODE.h} rx={12} />
                  <circle className="dot" cx={x + NODE.w - 12} cy={y + 12} r={4} />
                  <text className="lbl" x={n.x} y={n.y + 1} textAnchor="middle">
                    {info.label}
                  </text>
                  <text className="kind" x={n.x} y={n.y + 17} textAnchor="middle">
                    {KIND_TEXT[info.kind].name}
                  </text>
                  <path className="tick" d={`M${x + NODE.w - 18} ${y + NODE.h - 13} l3.5 3.5 l6 -7`} />
                </g>
              );
            })}
            <g className={`rs-envelope ${reached < 0 ? "hidden" : ""}`} ref={envelope} aria-hidden="true">
              <rect x={-16} y={-11} width={32} height={22} rx={4} />
              <path d="M-16 -9 L0 3 L16 -9" />
            </g>
          </svg>
        </div>
        <p className={`route-caption ${currentInfo ? `k-${currentInfo.kind}` : ""}`}>
          {current && currentInfo ? (
            <>
              <b>{currentInfo.label}</b>
              <motion.span
                key={`${route.key}-${reached}`}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.4, ease: [0.2, 0.7, 0.2, 1] }}
              >
                {current.text}
              </motion.span>
            </>
          ) : (
            <span>An email arrives…</span>
          )}
        </p>
      </div>

      <ul className="route-legend" aria-label="Who does each step">
        {LEGEND.map(([kind, name, text]) => (
          <li key={kind} className={`k-${kind}`}>
            <i />
            <b>{name}</b> {text}
          </li>
        ))}
      </ul>
    </div>
  );
}
