import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.http import HttpResponse
from django.test import RequestFactory
from django.utils.timezone import now
from django_scopes import scope
from eventyay.base.models import (
    Event,
    LogEntry,
    Order,
    OrderPayment,
    OrderRefund,
    Organizer,
)

from eventyay_bitpay import views
from eventyay_bitpay.payment import BitPay


@pytest.fixture
def stub_transaction(monkeypatch):
    monkeypatch.setattr(
        "eventyay_bitpay.payment.transaction", SimpleNamespace(atomic=nullcontext)
    )


@pytest.fixture
def order(stub_transaction):
    order = Order()
    order.all_logentries = Mock()
    return order


@pytest.mark.parametrize("record_type", [OrderPayment, OrderRefund])
def test_shred_payment_and_refund_info(record_type, order):
    kept = {"id": "invoice-123", "status": "confirmed", "amount": 10, "currency": "EUR"}
    record = record_type()
    record.info_data = {
        **kept,
        "token": "token-123",
        "buyer": {"name": "Test Buyer", "email": "buyer@example.test"},
    }
    record.order = order
    record.save = Mock()
    record.refresh_from_db = Mock()
    order.all_logentries.return_value.filter.return_value.exclude.return_value = []

    BitPay(event=Mock(organizer=1)).shred_payment_info(record)

    assert record.info_data == {**kept, "token": "█", "buyer": "█"}
    record.save.assert_called_once_with(update_fields=["info"])


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {
                "id": "invoice-123",
                "status": "confirmed",
                "buyerFields": {"buyerEmail": "buyer@example.test"},
            },
            {"id": "invoice-123", "status": "confirmed", "buyerFields": "█"},
        ),
        (
            {
                "event": {
                    "code": 1005,
                    "name": "invoice_confirmed",
                    "email": "buyer@example.test",
                },
                "data": {
                    "id": "invoice-123",
                    "price": 10,
                    "currency": "EUR",
                    "token": "token-123",
                },
                "email": "buyer@example.test",
            },
            {
                "event": {"code": 1005, "name": "invoice_confirmed", "email": "█"},
                "data": {
                    "id": "invoice-123",
                    "price": 10,
                    "currency": "EUR",
                    "token": "█",
                },
                "email": "█",
            },
        ),
        ({"data": "buyer@example.test"}, {"data": {}}),
        (["buyer@example.test"], {}),
    ],
    ids=["standard", "extended", "malformed-envelope", "malformed-payload"],
)
def test_shred_webhook_log(payload, expected, order):
    entry = LogEntry(data=json.dumps(payload))
    entry.save = Mock()
    order.all_logentries.return_value.filter.return_value.exclude.return_value = [entry]
    payment = OrderPayment()
    payment.order = order
    payment.save = Mock()
    payment.refresh_from_db = Mock()

    BitPay(event=Mock(organizer=1)).shred_payment_info(payment)

    assert json.loads(entry.data) == expected
    assert entry.shredded
    entry.save.assert_called_once_with(update_fields=["data", "shredded"])
    order.all_logentries.return_value.filter.assert_called_once_with(
        action_type="eventyay_bitpay.event"
    )

    BitPay(event=Mock(organizer=1)).shred_payment_info(payment)
    assert json.loads(entry.data) == expected


@pytest.mark.parametrize(
    "info", ['["buyer@example.test"]', "invalid buyer@example.test"]
)
def test_shred_malformed_payment_info(info, order):
    payment = OrderPayment(order=order, info=info)
    payment.save = Mock()
    payment.refresh_from_db = Mock()
    order.all_logentries.return_value.filter.return_value.exclude.return_value = []

    BitPay(event=Mock(organizer=1)).shred_payment_info(payment)

    assert payment.info_data == {}


def test_malformed_log_does_not_stop_the_scrub(order):
    malformed = LogEntry(data="invalid buyer@example.test")
    following = LogEntry(
        data='{"buyerEmail": "buyer@example.test", "id": "invoice-123"}'
    )
    for entry in (malformed, following):
        entry.save = Mock()
    order.all_logentries.return_value.filter.return_value.exclude.return_value = [
        malformed,
        following,
    ]
    payment = OrderPayment(order=order)
    payment.save = Mock()
    payment.refresh_from_db = Mock()

    BitPay(event=Mock(organizer=1)).shred_payment_info(payment)

    assert json.loads(malformed.data) == {}
    assert json.loads(following.data) == {"buyerEmail": "█", "id": "invoice-123"}
    assert malformed.shredded and following.shredded


def test_new_webhook_logs_preserve_only_safe_values(monkeypatch):
    event = Mock()
    order = Mock(event=event, is_anonymized=True)
    payment = Mock()
    select_related = Mock()
    select_related.return_value.get.return_value = SimpleNamespace(
        order=order, payment=payment
    )
    monkeypatch.setattr(
        views.ReferencedBitPayObject.objects, "select_related", select_related
    )
    process_invoice = Mock(return_value=HttpResponse())
    monkeypatch.setattr(views, "process_invoice", process_invoice)
    payload = {
        "data": {
            "id": "invoice-123",
            "status": {"email": "buyer@example.test"},
            "paymentTotals": {
                "BTC": 1250,
                "USDC_m": 100,
                "buyer@example.test": 4,
                "ETH": ["private"],
            },
        },
        "event": {"code": 1005, "name": {"email": "buyer@example.test"}},
    }
    request = RequestFactory().post(
        "/webhook/", payload, content_type="application/json"
    )
    request.event = event

    assert views.webhook(request).status_code == 200

    order.log_action.assert_called_once_with(
        "eventyay_bitpay.event",
        data={
            "data": {
                "id": "invoice-123",
                "status": "█",
                "paymentTotals": {"BTC": 1250, "USDC_m": 100},
            },
            "event": {"code": 1005, "name": "█"},
        },
    )
    process_invoice.assert_called_once_with(order, payment, "invoice-123")


@pytest.mark.django_db
def test_scrub_uses_latest_stored_payment_details():
    organizer = Organizer.objects.create(name="Organizer", slug="organizer")
    event = Event.objects.create(
        organizer=organizer, name="Event", slug="event", date_from=now()
    )
    with scope(organizer=organizer, event=event):
        order = Order.objects.create(event=event, total=10, expires=now())
        payment = order.payments.create(
            provider="bitpay",
            state=OrderPayment.PAYMENT_STATE_PENDING,
            amount=10,
            info='{"id": "invoice-123", "status": "paid", "email": "buyer@example.test"}',
        )
        OrderPayment.objects.filter(pk=payment.pk).update(
            info='{"id": "invoice-123", "status": "confirmed", "email": "buyer@example.test"}'
        )

        BitPay(event=event).shred_payment_info(payment)

        payment.refresh_from_db()
        assert payment.info_data == {
            "id": "invoice-123",
            "status": "confirmed",
            "email": "█",
        }
