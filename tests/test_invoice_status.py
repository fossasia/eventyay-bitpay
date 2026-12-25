import json
from unittest.mock import MagicMock, patch

from eventyay.base.models import OrderPayment
from eventyay_bitpay.views import process_invoice


@patch("eventyay_bitpay.views.BitPay")
@patch("eventyay_bitpay.views.transaction.atomic")
def test_expired_and_invalid_status_marks_pending_payment_failed(mock_atomic, mock_bitpay):
    mock_atomic.return_value.__enter__ = MagicMock(return_value=None)
    mock_atomic.return_value.__exit__ = MagicMock(return_value=False)

    for status in ("expired", "invalid"):
        src = {"status": status, "amount": "10.00"}
        mock_bitpay.return_value.client.get_invoice.return_value = src

        order = MagicMock()
        payment = MagicMock(state=OrderPayment.PAYMENT_STATE_PENDING, local_id=1, provider="bitpay", order=order)
        resp = process_invoice(order, payment, "inv-123")

        assert resp.status_code == 200
        assert payment.state == OrderPayment.PAYMENT_STATE_FAILED
        assert payment.info == json.dumps(src)
        payment.save.assert_called_once()
