"""The worker's periodic chores (the hourly cleanup): when they run, and that a failure never stops the worker."""

from orderdesk.jobs.worker import Every


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_runs_on_the_first_tick_then_only_once_per_period() -> None:
    clock, runs = FakeClock(), []
    chore = Every(3600, lambda: runs.append(clock.now), clock)

    chore.tick()  # worker starts: run now
    clock.now += 3599
    chore.tick()  # not yet
    clock.now += 1
    chore.tick()  # one hour after the first run

    assert runs == [1000.0, 4600.0]


def test_a_failing_task_is_logged_and_tried_again_next_period() -> None:
    clock, calls = FakeClock(), []

    def task() -> None:
        calls.append(clock.now)
        raise RuntimeError("database gone")

    chore = Every(60, task, clock)
    chore.tick()  # must not raise: the worker keeps processing emails
    chore.tick()  # same period: not retried at once
    clock.now += 60
    chore.tick()

    assert calls == [1000.0, 1060.0]
