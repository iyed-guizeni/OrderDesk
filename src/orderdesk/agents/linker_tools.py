"""The Linker agent's tools: read-only, bound to ONE customer, returning short text rows.

Same rules as the Resolver's tools (agents/resolver_tools.py): no tool takes a customer id, results are small,
problems are answers, arguments are clamped. Drafts and confirmed orders are both listed, with their state.
"""

from langchain_core.tools import BaseTool, tool

from orderdesk.catalogue.ports import OrderBook
from orderdesk.catalogue.text import tokens
from orderdesk.domain.catalogue import Customer, PastOrderLine
from orderdesk.domain.orders import ClientOrder

MAX_ORDERS = 5
ORDERS_SCANNED = 20  # orders read by find_orders_with_product
MAX_QUERY_CHARS = 100


def _line_text(line: PastOrderLine) -> str:
    finish = f" ({line.finish})" if line.finish else ""
    return f"{line.quantity:g} x {line.code} {line.name}{finish}"


def order_row(order: ClientOrder) -> str:
    ref = f"client ref {order.client_ref}" if order.client_ref else "no client ref"
    lines = "; ".join(_line_text(line) for line in order.lines) or "no lines"
    return f"{order.order_id} | {order.state} | {order.date.isoformat()} | {ref} | {lines}"


def _matches(line: PastOrderLine, wanted: set[str]) -> int:
    return len(wanted & tokens(f"{line.code} {line.name} {line.finish or ''}"))


def make_linker_tools(book: OrderBook, customer: Customer) -> list[BaseTool]:
    @tool
    def list_orders(limit: int = 3) -> str:
        """This client's most recent orders, newest first, drafts and confirmed ones, one per row:
        order id | state | date | client ref | lines. Use it for 'my last order' or an order by its date."""
        orders = book.client_orders(customer.id, max(1, min(limit, MAX_ORDERS)))
        if not orders:
            return "This client has no orders."
        return "\n".join(order_row(order) for order in orders)

    @tool
    def get_order(order_id: str) -> str:
        """One order of this client by its exact id (e.g. DRAFT-0003 or SO-1042), with its lines and state."""
        order = book.get_client_order(customer.id, order_id.strip()[:MAX_QUERY_CHARS])
        if order is None:
            return f"This client has no order '{order_id}'. List the orders to see their ids."
        return order_row(order)

    @tool
    def find_orders_with_product(text: str) -> str:
        """This client's orders that contain a product, from a few words (product type, model, finish or code).
        Use it when the client names the products of the order rather than the order. Newest first."""
        wanted = tokens(text[:MAX_QUERY_CHARS])
        if not wanted:
            return "Give a few words of the product to look for."
        found = [
            order
            for order in book.client_orders(customer.id, ORDERS_SCANNED)
            if any(_matches(line, wanted) * 2 >= len(wanted) for line in order.lines)
        ]
        if not found:
            return f"No order of this client contains '{text[:MAX_QUERY_CHARS]}'. Try fewer words, or list the orders."
        return "\n".join(order_row(order) for order in found[:MAX_ORDERS])

    return [list_orders, get_order, find_orders_with_product]
