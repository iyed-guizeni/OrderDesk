"""The model's reading of an amendment becomes the new version of a draft, checked and priced by code."""

from orderdesk.checks.changes import apply_changes, find_product
from orderdesk.domain.orders import LineChangeRequest, OrderChanges
from tests.unit.test_link import DURAND, catalogue_with_draft


def changes(*items: LineChangeRequest, cancel: bool = False) -> OrderChanges:
    return OrderChanges(evidence="client words", cancel_whole_order=cancel, changes=list(items))


def change(action: str, line: int | None = None, **fields) -> LineChangeRequest:
    return LineChangeRequest(evidence=f"{action} quote", action=action, line=line, **fields)


def apply(order_changes: OrderChanges):
    catalogue = catalogue_with_draft()
    order = catalogue.get_client_order(DURAND.id, "DRAFT-0001")
    return apply_changes(order, order_changes, DURAND.id, catalogue, catalogue)


def test_a_new_finish_and_a_new_quantity_make_an_amended_draft() -> None:
    draft, kind, problem = apply(
        changes(
            change("replace_product", 2, product_text="Colonne de douche thermostatique Velona noir mat"),
            change("set_quantity", 1, quantity=4),
        )
    )

    assert (kind, problem) == ("amend", None)
    assert [(line.product.code, line.quantity) for line in draft.lines] == [("FA21011", 4), ("FV31011", 2)]
    assert draft.lines[1].evidence == "replace_product quote"
    assert draft.lines[1].raw_text == "2 x FV31010 Colonne de douche thermostatique Velona (chrome)"  # what it was
    assert draft.total == round(4 * 159.0 + draft.lines[1].line_total, 2)
    assert draft.po_number == "DUR-1203"


def test_only_the_finish_words_still_find_the_same_product_in_another_finish() -> None:
    catalogue = catalogue_with_draft()

    product = find_product("noir mat", catalogue, replaced=catalogue.get_product("FV31010"))

    assert product.code == "FV31011"


def test_the_old_code_copied_into_the_words_is_ignored() -> None:
    """Seen live (2026-12-14): the model wrote "FV31010 Colonne ... (noir mat)" for a chrome -> noir mat change."""
    catalogue = catalogue_with_draft()

    words = "FV31010 Colonne de douche thermostatique Velona (noir mat)"

    assert find_product(words, catalogue) is None  # without the old product, the old code makes it too close
    assert find_product(words, catalogue, replaced=catalogue.get_product("FV31010")).code == "FV31011"


def test_an_unclear_new_product_is_left_for_the_reviewer() -> None:
    draft, kind, _ = apply(changes(change("add_line", quantity=2, product_text="robinet")))

    assert kind == "amend"
    assert draft.lines[-1].product is None and "no_product" in draft.lines[-1].issues
    assert draft.lines[-1].line_index == 2


def test_removing_every_line_is_a_cancellation() -> None:
    draft, kind, _ = apply(changes(change("remove_line", 1), change("remove_line", 2)))

    assert kind == "cancel"
    assert len(draft.lines) == 2  # the order being cancelled, shown to the reviewer


def test_cancel_whole_order() -> None:
    draft, kind, problem = apply(changes(cancel=True))

    assert (kind, problem, draft.total) == ("cancel", None, 3 * 159.0 + draft.lines[1].line_total)


def test_a_line_number_outside_the_order_goes_to_a_person() -> None:
    assert apply(changes(change("set_quantity", 5, quantity=1))) == (
        None,
        None,
        "line 5 is not a line of DRAFT-0001",
    )


def test_removing_and_changing_the_same_line_goes_to_a_person() -> None:
    _, kind, problem = apply(changes(change("set_quantity", 1, quantity=2), change("remove_line", 1)))

    assert kind is None and problem == "line 1 is removed and changed at the same time"


def test_no_change_found_goes_to_a_person() -> None:
    assert apply(changes())[2] == "the model found no change to make"
