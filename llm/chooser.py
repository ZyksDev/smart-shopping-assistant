"""Mistral checks the FAISS candidates one by one (issues #101, #111).

For one shopping-list item and one shop, the candidates are checked in order:
the package size the item asks for first, then by similarity. For each one,
Mistral answers the question evaluated in `evaluation/llm_matching_eval.ipynb`,
with the same few-shot prompt: 0 = not equivalent, 1 = same product,
2 = equivalent product (precision 0.93 on the 100 annotated test pairs).
The first candidate answered 1 or 2 is kept. When every checked candidate is
rejected, the item counts as not found in that shop.

Needs a GPU (Google Colab T4): see `app/app_demo.ipynb`.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from llm.catalog import ROOT, parse_size

DEFAULT_MODEL = "unsloth/mistral-7b-instruct-v0.3-bnb-4bit"  # Mistral 7B Instruct v0.3, 4-bit (NF4)
TUNING_PAIRS = ROOT / "data" / "product_matching_tuning.csv"

# Same instructions as evaluation/llm_matching_eval.ipynb
INSTRUCTIONS = """You compare two grocery products sold by two Luxembourg shops.
Answer with one digit only:
0 = not equivalent: different products or incompatible variants (a different flavour, type or use).
1 = same product: same brand, same variant and same size.
2 = equivalent product: same product type and essential characteristics, but a different brand and/or a similar package size.
A 1 L package is not the same product as a 6 x 1 L package."""


def describe(name, brand=None, unit=None) -> str:
    parts = [str(name)]
    if isinstance(brand, str) and brand.strip():
        parts.append(f"brand: {brand}")
    if isinstance(unit, str) and unit.strip():
        parts.append(f"size: {unit}")
    return " | ".join(parts)


def pair_text(first: str, second: str) -> str:
    return f"Product A: {first}\nProduct B: {second}"


def few_shot_examples(path: Path = TUNING_PAIRS) -> list[tuple[str, str, int]]:
    """One tuning pair per label, as in the evaluation (never a test pair)."""
    if not Path(path).exists():
        return []
    tuning = pd.read_csv(path)
    examples = []
    for label in (0, 1, 2):
        rows = tuning[tuning["label"] == label]
        if len(rows):
            row = rows.iloc[0]
            examples.append((describe(row["query"], row["query_brand"], row["query_unit"]),
                             describe(row["candidate"], row["candidate_brand"], row["candidate_unit"]), label))
    return examples


def build_messages(item_text: str, candidate, examples) -> list[dict]:
    """Few-shot chat: the examples as earlier turns, then the item against one candidate."""
    turns = []
    for i, (first, second, label) in enumerate(examples):
        prefix = INSTRUCTIONS + "\n\n" if i == 0 else ""
        turns.append({"role": "user", "content": prefix + pair_text(first, second) + "\nAnswer:"})
        turns.append({"role": "assistant", "content": str(label)})
    prefix = "" if examples else INSTRUCTIONS + "\n\n"
    product = describe(candidate["name"], candidate.get("brand"), candidate.get("size"))
    turns.append({"role": "user", "content": prefix + pair_text(describe(item_text), product) + "\nAnswer:"})
    return turns


def parse_label(answer: str) -> int | None:
    """First digit 0, 1 or 2 in the answer; None when the model answers something else."""
    match = re.search(r"[012]", answer)
    return int(match.group()) if match else None


def check_order(item_text: str, candidates: pd.DataFrame) -> list[int]:
    """Positions to check: the requested package size first, then by similarity."""
    positions = list(range(len(candidates)))
    wanted, unit = parse_size(item_text)
    if not wanted:
        return positions

    def same_size(position: int) -> bool:
        row = candidates.iloc[position]
        size, size_unit = parse_size(row["size"] or row["name"])
        return bool(size) and size_unit == unit and abs(size - wanted) <= 0.1 * wanted

    return sorted(positions, key=lambda p: not same_size(p))  # stable: similarity order kept in each group


class MistralChooser:
    """Loads Mistral 7B 4-bit once, then checks the candidates of each item and shop."""

    name = "Mistral 7B 4-bit"

    def __init__(self, model_name: str = DEFAULT_MODEL, max_checks: int = 3):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(model_name, device_map="auto")
        self.examples = few_shot_examples()
        self.max_checks = max_checks
        self.trace: list[dict] = []

    def ask(self, turns: list[dict]) -> str:
        inputs = self.tokenizer.apply_chat_template(turns, add_generation_prompt=True, return_dict=True,
                                                    return_tensors="pt").to(self.model.device)
        with self.torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=4, do_sample=False,
                                         pad_token_id=self.tokenizer.eos_token_id)
        return self.tokenizer.decode(output[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)

    def choose(self, item_text: str, candidates: pd.DataFrame) -> int | None:
        """Row position (0-based) of the first candidate Mistral accepts; None when it rejects them all.

        `self.trace` keeps what was checked, for the front end.
        """
        self.trace = []
        for position in check_order(item_text, candidates)[: self.max_checks]:
            row = candidates.iloc[position]
            answer = self.ask(build_messages(item_text, row, self.examples))
            label = parse_label(answer)
            kept = label in (1, 2)
            name, size = str(row["name"]), str(row["size"] or "")
            shown = name if size.replace(" ", "").lower() in name.replace(" ", "").lower() else f"{name} {size}"
            self.trace.append({"product": shown,
                               "answer": label if label is not None else answer.strip()[:12], "kept": kept})
            if kept:
                return position
        return None
