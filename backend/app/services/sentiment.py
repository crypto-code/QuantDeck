from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

_POSITIVE = {
    "beat", "beats", "surge", "surges", "soar", "soars", "rally", "rallies", "record",
    "growth", "grows", "profit", "profits", "upgrade", "upgrades", "outperform", "buy",
    "strong", "raises", "raised", "boost", "boosts", "gain", "gains", "bullish",
    "expansion", "wins", "win", "approval", "approved", "breakthrough", "partnership",
    "dividend", "buyback", "optimistic", "upside", "momentum", "accelerate", "robust",
    "exceeds", "top", "tops", "success", "successful", "innovation", "demand",
}
_NEGATIVE = {
    "miss", "misses", "plunge", "plunges", "sink", "sinks", "crash", "slump", "fall",
    "falls", "drop", "drops", "decline", "declines", "loss", "losses", "downgrade",
    "downgrades", "underperform", "sell", "weak", "cuts", "cut", "lower", "lowers",
    "warning", "warns", "lawsuit", "probe", "investigation", "fine", "fraud", "recall",
    "layoff", "layoffs", "bankruptcy", "default", "bearish", "downside", "risk",
    "risks", "concern", "concerns", "tariff", "sanction", "delay", "delays", "halt",
    "shortage", "disappoints", "disappointing", "pressure", "selloff", "resign",
}
_NEGATORS = {"not", "no", "never", "without", "fails", "failed", "unlikely"}

_TOKEN_RE = re.compile(r"[a-zA-Z']+")


