from __future__ import annotations

from openai import OpenAI

from config import LLMConfig


class LLMClient:
    """Wrapper around the official OpenAI SDK for chat completions."""

    def __init__(self, config: LLMConfig):
        self.config = config
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    def generate(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self.config.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
        )

        try:
            return response.choices[0].message.content.strip()
        except (AttributeError, IndexError, KeyError) as exc:  # noqa: B905
            print(f"Unexpected LLM response: {response}")
            raise RuntimeError(f"Unexpected LLM response: {response}") from exc
