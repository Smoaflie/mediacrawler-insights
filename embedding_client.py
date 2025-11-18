from __future__ import annotations

from typing import Iterable, List

from openai import OpenAI

from config import EmbeddingConfig


class EmbeddingClient:
    """OpenAI SDK based embedding helper."""

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    def embed(self, texts: Iterable[str]) -> List[List[float]]:
        response = self._client.embeddings.create(
            model=self.config.model,
            input=list(texts),
        )
        try:
            return [item.embedding for item in response.data]
        except (AttributeError, IndexError) as exc:  # noqa: B904
            raise RuntimeError(f"Unexpected embedding response: {response}") from exc
