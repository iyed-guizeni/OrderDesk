import httpx
import pytest

from orderdesk.odoo.client import OdooClient, OdooError


def test_call_posts_named_arguments_to_the_json2_url() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["json"] = request.read()
        seen["authorization"] = request.headers["authorization"]
        seen["database"] = request.headers["x-odoo-database"]
        return httpx.Response(200, json=[])

    client = OdooClient("http://odoo.test", "orderdesk19", "secret", transport=httpx.MockTransport(handler))
    client.call("res.partner", "search_read", domain=[["email", "=ilike", "x@example.com"]])
    client.close()
    assert seen["path"] == "/json/2/res.partner/search_read"
    assert b"email" in seen["json"]
    assert seen["authorization"] == "bearer secret"
    assert seen["database"] == "orderdesk19"


def test_error_response_raises_odoo_error_with_name_and_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"name": "odoo.exceptions.ValidationError", "message": "bad record"})

    client = OdooClient("http://odoo.test", "orderdesk19", "secret", transport=httpx.MockTransport(handler))
    with pytest.raises(OdooError) as caught:
        client.call("sale.order", "create", vals_list=[])
    client.close()
    assert caught.value.status == 422
    assert caught.value.name == "odoo.exceptions.ValidationError"
    assert caught.value.message == "bad record"


def test_error_without_json_body_still_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="failure")

    client = OdooClient("http://odoo.test", "orderdesk19", "secret", transport=httpx.MockTransport(handler))
    with pytest.raises(OdooError) as caught:
        client.call("sale.order", "search_read")
    client.close()
    assert caught.value.status == 500
