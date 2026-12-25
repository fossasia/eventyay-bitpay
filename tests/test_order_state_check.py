from pathlib import Path


def test_bitpay_webhook_checks_payment_state_not_order_state():
    src = Path(__file__).resolve().parent.parent / "eventyay_bitpay" / "views.py"
    text = src.read_text(encoding="utf-8")
    assert "order.state" not in text
    assert "elif payment.state == OrderPayment.PAYMENT_STATE_CONFIRMED:" in text
