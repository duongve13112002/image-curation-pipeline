"""`qwen3vl_embedding_text`: the S3 query side of a Qwen3-VL-Embedding checkpoint (T-020a, experiment A4).

The same checkpoint and the same chat wrapper as the image side (`qwen3vl_embedding`): the query is the user turn, the
system turn is `input.system_prompt` of this entry (the model card's default prompt, or `embedding.query_instruction`
when the profile sets one: S3 substitutes it before the adapter is built, so it is part of the text model's identity).
The pooled last-token vector is L2-normalised in float32 here, like `siglip2_text`, so it shares the unit-vector space
of S2. The whole model is loaded (the checkpoint has no separate language tower to load alone); it is released when the
text task ends."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from curation.gpu_pass.errors import ModelContractError

from .qwen3vl_embedding import Qwen3VLEmbeddingCore, chat_text


class Qwen3VLEmbeddingTextAdapter(Qwen3VLEmbeddingCore):
    @property
    def max_length(self) -> int:
        """The token limit of the loaded text config (what `encode` truncates at)."""
        return int(self._model.config.text_config.max_position_embeddings)

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        raise ModelContractError("qwen3vl_embedding_text encodes texts; call encode(), not run()")

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
        """(unit vectors float32 `(n, dim)`, truncated flags bool `(n,)`): `truncated` is true when the wrapped text
        needed more tokens than the model's limit (the tail is lost, never silently: the caller stores the flag)."""
        assert self._spec.input.system_prompt is not None
        if not texts:
            return np.zeros((0, int(self._spec.output_dim or 0)), np.float32), np.zeros(0, bool)
        processor = self._processor
        limit = self.max_length
        wrapped = [
            chat_text(processor, self._spec.input.system_prompt, {"type": "text", "text": t}) for t in texts
        ]
        full = processor.tokenizer(wrapped, padding=False, truncation=False)["input_ids"]
        truncated = np.asarray([len(ids) > limit for ids in full], dtype=bool)
        inputs = processor.tokenizer(
            wrapped, padding=True, truncation=True, max_length=limit, return_tensors="pt"
        )
        vectors = self._embed(inputs)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.all(np.isfinite(vectors)) or np.any(norms == 0):
            raise ModelContractError("the text tower answered with a non-finite or zero vector")
        return vectors / norms, truncated
