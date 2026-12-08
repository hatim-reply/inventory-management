"""
Tests for purchase order API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_purchase_orders():
    """Restore the in-memory purchase orders after each test.

    The endpoints append to a module-level list, so without this a PO created
    in one test would make later tests see a 409 or an unexpected "View PO".
    The list is mutated in place because main and mock_data share it.
    """
    saved = list(main.purchase_orders)
    yield
    main.purchase_orders[:] = saved


def _valid_po(backlog_item_id="1", **overrides):
    body = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supply",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2026-12-22",
        "notes": "Rush order",
    }
    body.update(overrides)
    return body


class TestPurchaseOrderEndpoints:
    """Test suite for purchase-order-related endpoints."""

    def test_create_purchase_order(self, client):
        """Test creating a purchase order for a backlog item."""
        response = client.post("/api/purchase-orders", json=_valid_po())
        assert response.status_code == 201

        po = response.json()
        assert po["id"].startswith("PO-")
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Supply"
        assert po["quantity"] == 350
        assert abs(po["unit_cost"] - 12.5) < 0.01
        assert po["expected_delivery_date"] == "2026-12-22"
        assert po["status"] == "Pending"
        assert po["notes"] == "Rush order"
        assert len(po["created_date"]) == 10  # YYYY-MM-DD

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching the PO that was created for a backlog item."""
        created = client.post("/api/purchase-orders", json=_valid_po()).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_nonexistent_purchase_order(self, client):
        """Test fetching a PO for a backlog item that has none."""
        response = client.get("/api/purchase-orders/nonexistent-999")
        assert response.status_code == 404

        data = response.json()
        assert "not found" in data["detail"].lower()

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """Test that a PO cannot reference a backlog item that doesn't exist."""
        response = client.post("/api/purchase-orders", json=_valid_po("nonexistent-999"))
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_duplicate_purchase_order(self, client):
        """Test that a backlog item can only have one purchase order."""
        assert client.post("/api/purchase-orders", json=_valid_po()).status_code == 201

        response = client.post("/api/purchase-orders", json=_valid_po())
        assert response.status_code == 409
        assert "detail" in response.json()

    @pytest.mark.parametrize("field,value", [
        ("supplier_name", ""),
        ("quantity", 0),
        ("quantity", -5),
        ("unit_cost", 0),
        ("expected_delivery_date", "not-a-date"),
    ])
    def test_create_purchase_order_invalid_input(self, client, field, value):
        """Test that invalid PO fields are rejected."""
        response = client.post("/api/purchase-orders", json=_valid_po(**{field: value}))
        assert response.status_code == 422

    def test_backlog_reports_purchase_order(self, client):
        """Test that the backlog exposes the PO so "View PO" survives a reload."""
        before = {b["id"]: b for b in client.get("/api/backlog").json()}
        assert before["1"]["has_purchase_order"] is False
        assert before["1"]["purchase_order_id"] is None

        po = client.post("/api/purchase-orders", json=_valid_po()).json()

        after = {b["id"]: b for b in client.get("/api/backlog").json()}
        assert after["1"]["has_purchase_order"] is True
        assert after["1"]["purchase_order_id"] == po["id"]
        # Other backlog items are unaffected.
        for item_id, item in after.items():
            if item_id != "1":
                assert item["purchase_order_id"] is None
