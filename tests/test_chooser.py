"""Tests of the Mistral checking logic, with a scripted model: no GPU or download needed."""
import pandas as pd

from llm.chooser import MistralChooser, build_messages, check_order, few_shot_examples, parse_label
from llm.pipeline import compare
from llm.retrieval import ProductIndex, TfidfEmbedder


class ScriptedChooser(MistralChooser):
    """MistralChooser whose answers come from a function of the candidate text."""

    def __init__(self, judge, max_checks=3):
        self.judge = judge            # product line -> raw model answer
        self.examples = few_shot_examples()
        self.max_checks = max_checks
        self.trace = []
        self.calls = 0

    def ask(self, turns):
        self.calls += 1
        product = turns[-1]["content"].split("Product B: ", 1)[1].split("\n", 1)[0]
        return self.judge(product)


def candidates():
    return pd.DataFrame({"name": ["Lait Noisettes Entières", "Lait UHT demi écrémé", "Lait demi-écrémé"],
                         "brand": ["", "Auchan", ""], "size": ["5x100g", "1l", "6x1l"]})


def test_few_shot_prompt_matches_the_evaluation():
    examples = few_shot_examples()
    assert [label for _, _, label in examples] == [0, 1, 2]          # one tuning pair per label
    turns = build_messages("lait demi-écrémé 1l", candidates().iloc[1], examples)
    assert [t["role"] for t in turns] == ["user", "assistant"] * 3 + ["user"]
    assert turns[0]["content"].startswith("You compare two grocery products")
    assert turns[-1]["content"] == ("Product A: lait demi-écrémé 1l\n"
                                    "Product B: Lait UHT demi écrémé | brand: Auchan | size: 1l\nAnswer:")


def test_parse_label():
    assert [parse_label(a) for a in ["2", " 0 (d", "Answer: 1", "yes"]] == [2, 0, 1, None]


def test_requested_size_is_checked_first():
    assert check_order("lait demi-écrémé 1l", candidates()) == [1, 0, 2]
    assert check_order("lait", candidates()) == [0, 1, 2]           # no size: similarity order


def test_first_accepted_candidate_is_kept_and_traced():
    chooser = ScriptedChooser(lambda product: "0" if "Noisettes" in product else "2")
    assert chooser.choose("lait demi-écrémé", candidates()) == 1    # chocolate rejected, milk kept
    assert [(c["answer"], c["kept"]) for c in chooser.trace] == [(0, False), (2, True)]


def test_all_rejected_means_not_found_and_checks_are_capped():
    chooser = ScriptedChooser(lambda product: "0", max_checks=2)
    assert chooser.choose("eau", candidates()) is None
    assert chooser.calls == 2


def test_unusable_answer_counts_as_a_rejection():
    chooser = ScriptedChooser(lambda product: "I think so")
    assert chooser.choose("lait", candidates()) is None


def test_compare_records_the_checks():
    catalog = pd.DataFrame({
        "shop": ["auchan", "auchan", "luxcaddy"], "reference": ["1", "2", "3"],
        "name": ["Lait Noisettes Entières 5x100g", "Lait UHT demi écrémé 1l", "Lait demi-écrémé"],
        "brand": ["", "", ""], "size": ["5x100g", "1l", "1 l"], "price": [11.96, 1.25, 1.75],
        "unit_price": [23.92, 1.25, 1.75], "unit": ["kg", "l", "l"]})
    catalog["product_id"], catalog["url"] = catalog["shop"] + "-" + catalog["reference"], ""
    index = ProductIndex.build(catalog, TfidfEmbedder(dims=4))
    chooser = ScriptedChooser(lambda product: "0" if "Noisettes" in product else "2")
    result = compare("lait demi-écrémé", index, k=2, min_score=0.0, chooser=chooser)
    assert result["chosen_by"] == "Mistral 7B 4-bit"
    assert result["lines"][0]["shops"]["auchan"]["product_id"] == "auchan-2"
    assert any(not c["kept"] for c in result["lines"][0]["checks"]["auchan"]) or \
        result["lines"][0]["checks"]["auchan"][0]["kept"]
