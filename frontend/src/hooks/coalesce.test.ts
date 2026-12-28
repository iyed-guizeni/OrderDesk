import { describe, expect, it } from "vitest";

import { coalesce } from "./coalesce";

/** A task whose runs we finish by hand, to replay the order things happen in the browser. */
function controlledTask() {
  const finishers: Array<() => void> = [];
  let state = "waiting_review";
  const seen: string[] = [];
  const task = () =>
    new Promise<void>((resolve) => {
      const readNow = state; // the API answers with what the database holds when the request arrives
      finishers.push(() => {
        seen.push(readNow);
        resolve();
      });
    });
  return {
    task,
    seen,
    setState: (next: string) => (state = next),
    finishNext: async () => {
      finishers.shift()?.();
      await new Promise((resolve) => setTimeout(resolve, 0));
    },
    runs: () => finishers.length,
  };
}

describe("coalesce", () => {
  it("runs again after the current run when it is called meanwhile, so the last call sees fresh data", async () => {
    const fake = controlledTask();
    const refresh = coalesce(fake.task);

    void refresh(); // a workflow event: the database still says "waiting for review"
    fake.setState("reply_waiting"); // the approval finishes and stores the reply
    const last = refresh(); // the refresh after the approval: used to be dropped
    await fake.finishNext();
    await fake.finishNext();
    await last;

    expect(fake.seen).toEqual(["waiting_review", "reply_waiting"]);
  });

  it("gives a single extra run for many calls made meanwhile", async () => {
    const fake = controlledTask();
    const refresh = coalesce(fake.task);

    void refresh();
    void refresh();
    void refresh();
    void refresh();
    await fake.finishNext();
    expect(fake.runs()).toBe(1);
    await fake.finishNext();

    expect(fake.seen).toHaveLength(2);
    expect(fake.runs()).toBe(0);
  });

  it("never runs two at once, and runs straight away once idle", async () => {
    const fake = controlledTask();
    const refresh = coalesce(fake.task);

    void refresh();
    void refresh();
    expect(fake.runs()).toBe(1); // the second waits for the first
    await fake.finishNext();
    await fake.finishNext();

    void refresh();
    expect(fake.runs()).toBe(1);
    await fake.finishNext();
    expect(fake.seen).toHaveLength(3);
  });
});
