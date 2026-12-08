import re


def parse_promotion(text):
    """
    Parse common supermarket promotion formats.
    Returns a structured dictionary.
    """

    text = text.lower().strip()

    # Pattern 1: Buy 2 Get 1 Free
    match = re.search(
        r"buy\s+(\d+)\s+get\s+(\d+)\s+free",
        text
    )

    if match:
        return {
            "type": "buy_n_get_m",
            "buy": int(match.group(1)),
            "get": int(match.group(2))
        }

    # Pattern 2: 20% off
    match = re.search(
        r"(\d+(?:\.\d+)?)\s*%\s*off",
        text
    )

    if match:
        return {
            "type": "percent_off",
            "discount": float(match.group(1))
        }

    # Pattern 3: 2 for €5
    match = re.search(
        r"(\d+)\s+for\s+[€]\s*(\d+(?:\.\d+)?)",
        text
    )

    if match:
        return {
            "type": "bundle_price",
            "quantity": int(match.group(1)),
            "price": float(match.group(2))
        }

    return {
        "type": "unsupported",
        "original_text": text
    }


if __name__ == "__main__":

    promotions = [
        "Buy 2 Get 1 Free",
        "20% off",
        "2 for €5",
        "Special weekend offer"
    ]

    for promotion in promotions:
        result = parse_promotion(promotion)

        print(f"\nPromotion: {promotion}")
        print("Result:", result)