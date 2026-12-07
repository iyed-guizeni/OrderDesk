"""Who may approve what. Plain code, checked in the Review node: the one gate before the ERP write, whatever calls it
(the API, the CLI). The UI may hide buttons; this is what actually refuses.

1. Approval limit: a reviewer cannot approve a total above their limit (a sales assistant: 1,000 € in the demo).
   They submit it instead, and a sales manager approves it.
2. Four-eyes: above FOUR_EYES_ABOVE, the person who CHANGES the order cannot also approve it. Changes above the
   threshold are submitted, and someone else approves them (the total checked is the one AFTER the changes).
"""

from orderdesk.domain.review import ReviewDecision

FOUR_EYES_ABOVE = 1_000.0


def money(amount: float) -> str:
    return f"{amount:,.2f} €"


def approval_problems(decision: ReviewDecision, approved_total: float, submitted_by: str | None) -> list[str]:
    """Why this approval is refused (all reasons at once); [] if it may go through. Only approvals are checked."""
    if decision.action != "approve":
        return []
    problems: list[str] = []
    if decision.approval_limit is not None and approved_total > decision.approval_limit:
        problems.append(
            f"{money(approved_total)} is above your approval limit ({money(decision.approval_limit)}): "
            "submit it for a sales manager's approval"
        )
    if approved_total > FOUR_EYES_ABOVE:
        if decision.changes:
            problems.append(
                f"four-eyes rule: above {money(FOUR_EYES_ABOVE)}, whoever changes the order cannot also approve it: "
                "submit your changes for approval"
            )
        elif submitted_by is not None and submitted_by == decision.reviewer:
            problems.append(
                f"four-eyes rule: above {money(FOUR_EYES_ABOVE)}, you cannot approve changes you submitted yourself"
            )
    return problems
