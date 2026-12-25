from pathlib import Path


def test_bitpay_redirect_allowlists_session_keys():
    src = Path(__file__).resolve().parent.parent / "eventyay_bitpay" / "views.py"
    text = src.read_text(encoding="utf-8")
    assert 'ALLOWED_REDIRECT_SESSION_KEYS = frozenset({"payment_bitpay_order_secret"})' in text
    assert "if k in ALLOWED_REDIRECT_SESSION_KEYS:" in text
