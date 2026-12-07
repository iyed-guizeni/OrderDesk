from orderdesk.catalogue.text import code_key
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.resolution import ResolvedOrder
from orderdesk.domain.review import ReviewDecision
from orderdesk.domain.review_outcome import LineOutcome, ReviewOutcome


def review_outcome(
    draft: DraftOrder,
    approved: DraftOrder | None,
    resolved: ResolvedOrder | None,
    decision: ReviewDecision,
) -> ReviewOutcome:
    if decision.action == "reject":
        return ReviewOutcome(
            outcome="rejected",
            po_number=draft.po_number,
            lines=[],
            reject_reason=decision.reason,
        )

    approved_lines = {line.line_index: line for line in approved.lines} if approved is not None else {}
    resolution_by_index = {line.line_index: line for line in resolved.lines} if resolved is not None else {}
    outcomes: list[LineOutcome] = []

    for proposed in draft.lines:
        final = approved_lines.get(proposed.line_index)
        resolution = resolution_by_index.get(proposed.line_index)
        proposed_code = proposed.product.code if proposed.product is not None else None
        proposed_by = resolution.method if resolution is not None else None

        if final is None:
            kind = "removed"
            final_code = None
            final_quantity = None
        else:
            final_code = final.product.code if final.product is not None else None
            final_quantity = final.quantity
            code_changed = (
                proposed_code is not None and final_code is not None and code_key(proposed_code) != code_key(final_code)
            ) or (proposed_code is None) != (final_code is None)
            quantity_changed = proposed.quantity != final.quantity

            if proposed_code is None and final_code is not None:
                kind = "filled"
            elif code_changed and quantity_changed:
                kind = "code_and_quantity_changed"
            elif code_changed:
                kind = "code_changed"
            elif quantity_changed:
                kind = "quantity_changed"
            else:
                kind = "unchanged"

        outcomes.append(
            LineOutcome(
                line_index=proposed.line_index,
                kind=kind,
                proposed_code=proposed_code,
                final_code=final_code,
                proposed_quantity=proposed.quantity,
                final_quantity=final_quantity,
                proposed_by=proposed_by,
            )
        )

    overall = "approved_unchanged" if all(line.kind == "unchanged" for line in outcomes) else "corrected"
    if approved is not None:
        po_number = approved.po_number
    else:
        po_number = draft.po_number
    return ReviewOutcome(outcome=overall, po_number=po_number, lines=outcomes)
