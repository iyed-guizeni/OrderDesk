import logging
from typing import Protocol
from uuid import UUID, uuid5

from langsmith import Client
from langsmith.address import resolve_destination
from langsmith.utils import LangSmithConflictError

from orderdesk.db import review_outcomes
from orderdesk.db.review_outcomes import StoredOutcome
from orderdesk.jobs.queue import Job

log = logging.getLogger(__name__)


class FeedbackSender(Protocol):
    def send(
        self,
        *,
        trace_id: UUID,
        key: str,
        score: float | None,
        value: dict | str | None,
        comment: str | None,
        feedback_id: UUID,
    ) -> None: ...


class LangSmithFeedback:
    def __init__(self, client: Client) -> None:
        self.client = client
        # Where the workflow traces go, by the SDK's own rule for root runs: an agent address (LANGSMITH_AGENT_*)
        # or a project. Feedback must name it to find the run (required in future LangSmith releases).
        self._project_name, self._address = resolve_destination()
        self._project_id: UUID | None = None

    def _destination(self) -> dict:
        if self._address is not None:
            return {"address": self._address}
        if self._project_id is None:  # looked up once, on the first feedback
            self._project_id = self.client.read_project(project_name=self._project_name).id
        return {"session_id": self._project_id}

    def send(
        self,
        *,
        trace_id: UUID,
        key: str,
        score: float | None,
        value: dict | str | None,
        comment: str | None,
        feedback_id: UUID,
    ) -> None:
        try:
            self.client.create_feedback(
                run_id=trace_id,
                trace_id=trace_id,
                key=key,
                score=score,
                value=value,
                comment=comment,
                feedback_id=feedback_id,
                **self._destination(),
            )
        except LangSmithConflictError:  # already sent by an earlier attempt of this job
            return


def feedback_items(stored: StoredOutcome) -> list[dict]:
    changed = sum(line.kind != "unchanged" for line in stored.lines)
    if stored.outcome == "approved_unchanged":
        score = 1.0
        comment = f"0 of {len(stored.lines)} lines changed"
    elif stored.outcome == "corrected":
        score = 0.0
        comment = f"{changed} of {len(stored.lines)} lines changed"
    else:
        score = None
        comment = "rejected"

    items = [
        {
            "trace_id": stored.trace_id,
            "key": "review_outcome",
            "score": score,
            "value": stored.outcome,
            "comment": comment,
            "feedback_id": uuid5(stored.trace_id, "review_outcome") if stored.trace_id is not None else None,
        }
    ]

    if stored.outcome == "corrected":
        changed_lines = [line.model_dump(mode="json") for line in stored.lines if line.kind != "unchanged"]
        unchanged = sum(line.kind == "unchanged" for line in stored.lines)
        share = unchanged / len(stored.lines) if stored.lines else 0.0
        items.append(
            {
                "trace_id": stored.trace_id,
                "key": "line_changes",
                "score": share,
                "value": {"lines": changed_lines},
                "comment": comment,
                "feedback_id": uuid5(stored.trace_id, "line_changes") if stored.trace_id is not None else None,
            }
        )
    return items


def make_send_feedback(sender: FeedbackSender | None):
    def handle(conn, job: Job) -> None:
        stored = review_outcomes.get(conn, job.tenant_id, job.email_id)
        if stored is None:
            raise LookupError(f"review outcome {job.email_id} not found for tenant {job.tenant_id}")
        if sender is None or stored.trace_id is None:
            log.info("feedback skipped tenant %s email %s", job.tenant_id, job.email_id)
            return

        for item in feedback_items(stored):
            sender.send(
                trace_id=stored.trace_id,
                key=item["key"],
                score=item["score"],
                value=item["value"],
                comment=item["comment"],
                feedback_id=item["feedback_id"],
            )

    return handle
