from orderdesk.workflow.state import WorkflowState


def route_email(state: WorkflowState) -> str:
    """Choose the next workflow branch after classification."""
    if state.classification is None:
        raise ValueError("cannot route an email before classification")

    if state.classification.confidence == "low" or state.classification.also_contains:
        return "triage"
    return state.classification.label


def is_quote_request(state: WorkflowState) -> bool:
    """A clear request for prices (an uncertain one goes to triage instead)."""
    return state.classification is not None and route_email(state) == "quote_request"
