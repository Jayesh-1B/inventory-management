"""
Tests for restocking order API endpoints.
"""
from datetime import datetime

import pytest

# conftest.py already inserted the server directory on sys.path at import time.
from mock_data import restock_orders


@pytest.fixture(autouse=True)
def isolate_restock_orders():
    """Reset the in-memory restock order store around every test in this module.

    main.py holds a reference to this exact list object via
    `from mock_data import restock_orders`, so it MUST be mutated in place.
    Rebinding (restock_orders = []) would only rebind this module's name while
    the app kept appending to the original list.

    Clearing on both sides is deliberate: the setup clear gives each test a known
    starting state regardless of what ran before it, and the teardown clear stops
    this module from leaking submitted orders into the rest of the session. The
    order id and order_number are derived from len(restock_orders), so without
    this the sequence assertions below would depend on test execution order.
    """
    restock_orders.clear()
    yield
    restock_orders.clear()


class TestRestockOrderEndpoints:
    """Test suite for restocking order endpoints."""

    def test_get_all_restock_orders_empty(self, client):
        """Test getting restock orders when none have been submitted."""
        response = client.get("/api/restock-orders")
        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 0

    def test_create_restock_order(self, client):
        """Test submitting a restocking order."""
        response = client.post("/api/restock-orders", json={
            "budget": 5100,
            "items": [
                {"item_sku": "FLT-405", "quantity": 150},
                {"item_sku": "GSK-203", "quantity": 100}
            ]
        })
        assert response.status_code == 200

        data = response.json()
        assert "id" in data
        assert "order_number" in data
        assert "items" in data
        assert "budget" in data
        assert "total_cost" in data
        assert "lead_time_days" in data
        assert "submitted_date" in data
        assert "expected_delivery" in data
        assert "status" in data

        assert data["status"] == "Submitted"
        assert data["order_number"].startswith("RST-")
        assert len(data["items"]) == 2

    def test_created_order_appears_in_get(self, client):
        """Test that a submitted order is returned by the list endpoint."""
        create_response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "FLT-405", "quantity": 150}]
        })
        assert create_response.status_code == 200
        created = create_response.json()

        response = client.get("/api/restock-orders")
        assert response.status_code == 200

        data = response.json()
        assert len(data) == 1
        assert data[0]["id"] == created["id"]
        assert data[0]["order_number"] == created["order_number"]

    def test_restock_order_line_item_structure(self, client):
        """Test that restock order line items have proper structure."""
        response = client.post("/api/restock-orders", json={
            "budget": 5000,
            "items": [{"item_sku": "BRG-102", "quantity": 20}]
        })
        data = response.json()

        for item in data["items"]:
            assert "item_sku" in item
            assert "item_name" in item
            assert "quantity" in item
            assert "unit_cost" in item
            assert "line_total" in item
            assert "lead_time_days" in item
            assert isinstance(item["quantity"], int)
            assert isinstance(item["unit_cost"], (int, float))
            assert isinstance(item["line_total"], (int, float))
            assert isinstance(item["lead_time_days"], int)

    def test_restock_order_line_total_calculation(self, client):
        """Test that line totals and the order total are calculated correctly."""
        response = client.post("/api/restock-orders", json={
            "budget": 10000,
            "items": [
                {"item_sku": "FLT-405", "quantity": 150},
                {"item_sku": "CTL-330", "quantity": 10}
            ]
        })
        data = response.json()

        for item in data["items"]:
            calculated = item["quantity"] * item["unit_cost"]
            assert abs(item["line_total"] - calculated) < 0.01

        calculated_total = sum(item["line_total"] for item in data["items"])
        assert abs(data["total_cost"] - calculated_total) < 0.01

    def test_restock_order_pricing_comes_from_forecast(self, client):
        """Test that unit cost and item name are looked up server-side.

        The create request only carries item_sku and quantity, so the client
        cannot influence pricing. This cross-validates the submitted order
        against /api/demand.
        """
        forecast_response = client.get("/api/demand")
        forecasts = {f["item_sku"]: f for f in forecast_response.json()}

        response = client.post("/api/restock-orders", json={
            "budget": 10000,
            "items": [
                {"item_sku": "PSU-501", "quantity": 20},
                {"item_sku": "SNR-420", "quantity": 20}
            ]
        })
        data = response.json()

        for item in data["items"]:
            forecast = forecasts[item["item_sku"]]
            assert item["unit_cost"] == forecast["unit_cost"]
            assert item["item_name"] == forecast["item_name"]
            assert item["lead_time_days"] == forecast["lead_time_days"]

    def test_restock_order_lead_time_is_max(self, client):
        """Test that order lead time is the maximum across line items."""
        # FLT-405 has a 7 day lead time, MTR-304 has 45
        response = client.post("/api/restock-orders", json={
            "budget": 10000,
            "items": [
                {"item_sku": "FLT-405", "quantity": 10},
                {"item_sku": "MTR-304", "quantity": 1}
            ]
        })
        data = response.json()

        item_lead_times = [item["lead_time_days"] for item in data["items"]]
        assert data["lead_time_days"] == max(item_lead_times)
        assert data["lead_time_days"] == 45

    def test_restock_order_expected_delivery(self, client):
        """Test that expected delivery is the submit date plus the lead time."""
        response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "VLV-506", "quantity": 1}]
        })
        data = response.json()

        # Assert the relationship rather than absolute dates, since the handler
        # stamps the order with datetime.now()
        submitted = datetime.fromisoformat(data["submitted_date"])
        expected = datetime.fromisoformat(data["expected_delivery"])
        assert (expected - submitted).days == data["lead_time_days"]

        assert "T" in data["submitted_date"]
        assert "T" in data["expected_delivery"]

    def test_restock_order_numbers_are_sequential(self, client):
        """Test that order numbers increment across submissions."""
        payload = {
            "budget": 1000,
            "items": [{"item_sku": "FLT-405", "quantity": 1}]
        }

        first = client.post("/api/restock-orders", json=payload).json()
        second = client.post("/api/restock-orders", json=payload).json()

        year = datetime.now().year
        assert first["order_number"] == f"RST-{year}-0001"
        assert second["order_number"] == f"RST-{year}-0002"
        assert first["id"] == "1"
        assert second["id"] == "2"

    def test_restock_order_records_budget(self, client):
        """Test that the submitted budget is recorded on the order."""
        response = client.post("/api/restock-orders", json={
            "budget": 7250.50,
            "items": [{"item_sku": "FLT-405", "quantity": 10}]
        })
        data = response.json()

        assert data["budget"] == 7250.50

    def test_create_restock_order_unknown_sku(self, client):
        """Test submitting an order for a SKU that has no forecast."""
        response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "nonexistent-999", "quantity": 1}]
        })
        assert response.status_code == 400

        data = response.json()
        assert "detail" in data
        assert "not found" in data["detail"].lower()

    def test_create_restock_order_unknown_sku_is_not_stored(self, client):
        """Test that a rejected order is not added to the store."""
        client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "nonexistent-999", "quantity": 1}]
        })

        response = client.get("/api/restock-orders")
        assert len(response.json()) == 0

    def test_create_restock_order_empty_items(self, client):
        """Test that an order with no line items is rejected."""
        response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": []
        })
        assert response.status_code == 422

    def test_create_restock_order_zero_quantity(self, client):
        """Test that a zero quantity line item is rejected."""
        response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "FLT-405", "quantity": 0}]
        })
        assert response.status_code == 422

    def test_create_restock_order_negative_quantity(self, client):
        """Test that a negative quantity line item is rejected."""
        response = client.post("/api/restock-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "FLT-405", "quantity": -5}]
        })
        assert response.status_code == 422

    def test_create_restock_order_missing_budget(self, client):
        """Test that an order without a budget is rejected."""
        response = client.post("/api/restock-orders", json={
            "items": [{"item_sku": "FLT-405", "quantity": 1}]
        })
        assert response.status_code == 422

    def test_create_restock_order_does_not_enforce_budget(self, client):
        """Test that an order costing more than its budget is still accepted.

        The budget is recorded as metadata only. Enforcing it server-side would
        couple this endpoint to the client's recommendation algorithm and create
        a rejection path the UI can never trigger. This test documents that
        choice so it is not "fixed" by accident.
        """
        response = client.post("/api/restock-orders", json={
            "budget": 1,
            "items": [{"item_sku": "MTR-304", "quantity": 10}]
        })
        assert response.status_code == 200

        data = response.json()
        assert data["total_cost"] > data["budget"]