class SentimentEngine:
    def __init__(self) -> None:
        self._loaded = False
        self._failed = False
        self._model = None
        self._tokenizer = None
        self._device = "cpu"
        self._labels: list[str] = []
        self._embedder = None
        self._embed_failed = False

    def _load(self) -> None:
        if self._loaded or self._failed:
            return
        try:
            os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            from app.config import settings

            device = "cpu"
            if os.environ.get("ALPHASCOPE_SENTIMENT_MPS") == "1":
                if settings.device in ("auto", "mps") and torch.backends.mps.is_available():
                    device = "mps"
            tokenizer = AutoTokenizer.from_pretrained(settings.sentiment_model)
            model = AutoModelForSequenceClassification.from_pretrained(settings.sentiment_model)
            model.eval()
            model.to(device)
            id2label = {int(k): str(v).lower() for k, v in model.config.id2label.items()}
            labels = [id2label.get(i, ["positive", "negative", "neutral"][i]) for i in range(len(id2label))]
            self._model = model
            self._tokenizer = tokenizer
            self._device = device
            self._labels = labels
            self._loaded = True
            log.info("FinBERT loaded on %s (labels=%s)", device, labels)
        except Exception as exc:  # pragma: no cover
            self._failed = True
            log.warning("FinBERT unavailable, using lexicon fallback: %s", exc)

    def _lexicon(self, text: str) -> dict[str, float]:
        tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
        pos = neg = 0
        for i, token in enumerate(tokens):
            negated = i > 0 and tokens[i - 1] in _NEGATORS
            if token in _POSITIVE:
                if negated:
                    neg += 1
                else:
                    pos += 1
            elif token in _NEGATIVE:
                if negated:
                    pos += 1
                else:
                    neg += 1
        total = pos + neg
        score = (pos - neg) / total if total else 0.0
        return {"score": score, "pos": pos, "neg": neg, "neu": max(1, total)}

    @staticmethod
    def _softmax(values: np.ndarray) -> np.ndarray:
        shifted = values - values.max(axis=1, keepdims=True)
        exp = np.exp(shifted)
        return exp / exp.sum(axis=1, keepdims=True)

    def score(self, texts: list[str]) -> list[dict[str, Any]]:
        if not texts:
            return []
        self._load()
        if not self._loaded:
            return [
                {
                    "sentiment": r["score"],
                    "label": "positive" if r["score"] > 0.15 else ("negative" if r["score"] < -0.15 else "neutral"),
                    "pos": r["pos"] / max(1, r["pos"] + r["neg"] + r["neu"]),
                    "neg": r["neg"] / max(1, r["pos"] + r["neg"] + r["neu"]),
                    "neu": r["neu"] / max(1, r["pos"] + r["neg"] + r["neu"]),
                }
                for r in (self._lexicon(t) for t in texts)
            ]
        import torch

        out: list[dict[str, Any]] = []
        batch_size = 8
        for start in range(0, len(texts), batch_size):
            batch = [t[:1200] for t in texts[start : start + batch_size]]
            try:
                inputs = self._tokenizer(
                    batch, padding=True, truncation=True, max_length=256, return_tensors="pt"
                )
                inputs = {k: v.to(self._device) for k, v in inputs.items()}
                with torch.no_grad():
                    logits = self._model(**inputs).logits.float().cpu().numpy()
                probs = self._softmax(logits)
                for row in probs:
                    mapping = {
                        self._labels[i] if i < len(self._labels) else str(i): float(row[i])
                        for i in range(len(row))
                    }
                    pos = mapping.get("positive", mapping.get("label_0", 0.0))
                    neg = mapping.get("negative", mapping.get("label_1", 0.0))
                    neu = mapping.get("neutral", mapping.get("label_2", 0.0))
                    score = pos - neg
                    out.append(
                        {
                            "sentiment": float(score),
                            "label": "positive" if score > 0.15 else ("negative" if score < -0.15 else "neutral"),
                            "pos": float(pos),
                            "neg": float(neg),
                            "neu": float(neu),
                        }
                    )
            except Exception as exc:  # pragma: no cover
                log.debug("FinBERT batch failed, fallback: %s", exc)
                for text in batch:
                    r = self._lexicon(text)
                    out.append(
                        {
                            "sentiment": r["score"],
                            "label": "positive" if r["score"] > 0.15 else ("negative" if r["score"] < -0.15 else "neutral"),
                            "pos": 0.0,
                            "neg": 0.0,
                            "neu": 1.0,
                        }
                    )
        return out

    def _load_embedder(self) -> None:
        if self._embedder is not None or self._embed_failed:
            return
        try:
            from sentence_transformers import SentenceTransformer

            from app.config import settings

            device = "cpu"
            if os.environ.get("ALPHASCOPE_SENTIMENT_MPS") == "1":
                try:
                    import torch

                    if torch.backends.mps.is_available():
                        device = "mps"
                except Exception:
                    device = "cpu"
            self._embedder = SentenceTransformer(settings.embedding_model, device=device)
            log.info("Embedding model loaded on %s", device)
        except Exception as exc:  # pragma: no cover
            self._embed_failed = True
            log.warning("Embedding model unavailable, using hashing fallback: %s", exc)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        self._load_embedder()
        if self._embedder is not None:
            try:
                vectors = self._embedder.encode(
                    [t[:800] for t in texts], batch_size=8, normalize_embeddings=True
                )
                return vector_list(vectors)
            except Exception as exc:  # pragma: no cover
                log.debug("Embedding failed: %s", exc)
        from sklearn.feature_extraction.text import HashingVectorizer

        vectorizer = HashingVectorizer(n_features=256, alternate_sign=False, norm="l2")
        matrix = vectorizer.transform([t[:800] for t in texts])
        return vector_list(matrix.toarray())

    def warm(self) -> None:
        self._load()
        self._load_embedder()
        if self._loaded:
            try:
                self.score(["markets rally on strong earnings"])
            except Exception:
                pass
        if self._embedder is not None:
            try:
                self.embed(["markets rally on strong earnings"])
            except Exception:
                pass

    async def score_async(self, texts: list[str]) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self.score, texts)

    async def embed_async(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed, texts)


def vector_list(values) -> list[list[float]]:
    arr = np.asarray(values, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    return [[round(float(x), 6) for x in row] for row in arr]


engine = SentimentEngine()
