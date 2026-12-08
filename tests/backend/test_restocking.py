"""
Tests for restocking order API endpoints.
"""
import json
from datetime import date, timedelta

import pytest

import main
import mock_data


@pytest.fixture(autouse=True)
def isolated_restocking_orders(tmp_path, monkeypatch):
    """Point restocking order storage at a temp file and start with no orders.

    POST writes to disk, so without this the tests would modify the tracked
    server/data/restocking_orders.json file.
    """
    orders_file = tmp_path / "restocking_orders.json"
    orders_file.write_text("[]\n")
    monkeypatch.setattr(mock_data, "RESTOCKING_ORDERS_PATH", str(orders_file))

    # main.py imported the list object itself, so clear it in place rather than
    # rebinding the name; restore the original contents after the test.
    original = list(main.restocking_orders)
    main.restocking_orders.clear()
    yield orders_file
    main.restocking_orders.clear()
    main.restocking_orders.extend(original)


def get_forecasts_by_sku(client):
    return {f["item_sku"]: f for f in client.get("/api/demand").json()}


class TestRestockingEndpoints:
    """Test suite for restocking order endpoints."""

    def test_demand_forecasts_include_cost_and_lead_time(self, client):
        """Test that forecasts expose unit cost and lead time for restocking."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0

    def test_get_all_restocking_orders_empty(self, client):
        """Test getting restocking orders when none have been submitted."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """Test submitting an order computes totals, lead time and delivery date."""
        forecasts = get_forecasts_by_sku(client)
        payload = {
            "budget": 100000,
            "items": [
                {"sku": "WDG-001", "quantity": 10},
                {"sku": "MTR-304", "quantity": 2},
            ],
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 100000
        assert len(order["items"]) == 2

        expected_total = sum(
            item["quantity"] * forecasts[item["sku"]]["unit_cost"] for item in payload["items"]
        )
        assert abs(order["total_cost"] - expected_total) < 0.01

        for line in order["items"]:
            forecast = forecasts[line["sku"]]
            assert line["name"] == forecast["item_name"]
            assert line["unit_cost"] == forecast["unit_cost"]
            assert line["lead_time_days"] == forecast["lead_time_days"]
            assert abs(line["line_total"] - line["quantity"] * line["unit_cost"]) < 0.01

    def test_restocking_order_lead_time_is_longest_item(self, client):
        """Test that the order lead time is its slowest item's lead time."""
        forecasts = get_forecasts_by_sku(client)
        skus = ["WDG-001", "GSK-203", "MTR-304"]
        payload = {"budget": 100000, "items": [{"sku": s, "quantity": 1} for s in skus]}

        order = client.post("/api/restocking-orders", json=payload).json()

        expected_lead = max(forecasts[s]["lead_time_days"] for s in skus)
        assert order["lead_time_days"] == expected_lead
        submitted = date.fromisoformat(order["submitted_date"])
        assert date.fromisoformat(order["expected_delivery"]) == submitted + timedelta(days=expected_lead)

    def test_restocking_order_persisted_and_listed(self, client, isolated_restocking_orders):
        """Test that submitted orders are written to disk and listed newest first."""
        payload = {"budget": 1000, "items": [{"sku": "GSK-203", "quantity": 5}]}
        first = client.post("/api/restocking-orders", json=payload).json()
        second = client.post("/api/restocking-orders", json=payload).json()
        assert second["order_number"] == "RST-0002"

        listed = client.get("/api/restocking-orders").json()
        assert [o["id"] for o in listed] == [second["id"], first["id"]]

        saved = json.loads(isolated_restocking_orders.read_text())
        assert [o["id"] for o in saved] == [first["id"], second["id"]]

    def test_restocking_order_over_budget(self, client):
        """Test that an order costing more than the budget is rejected."""
        payload = {"budget": 10, "items": [{"sku": "MTR-304", "quantity": 1}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"]
        assert client.get("/api/restocking-orders").json() == []

    def test_restocking_order_unknown_sku(self, client):
        """Test that an order with an unknown SKU is rejected."""
        payload = {"budget": 1000, "items": [{"sku": "NOPE-999", "quantity": 1}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "NOPE-999" in response.json()["detail"]

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_restocking_order_invalid_quantity(self, client, quantity):
        """Test that zero or negative quantities fail validation."""
        payload = {"budget": 1000, "items": [{"sku": "GSK-203", "quantity": quantity}]}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 422

    def test_restocking_order_requires_items(self, client):
        """Test that an order with no items fails validation."""
        response = client.post("/api/restocking-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 422
