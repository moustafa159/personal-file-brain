"""Local OCR via Tesseract (Arabic + English) when available.

Honest status: if the tesseract binary or the ara/eng language packs are not
installed, OCR reports itself unavailable and image search falls back to
filename/metadata only. Nothing is faked.
"""
import shutil
import subprocess


class OCREngine:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.binary = shutil.which("tesseract")
        self.languages = self._languages()

    def _languages(self):
        if not self.binary:
            return []
        try:
            out = subprocess.run([self.binary, "--list-langs"], capture_output=True,
                                 text=True, timeout=15)
            lines = [l.strip() for l in (out.stdout or "").splitlines()[1:] if l.strip()]
            return lines
        except Exception:
            return []

    @property
    def available(self):
        return bool(self.enabled and self.binary and "eng" in self.languages)

    @property
    def arabic_available(self):
        return self.available and "ara" in self.languages

    def status(self):
        return {
            "engine": "tesseract" if self.binary else None,
            "enabled": self.enabled,
            "available": self.available,
            "arabic_available": self.arabic_available,
            "languages": self.languages,
            "note": None if self.available else
                    "OCR unavailable: install Tesseract OCR with Arabic (ara) and English (eng) language packs.",
        }

    def extract(self, image_path):
        """Return (text, mean_confidence_or_None). Raises on hard failure."""
        if not self.available:
            return "", None
        lang = "ara+eng" if self.arabic_available else "eng"
        # TSV output gives per-word confidence.
        proc = subprocess.run(
            [self.binary, image_path, "stdout", "-l", lang, "--psm", "6", "tsv"],
            capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError("tesseract failed: " + (proc.stderr or "")[:200])
        words, confs = [], []
        lines = (proc.stdout or "").splitlines()
        for line in lines[1:]:
            cols = line.split("\t")
            if len(cols) >= 12 and cols[11].strip():
                words.append(cols[11].strip())
                try:
                    c = float(cols[10])
                    if c >= 0:
                        confs.append(c)
                except ValueError:
                    pass
        text = " ".join(words)
        conf = round(sum(confs) / len(confs), 1) if confs else None
        return text, conf
