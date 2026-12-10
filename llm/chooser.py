"""Mistral chooses the product among the FAISS candidates (issues #101, #111).

For one shopping-list item and one shop, the model sees the numbered candidates
returned by FAISS and answers with the number of the product that is the item,
or 0 when none of them is. This is the task evaluated in
`evaluation/llm_matching_eval.ipynb` (precision 0.93 on the annotated pairs).

Needs a GPU (Google Colab T4): see `app/app_demo.ipynb`.
"""
from __future__ import annotations

import re

import pandas as pd

DEFAULT_MODEL = "unsloth/mistral-7b-instruct-v0.3-bnb-4bit"  # Mistral 7B Instruct v0.3, 4-bit (NF4)

INSTRUCTIONS = """A customer wrote one item of a shopping list. A shop sells the numbered products below.
Which product is what the customer asks for?
- It must be the same kind of product: purée is not juice, cider vinegar is not wine vinegar, toilet paper is not printer paper.
- The brand and the package size may differ: prices are compared per kg, litre or piece afterwards.
- When the item names a flavour, variant or diet (organic, lactose-free, decaf), the product must have it.
Answer with the number of the product only, or 0 if no product is what the customer asks for."""


def build_prompt(item_text: str, candidates: pd.DataFrame) -> str:
    lines = [INSTRUCTIONS, "", f"Item: {item_text}", "Products:"]
    for number, (_, row) in enumerate(candidates.iterrows(), start=1):
        details = [str(row["name"])]
        if isinstance(row.get("brand"), str) and row["brand"].strip():
            details.append(f"brand: {row['brand']}")
        if isinstance(row.get("size"), str) and row["size"].strip():
            details.append(f"size: {row['size']}")
        lines.append(f"{number}. " + " | ".join(details))
    lines.append("Answer:")
    return "\n".join(lines)


def parse_choice(answer: str, n_candidates: int) -> int | None:
    """Number given by the model: 1..n for a product, 0 for none, None when unusable."""
    match = re.search(r"\d+", answer)
    if not match:
        return None
    number = int(match.group())
    return number if 0 <= number <= n_candidates else None


class MistralChooser:
    """Loads Mistral 7B 4-bit once, then picks one candidate per item and shop."""

    name = "Mistral 7B 4-bit"

    def __init__(self, model_name: str = DEFAULT_MODEL):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(model_name, device_map="auto")

    def ask(self, prompt: str) -> str:
        turns = [{"role": "user", "content": prompt}]
        inputs = self.tokenizer.apply_chat_template(turns, add_generation_prompt=True, return_dict=True,
                                                    return_tensors="pt").to(self.model.device)
        with self.torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=4, do_sample=False,
                                         pad_token_id=self.tokenizer.eos_token_id)
        return self.tokenizer.decode(output[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)

    def choose(self, item_text: str, candidates: pd.DataFrame) -> int | None:
        """Row position (0-based) of the chosen candidate; None when none matches.

        An unusable answer falls back to the most similar candidate, so the app never breaks.
        """
        if not len(candidates):
            return None
        number = parse_choice(self.ask(build_prompt(item_text, candidates)), len(candidates))
        if number is None:
            return 0
        return None if number == 0 else number - 1
