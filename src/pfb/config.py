import os
from dataclasses import dataclass, field, asdict

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


@dataclass
class Settings:
    max_file_size_mb: int = 50
    max_pdf_pages: int = 300
    max_archive_mb: int = 100
    max_extracted_chars: int = 2_000_000
    ocr_enabled: bool = True
    semantic_enabled: bool = True
    visual_search_enabled: bool = False  # optional CLIP module, off by default
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    chunk_chars: int = 900
    chunk_overlap: int = 150
    history_enabled: bool = True
    excluded_names: list = field(default_factory=list)
    rrf_k: int = 60

    @classmethod
    def load(cls, path=None):
        s = cls()
        if path and yaml and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            for k, v in data.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        return s

    def to_dict(self):
        return asdict(self)

    def update(self, data):
        for k, v in (data or {}).items():
            if hasattr(self, k) and k != "embedding_model":
                setattr(self, k, v)
        return self
