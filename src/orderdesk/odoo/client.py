from typing import Any

import httpx


class OdooError(Exception):
    def __init__(self, status: int, name: str, message: str) -> None:
        super().__init__(f"Odoo error {status} {name}: {message}")
        self.status = status
        self.name = name
        self.message = message


class OdooClient:
    """POST named JSON-2 API calls to an Odoo model and method."""

    def __init__(
        self,
        url: str,
        database: str,
        api_key: str,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"bearer {api_key}",
                "X-Odoo-Database": database,
                "User-Agent": "OrderDesk",
            },
        )

    def call(self, model: str, method: str, **params: Any) -> Any:
        response = self._http.post(f"/json/2/{model}/{method}", json=params)
        if response.status_code >= 400:
            try:
                data = response.json()
            except ValueError:
                data = {}
            raise OdooError(
                response.status_code,
                str(data.get("name", "")),
                str(data.get("message", ""))[:300],
            )
        return response.json()

    def close(self) -> None:
        self._http.close()
