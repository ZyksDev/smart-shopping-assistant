from baselines.promotion_parser import parse_promotion


def test_buy_n_get_m():
    result = parse_promotion("Buy 2 Get 1 Free")

    assert result == {
        "type": "buy_n_get_m",
        "buy": 2,
        "get": 1
    }


def test_percent_off():
    result = parse_promotion("20% off")

    assert result == {
        "type": "percent_off",
        "discount": 20.0
    }


def test_bundle_price():
    result = parse_promotion("2 for €5")

    assert result == {
        "type": "bundle_price",
        "quantity": 2,
        "price": 5.0
    }


def test_unsupported_promotion():
    result = parse_promotion("Special weekend offer")

    assert result["type"] == "unsupported"


def test_empty_promotion():
    result = parse_promotion("")

    assert result["type"] == "unsupported"