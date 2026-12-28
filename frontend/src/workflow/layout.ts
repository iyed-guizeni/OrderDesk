// Where each workflow step sits in the drawing, and the edges between them (the real graph in workflow/graph.py).
// A fixed layout in SVG units: the graph never changes shape, so no layout engine is needed.

export const VIEW = { width: 1000, height: 640 }; // room above the top row for the envelope's card, below for a bubble
export const NODE = { w: 118, h: 50 };

export type GraphNode = { id: string; x: number; y: number };

export const NODES: GraphNode[] = [
  { id: "classification", x: 72, y: 180 },
  { id: "new_order", x: 218, y: 180 },
  { id: "quote_request", x: 218, y: 300 },
  { id: "resolve", x: 364, y: 180 },
  { id: "choose", x: 440, y: 300 },
  { id: "resolve_agent", x: 586, y: 300 },
  { id: "validate", x: 656, y: 180 },
  { id: "review", x: 794, y: 180 },
  { id: "write_draft", x: 928, y: 180 },
  { id: "learn", x: 928, y: 300 },
  { id: "draft_reply", x: 794, y: 420 },
  { id: "reply_gate", x: 928, y: 420 },
  { id: "handoff", x: 218, y: 420 },
  { id: "link", x: 72, y: 420 },
  { id: "link_agent", x: 72, y: 540 },
  { id: "read_changes", x: 300, y: 540 },
];

/** Node names of the old stub branches (events of runs from before the hand-off existed): shown in its box. */
const OLD_STUBS = ["triage", "amendment", "cancellation", "after_sales", "other"];

/** A workflow node name → the box that shows it. */
export function boxOf(node: string): string {
  return OLD_STUBS.includes(node) ? "handoff" : node;
}

export const EDGES: [string, string][] = [
  ["classification", "new_order"],
  ["classification", "quote_request"],
  ["classification", "handoff"],
  ["classification", "link"], // an amendment or a cancellation: find the order first
  ["link", "link_agent"],
  ["link", "read_changes"],
  ["link", "handoff"],
  ["link_agent", "read_changes"],
  ["link_agent", "handoff"],
  ["read_changes", "resolve"], // an amendment: the lines go through the same ladder as a new order
  ["read_changes", "review"], // a cancellation: straight to approval (only a DRAFT quotation is changed)
  ["read_changes", "handoff"],
  ["new_order", "resolve"],
  ["quote_request", "resolve"],
  ["resolve", "validate"],
  ["resolve", "choose"],
  ["resolve", "resolve_agent"],
  ["choose", "validate"],
  ["choose", "resolve_agent"],
  ["resolve_agent", "validate"],
  ["validate", "review"],
  ["validate", "draft_reply"], // a request for prices: priced reply, no approval, no ERP write
  ["review", "write_draft"],
  ["review", "draft_reply"], // rejected, and the client is told
  ["write_draft", "learn"],
  ["write_draft", "review"], // a duplicate was written while this order waited: back to review, nothing written
  ["learn", "draft_reply"],
  ["handoff", "draft_reply"], // acknowledgement to the client
  ["draft_reply", "reply_gate"],
];

export const edgeKey = (from: string, to: string) => `${from}>${to}`;

/** Edges drawn top-to-bottom even though the boxes are also apart sideways (keeps the right column readable). */
const VERTICAL = new Set(["learn>draft_reply", "review>draft_reply", "link>read_changes", "read_changes>resolve", "read_changes>review"]);

/** Edges that go back to an earlier step. */
const BACK = new Set(["write_draft>review"]);

const byId = new Map(NODES.map((node) => [node.id, node]));

export function node(id: string): GraphNode | undefined {
  return byId.get(id);
}

/** An SVG path from one box's side to the next box's side: horizontal flows curve, vertical ones drop. */
export function edgePath(from: string, to: string): string {
  const a = byId.get(from);
  const b = byId.get(to);
  if (!a || !b) return "";
  const hw = NODE.w / 2;
  const hh = NODE.h / 2;
  if (BACK.has(edgeKey(from, to))) {
    // going back along the same row: an arc over the two boxes, so it never hides the forward edge
    const top = Math.min(a.y, b.y) - hh;
    return `M${a.x} ${a.y - hh} C${a.x} ${top - 40} ${b.x} ${top - 40} ${b.x} ${b.y - hh}`;
  }
  const dx = b.x - a.x;
  if (Math.abs(dx) > NODE.w && !VERTICAL.has(edgeKey(from, to))) {
    const sign = Math.sign(dx);
    const x1 = a.x + sign * hw;
    const x2 = b.x - sign * hw;
    const mid = (x1 + x2) / 2;
    return `M${x1} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${x2} ${b.y}`;
  }
  const sign = Math.sign(b.y - a.y) || 1;
  const y1 = a.y + sign * hh;
  const y2 = b.y - sign * hh;
  const mid = (y1 + y2) / 2;
  return `M${a.x} ${y1} C${a.x} ${mid} ${b.x} ${mid} ${b.x} ${y2}`;
}
