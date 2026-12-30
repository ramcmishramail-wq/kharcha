from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from kharcha.app import create_app
from kharcha.config import Settings

SAMPLES = Path(__file__).parents[2] / "samples"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(Settings(database=tmp_path / "test.db"))
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client
    app.state.engine.dispose()


@pytest.fixture
def session(client: TestClient) -> Iterator[Session]:
    app: Any = client.app
    with app.state.sessions() as db:
        yield db


class Api:
    """Shortcuts for the steps most tests start with."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.categories = {c["name"]: c["id"] for c in client.get("/api/categories").json()}

    def account(self, name: str = "Bank", kind: str = "bank", opening: int = 0) -> int:
        body = {"name": name, "kind": kind, "opening_paise": opening}
        response = self.client.post("/api/accounts", json=body)
        assert response.status_code == 201, response.text
        return int(response.json()["id"])

    def add(
        self, account: int, day: str, text: str, paise: int, category: str | None = None
    ) -> Any:
        body = {
            "account_id": account,
            "date": day,
            "description": text,
            "amount_paise": paise,
            "category_id": self.categories[category] if category else None,
        }
        response = self.client.post("/api/transactions", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def upload(self, account: int, data: bytes, path: str = "/api/imports") -> Any:
        return self.client.post(
            path, data={"account_id": account}, files={"file": ("statement.csv", data)}
        )

    def sample(self, account: int, name: str) -> Any:
        response = self.upload(account, (SAMPLES / name).read_bytes())
        assert response.status_code == 201, response.text
        return response.json()

    def rows(self, **params: Any) -> list[Any]:
        response = self.client.get("/api/transactions", params={"limit": 500, **params})
        assert response.status_code == 200, response.text
        items: list[Any] = response.json()["items"]
        return items


@pytest.fixture
def api(client: TestClient) -> Api:
    return Api(client)
