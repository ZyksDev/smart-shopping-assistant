"""Product search with sentence embeddings and one FAISS index per shop (issues #91 to #98).

Default embedder: `paraphrase-multilingual-MiniLM-L12-v2` (product names are in
French and German). `TfidfEmbedder` needs no download: it is used by the tests
and works offline (set EMBEDDER=tfidf).

Build and cache the indexes once (a few minutes on a CPU):
    python -m llm.retrieval
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import faiss
import numpy as np
import pandas as pd

from llm.catalog import ROOT, load_catalog

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
INDEX_DIR = ROOT / "data" / "index"


class SentenceEmbedder:
    def __init__(self, model_name: str = DEFAULT_MODEL):
        from sentence_transformers import SentenceTransformer  # heavy import, only when used
        self.name = model_name
        self.model = SentenceTransformer(model_name)

    def fit(self, texts: list[str]) -> "SentenceEmbedder":
        return self  # pre-trained, nothing to fit

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self.model.encode(texts, batch_size=128, show_progress_bar=len(texts) > 1000,
                                    convert_to_numpy=True, normalize_embeddings=True)
        return vectors.astype("float32")


class TfidfEmbedder:
    """Character n-gram TF-IDF reduced to dense vectors: offline stand-in for the real model."""

    name = "tfidf"

    def __init__(self, dims: int = 256):
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), lowercase=True)
        self.svd = TruncatedSVD(n_components=dims, random_state=42)

    def fit(self, texts: list[str]) -> "TfidfEmbedder":
        matrix = self.vectorizer.fit_transform(texts)
        self.svd.n_components = min(self.svd.n_components, matrix.shape[1] - 1)
        self.svd.fit(matrix)
        return self

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self.svd.transform(self.vectorizer.transform(texts)).astype("float32")
        faiss.normalize_L2(vectors)
        return vectors


def default_embedder():
    return TfidfEmbedder() if os.environ.get("EMBEDDER") == "tfidf" else SentenceEmbedder()


def _text(catalog: pd.DataFrame) -> list[str]:
    """What gets embedded: brand + name + size, e.g. 'Luxlait Lait demi-écrémé 1l'."""
    return (catalog["brand"] + " " + catalog["name"] + " " + catalog["size"]).str.strip().tolist()


class ProductIndex:
    """One exact inner-product index per shop over normalised vectors (= cosine similarity)."""

    def __init__(self, catalog: pd.DataFrame, embedder, indexes: dict[str, faiss.Index]):
        self.catalog = catalog
        self.embedder = embedder
        self.indexes = indexes
        self.rows = {shop: catalog.index[catalog["shop"] == shop].to_numpy() for shop in indexes}

    @classmethod
    def build(cls, catalog: pd.DataFrame, embedder) -> "ProductIndex":
        texts = _text(catalog)
        vectors = embedder.fit(texts).encode(texts)
        indexes = {}
        for shop in catalog["shop"].unique():
            mask = (catalog["shop"] == shop).to_numpy()
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors[mask])
            indexes[shop] = index
        return cls(catalog, embedder, indexes)

    def save(self, folder: Path = INDEX_DIR) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for shop, index in self.indexes.items():
            faiss.write_index(index, str(folder / f"{shop}.faiss"))
        meta = {"model": self.embedder.name, "product_ids": self.catalog["product_id"].tolist()}
        (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    @classmethod
    def load_or_build(cls, catalog: pd.DataFrame, embedder, folder: Path = INDEX_DIR) -> "ProductIndex":
        """Reuse the cached indexes when they match this catalogue and model, else build them."""
        meta_file = folder / "meta.json"
        if embedder.name != "tfidf" and meta_file.exists():
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if meta["model"] == embedder.name and meta["product_ids"] == catalog["product_id"].tolist():
                indexes = {shop: faiss.read_index(str(folder / f"{shop}.faiss"))
                           for shop in catalog["shop"].unique()}
                return cls(catalog, embedder, indexes)
        index = cls.build(catalog, embedder)
        if embedder.name != "tfidf":  # the TF-IDF stand-in is fitted in memory, not cached
            index.save(folder)
        return index

    def search(self, query: str, shop: str, k: int = 5) -> pd.DataFrame:
        """The k most similar products of one shop, best first, with a `score` column."""
        vector = self.embedder.encode([query])
        scores, positions = self.indexes[shop].search(vector, k)
        found = positions[0] >= 0
        rows = self.rows[shop][positions[0][found]]
        result = self.catalog.loc[rows].copy()
        result["score"] = scores[0][found].astype(float).round(3)
        return result.reset_index(drop=True)


if __name__ == "__main__":
    catalog = load_catalog()
    print(f"{len(catalog)} products; building the indexes...")
    ProductIndex.load_or_build(catalog, default_embedder())
    print(f"Indexes ready in {INDEX_DIR}")
