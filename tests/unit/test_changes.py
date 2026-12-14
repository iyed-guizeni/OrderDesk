"""The model's reading of an amendment becomes the new version of a draft, as order lines for the Resolve ladder.
Code checks the line numbers; products are found by code when it can, otherwise the ladder decides."""

from orderdesk.checks.changes import current_draft, find_product, read_changes
from orderdesk.domain.orders import LineChangeRequest, OrderChanges
from orderdesk.resolve.ladder import resolve_order
from tests.unit.test_link import DURAND, catalogue_with_draft

DURAND_EMAIL = "achats@plomberie-durand.example"


def changes(*items: LineChangeRequest, cancel: bool = False) -> OrderChanges:
    return OrderChanges(evidence="client words", cancel_whole_order=cancel, changes=list(items))


def change(action: str, line: int | None = None, **fields) -> LineChangeRequest:
    return LineChangeRequest(evidence=f"{action} quote", action=action, line=line, **fields)


def read(order_changes: OrderChanges):
    catalogue = catalogue_with_draft()
    order = catalogue.get_client_order(DURAND.id, "DRAFT-0001")
    return read_changes(order, order_changes, catalogue, catalogue), catalogue


def test_a_new_finish_and_a_new_quantity_give_lines_the_ladder_resolves_by_code() -> None:
    result, catalogue = read(
        changes(
            change("replace_product", 2, product_text="Colonne de douche thermostatique Velona noir mat"),
            change("set_quantity", 1, quantity=4),
        )
    )

    assert result.kind == "amend" and result.marks == ["changed", "changed"]
    assert result.lines.po_number == "DUR-1203"
    resolved = resolve_order(result.lines, DURAND_EMAIL, catalogue, catalogue, catalogue)
    assert [(r.product.code, r.method) for r in resolved.lines] == [
        ("FA21011", "exact_code"),
        ("FV31011", "exact_code"),
    ]
    assert [line.quantity for line in result.lines.lines] == [4, 2]
    assert result.lines.lines[1].raw_text == "replace_product quote"  # the client's words for the change


def test_a_kept_line_keeps_its_product_and_says_what_it_was() -> None:
    result, _ = read(changes(change("set_quantity", 1, quantity=4)))

    assert result.marks == ["changed", "kept"]
    kept = result.lines.lines[1]
    assert (kept.raw_text, kept.quantity, kept.product.code_as_written) == (
        "2 x FV31010 Colonne de douche thermostatique Velona (chrome)",
        2,
        "FV31010",
    )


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


def test_a_replacement_code_cannot_settle_goes_to_the_ladder_with_the_words() -> None:
    result, _ = read(changes(change("replace_product", 2, product_text="FV31010 Colonne Velona")))

    product = result.lines.lines[1].product
    assert (product.code_as_written, product.text) == (None, "Colonne Velona")  # old code taken out of the words


def test_same_as_usual_is_a_previous_order_line_for_the_resolver_agent() -> None:
    result, catalogue = read(changes(change("add_line", quantity=2, reference_text="comme d'habitude")))

    added = result.lines.lines[-1]
    assert result.marks[-1] == "added"
    assert (added.product.kind, added.product.reference_text) == ("previous_order", "comme d'habitude")
    resolved = resolve_order(result.lines, DURAND_EMAIL, catalogue, catalogue, catalogue)
    assert (resolved.lines[-1].reason, resolved.lines[-1].next_step) == ("previous_order", "agent")


def test_removing_every_line_is_a_cancellation() -> None:
    assert read(changes(change("remove_line", 1), change("remove_line", 2)))[0].kind == "cancel"


def test_cancel_whole_order_shows_the_order_today_with_erp_prices() -> None:
    result, catalogue = read(changes(cancel=True))
    draft = current_draft(catalogue.get_client_order(DURAND.id, "DRAFT-0001"), DURAND.id, catalogue)

    assert result.kind == "cancel"
    assert [(line.product.code, line.quantity) for line in draft.lines] == [("FA21011", 3), ("FV31010", 2)]


def test_a_line_number_outside_the_order_goes_to_a_person() -> None:
    assert read(changes(change("set_quantity", 5, quantity=1)))[0].problem == "line 5 is not a line of DRAFT-0001"


def test_removing_and_changing_the_same_line_goes_to_a_person() -> None:
    result, _ = read(changes(change("set_quantity", 1, quantity=2), change("remove_line", 1)))

    assert result.kind is None and result.problem == "line 1 is removed and changed at the same time"


def test_no_change_found_goes_to_a_person() -> None:
    assert read(changes())[0].problem == "the model found no change to make"
