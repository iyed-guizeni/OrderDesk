import { expect, test } from "vitest";

import { EDGES, NODES, edgeKey } from "./layout";
import { GATES, ROUTES } from "./showcase";

const edges = new Set(EDGES.map(([from, to]) => edgeKey(from, to)));
const nodes = new Set(NODES.map((node) => node.id));

for (const route of ROUTES) {
  test(`route ${route.key} follows real edges of the graph`, () => {
    const path = route.steps.map((step) => step.node);
    for (const node of path) expect(nodes).toContain(node);
    for (let i = 1; i < path.length; i += 1) expect(edges).toContain(edgeKey(path[i - 1]!, path[i]!));
  });
}

test("every route starts with classification and ends at the reply gate", () => {
  for (const route of ROUTES) {
    expect(route.steps[0]?.node).toBe("classification");
    expect(route.steps.at(-1)?.node).toBe("reply_gate");
  }
});

test("the human gates are real nodes", () => {
  for (const gate of GATES) expect(nodes).toContain(gate);
});
