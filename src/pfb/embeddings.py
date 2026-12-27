"""Local multilingual embeddings via fastembed (ONNX, CPU, no PyTorch).

Default model: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
(quantized ONNX build by Qdrant, ~240 MB cache, 384-dim, Apache-2.0 upstream
model). It was selected over multilingual-e5-small / BGE-M3 for this project
because it runs on CPU without PyTorch, supports Arabic+English in one space,
and is small enough for a personal laptop. If the model cannot be downloaded
or loaded, the engine reports itself unavailable and search degrades honestly
to keyword + OCR + metadata.
"""
import os
import threading

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class EmbeddingEngine:
    def __init__(self, model_name=DEFAULT_MODEL, cache_dir=None, enabled=True):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.enabled = enabled
        self._model = None
        self._error = None
        self._lock = threading.Lock()
        self.dim = None

    def _load(self):
        if self._model is not None or self._error is not None:
            return
        with self._lock:
            if self._model is not None or self._error is not None:
                return
            if not self.enabled:
                self._error = "semantic search disabled in settings"
                return
            try:
                # The HF xet transfer path timed out in our build environment;
                # the classic HTTPS path worked. Harmless elsewhere.
                os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
                from fastembed import TextEmbedding
                kwargs = {"model_name": self.model_name}
                if self.cache_dir:
                    os.makedirs(self.cache_dir, exist_ok=True)
                    kwargs["cache_dir"] = self.cache_dir
                self._model = TextEmbedding(**kwargs)
                probe = list(self._model.embed(["probe"]))
                self.dim = len(probe[0])
            except Exception as e:  # download unavailable, package missing, etc.
                self._error = f"{type(e).__name__}: {e}"[:300]

    @property
    def available(self):
        self._load()
        return self._model is not None

    def status(self):
        self._load()
        return {
            "model": self.model_name,
            "enabled": self.enabled,
            "available": self._model is not None,
            "dim": self.dim,
            "error": self._error,
            "note": None if self._model is not None else
                    "Semantic search unavailable (model not downloaded/loaded). "
                    "Keyword + OCR + metadata search still works.",
        }

    def embed(self, texts):
        """Return list of float32 numpy arrays, or None if unavailable."""
        self._load()
        if self._model is None:
            return None
        import numpy as np
        vecs = [np.asarray(v, dtype="float32") for v in self._model.embed(list(texts))]
        out = []
        for v in vecs:
            n = float(np.linalg.norm(v)) or 1.0
            out.append(v / n)
        return out
