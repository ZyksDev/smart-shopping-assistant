"""Tests of the Mistral chooser logic, with a fake model: no GPU or download needed."""
import pandas as pd

from llm.chooser import MistralChooser, build_prompt, parse_choice
from llm.pipeline import compare
from llm.retrieval import ProductIndex, TfidfEmbedder


class FakeChooser(MistralChooser):
    """MistralChooser with a scripted answer instead of the model."""

    def __init__(self, answers):
        self.answers = answers  # item text -> raw model answer
        self.prompts = []

    def ask(self, prompt):
        self.prompts.append(prompt)
        item = prompt.split("Item: ", 1)[1].split("\n", 1)[0]
        return self.answers.get(item, "1")


def candidates():
    return pd.DataFrame({"name": ["Jus de Carottes", "Purée de Carottes 800g"],
                         "brand": ["Bio", ""], "size": ["1 l", "800g"]})


def test_prompt_numbers_the_candidates():
    prompt = build_prompt("purée de carottes", candidates())
    assert "Item: purée de carottes" in prompt
    assert "1. Jus de Carottes | brand: Bio | size: 1 l" in prompt
    assert "2. Purée de Carottes 800g | size: 800g" in prompt


def test_parse_choice():
    assert parse_choice("2", 5) == 2
    assert parse_choice(" 0 (none)", 5) == 0
    assert parse_choice("7", 5) is None
    assert parse_choice("none", 5) is None


def test_choose_maps_answers_to_positions():
    chooser = FakeChooser({"purée de carottes": "2", "lait": "0", "eau": "I am not sure"})
    assert chooser.choose("purée de carottes", candidates()) == 1   # second row
    assert chooser.choose("lait", candidates()) is None             # none matches
    assert chooser.choose("eau", candidates()) == 0                 # unusable -> most similar


def test_compare_uses_the_chooser():
    catalog = pd.DataFrame({
        "shop": ["auchan", "auchan", "luxcaddy"], "reference": ["1", "2", "3"],
        "name": ["Jus de Carottes 1l", "Purée de Carottes 800g", "Purée de carottes"],
        "brand": ["", "", ""], "size": ["1l", "800g", "800 g"], "price": [1.5, 2.0, 2.4],
        "unit_price": [1.5, 2.5, 3.0], "unit": ["l", "kg", "kg"]})
    catalog["product_id"], catalog["url"] = catalog["shop"] + "-" + catalog["reference"], ""
    index = ProductIndex.build(catalog, TfidfEmbedder(dims=4))
    chooser = FakeChooser({})
    chooser.choose = lambda text, cands: int(cands.index[cands["name"].str.startswith("Purée")][0])
    result = compare("purée de carottes 800g", index, k=2, min_score=0.0, chooser=chooser)
    assert result["chosen_by"] == "Mistral 7B 4-bit"
    assert result["lines"][0]["shops"]["auchan"]["product_id"] == "auchan-2"
