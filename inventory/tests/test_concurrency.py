import threading
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from accounts.models import User
from inventory.models import (
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    StockLevel,
    Supplier,
    Warehouse,
)


@skipUnless(connection.vendor == "postgresql", "Row locking needs PostgreSQL (CI uses it).")
class ConcurrentReceiptTests(TransactionTestCase):
    """Two admins press "receive" on the same approved order at the same moment."""

    def setUp(self):
        self.admin = User.objects.create_user(
            "boss", "boss@example.com", "Str0ngPass!23", role=User.Role.ADMIN
        )
        owner = User.objects.create_user("alice", "alice@example.com", "Str0ngPass!23")
        supplier = Supplier.objects.create(name="Acme", email="a@acme.example")
        warehouse = Warehouse.objects.create(name="Main", code="MAIN", city="Joburg")
        product = Product.objects.create(
            sku="WIDGET-1", name="Widget", category="Hardware", unit_price="10.00"
        )
        product.suppliers.add(supplier)
        self.stock = StockLevel.objects.create(product=product, warehouse=warehouse, quantity=3)
        self.order = PurchaseOrder.objects.create(
            supplier=supplier, warehouse=warehouse, created_by=owner
        )
        PurchaseOrderItem.objects.create(
            order=self.order, product=product, quantity=10, unit_cost="2.50"
        )
        self.order.approve()

    def test_simultaneous_receives_add_stock_exactly_once(self):
        url = f"/api/purchase-orders/{self.order.pk}/receive/"
        start_together = threading.Barrier(2)
        outcomes = []

        def receive():
            try:
                client = APIClient()
                client.force_authenticate(self.admin)
                start_together.wait(timeout=10)
                outcomes.append(client.post(url).status_code)
            except Exception as exc:  # surface thread failures in the assertion below
                outcomes.append(repr(exc))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=receive) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(sorted(outcomes, key=str), [200, 409])
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 13)  # 3 + 10, never 23
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, PurchaseOrder.Status.RECEIVED)
