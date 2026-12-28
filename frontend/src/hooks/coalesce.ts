/**
 * Wraps an async task so calls never overlap and never get lost.
 *
 * A call made while the task runs is not dropped: the task runs once more when the current run ends, so the last
 * call always sees fresh data (several calls in the meantime still give a single extra run).
 * The task should handle its own errors: one that throws ends the loop.
 */
export function coalesce(task: () => Promise<void>): () => Promise<void> {
  let running: Promise<void> | null = null;
  let again = false;

  async function loop() {
    try {
      do {
        again = false;
        await task();
      } while (again);
    } finally {
      running = null;
    }
  }

  return () => {
    if (running) {
      again = true;
      return running;
    }
    running = loop();
    return running;
  };
}
