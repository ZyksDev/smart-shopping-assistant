
import re


def parse_promotion(text):
    """
    Parse common supermarket promotion formats.
    Returns a structured dictionary.
    """

    text = text.lower().strip()

    # Pattern 1: Buy 2 Get 1 Free (2+1 gratuit)
    match = re.search(
        r"buy\s+(\d+)\s+get\s+(\d+)\s+free|(\d+)\s*\+\s*(\d+)\s*gratuit",
        text
    )

    if match:
        if match.group(1):
            buy = int(match.group(1))
            free = int(match.group(2))
        else:
            buy = int(match.group(3))
            free = int(match.group(4))

        return {
            "type": "buy_n_get_m",
            "buy": buy,
            "free": free
        }

    # Pattern 2: 30% off the 2nd item (-30% sur le 2e)
    match = re.search(
        r"-(\d+(?:[.,]\d+)?)\s*%\s*sur\s+le\s+(\d+)(?:er|e|ème)?",
        text
    )

    if match:
        return {
            "type": "percent_off_nth",
            "nth": int(match.group(2)),
            "percent": float(match.group(1).replace(",", "."))
        }

    # Pattern 3: 20% off
    match = re.search(
        r"(\d+(?:[.,]\d+)?)\s*%\s*off",
        text
    )

    if match:
        return {
            "type": "percent_off",
            "percent": float(match.group(1).replace(",", "."))
        }

    # Pattern 4: 3 for 5€ (3 pour 5€)
    match = re.search(
        r"(\d+)\s*(?:for|pour)\s*(?:€\s*)?([\d.,]+)\s*€?",
        text
    )

    if match:
        return {
            "type": "bundle_price",
            "quantity": int(match.group(1)),
            "price": float(match.group(2).replace(",", "."))
        }

    # No supported promotion pattern
    return {
        "type": "none"
    }


if __name__ == "__main__":

    promotions = [
        "Buy 2 Get 1 Free",
        "2+1 gratuit",
        "20% off",
        "-30% sur le 2e",
        "2 for €5",
        "3 pour 5€",
        "Special weekend offer"
    ]

    for promotion in promotions:
        result = parse_promotion(promotion)

        print(f"\nPromotion: {promotion}")
        print("Result:", result)
