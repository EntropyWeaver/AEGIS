"""Optional local BGE encoder with length checks before tokenization for inference."""

from collections.abc import Sequence
from pathlib import Path


BGE_MODEL = "BAAI/bge-base-en-v1.5"
BGE_REVISION = "a5beb1e3e68b9ab74eb54cfd186867f64f240e1a"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class BGEEncoder:
    def __init__(
        self, *, device: str = "cpu", local_files_only: bool = False,
        model_path: Path | None = None,
    ) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise RuntimeError("Install the bge extra with pip install -e '.[bge]'") from error
        if model_path is not None and not model_path.is_dir():
            raise ValueError(f"Model directory does not exist: {model_path}")
        self.model = SentenceTransformer(
            BGE_MODEL if model_path is None else str(model_path),
            revision=BGE_REVISION if model_path is None else None,
            device=device, local_files_only=local_files_only or model_path is not None,
            trust_remote_code=False, model_kwargs={"use_safetensors": True},
        )
        self.model_id = BGE_MODEL if model_path is None else f"local:{model_path.name}"
        self.revision = BGE_REVISION if model_path is None else None
        self.tokenizer_id = (
            f"{BGE_MODEL}@{self.revision}" if self.revision is not None else self.model_id
        )
        self.max_tokens = self.model.max_seq_length

    def count_tokens(self, text: str) -> int:
        return len(self.model.tokenizer(
            text, add_special_tokens=True, truncation=False, verbose=False,
        )["input_ids"])

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        for index, text in enumerate(texts):
            count = self.count_tokens(text)
            if count > self.max_tokens:
                raise ValueError(
                    f"BGE input {index} has {count} tokens, above its limit of {self.max_tokens}",
                )
        return self.model.encode(
            list(texts), prompt="", normalize_embeddings=True, show_progress_bar=False,
        ).tolist()

    def encode_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return self._encode(texts) if texts else []

    def encode_query(self, text: str) -> list[float]:
        return self._encode([QUERY_PREFIX + text])[0]
