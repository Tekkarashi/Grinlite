from shop.rates import load_rates


def test_usd_rate_available():
    assert "USD" in load_rates()
