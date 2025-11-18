from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import hdbscan
import numpy as np

from embedding_client import EmbeddingClient
from llm_client import LLMClient

CLUSTER_NAMING_PROMPT = """你是一个数据分析专家。这里有一个“主题簇”，包含了若干个从用户评论或分析结果中提炼的原始短语。
请你总结并命名这个簇的官方标签，要求保持精炼、准确、概括性强。

短语列表:
{phrases}

只返回一个形如 `Topic: 标签` 的结果，不要添加额外解释。"""


class PhraseClusterer:
    def __init__(
        self,
        embedding_client: EmbeddingClient,
        llm_client: LLMClient,
        min_cluster_size: int,
        min_samples: Optional[int],
    ):
        self.embedding_client = embedding_client
        self.llm_client = llm_client
        self.min_cluster_size = min_cluster_size
        self.min_samples = min_samples

    def embed_phrases(self, phrases: List[str]) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        batch_size = getattr(self.embedding_client.config, "batch_size", 32)
        for idx in range(0, len(phrases), batch_size):
            chunk = phrases[idx : idx + batch_size]
            vectors = self.embedding_client.embed(chunk)
            if len(vectors) != len(chunk):
                raise RuntimeError("Embedding 数量与输入短语不匹配。")
            for phrase, vector in zip(chunk, vectors):
                results.append({"phrase": phrase, "vector": vector})
        return results

    def cluster_embeddings(self, embeddings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not embeddings:
            return []
        vectors = np.array([item["vector"] for item in embeddings], dtype=float)
        clusterer = hdbscan.HDBSCAN(
            min_cluster_size=self.min_cluster_size,
            min_samples=self.min_samples,
        )
        labels = clusterer.fit_predict(vectors)
        cluster_map: Dict[int, List[str]] = {}
        for label, item in zip(labels, embeddings):
            cluster_map.setdefault(int(label), []).append(item["phrase"])
        clusters = [
            {"cluster_id": cluster_id, "phrases": phrases}
            for cluster_id, phrases in sorted(cluster_map.items(), key=lambda item: item[0])
        ]
        return clusters

    def label_clusters(
        self,
        clusters: List[Dict[str, Any]],
        prompt_template: str = CLUSTER_NAMING_PROMPT,
    ) -> List[Dict[str, Any]]:
        labeled: List[Dict[str, Any]] = []
        for cluster in clusters:
            phrases = cluster.get("phrases", [])
            if not phrases:
                continue
            prompt = prompt_template.format(
                phrases="\n".join(f"- {phrase}" for phrase in phrases)
            )
            raw_output = self.llm_client.generate(prompt)
            topic = self._extract_topic(raw_output)
            labeled.append(
                {
                    "cluster_id": cluster["cluster_id"],
                    "topic": topic,
                    "size": len(phrases),
                    "phrases": phrases,
                }
            )
        return labeled

    @staticmethod
    def _extract_topic(raw_text: str) -> str:
        text = raw_text.strip()
        if ":" in text:
            return text.split(":", 1)[1].strip()
        return text


def extract_phrases_from_json(raw_values: List[str]) -> List[str]:
    phrases: List[str] = []
    for entry in raw_values:
        if not entry:
            continue
        parsed: Any
        try:
            parsed = json.loads(entry)
        except json.JSONDecodeError:
            parsed = entry

        if isinstance(parsed, list):
            for item in parsed:
                text = str(item).strip()
                if text:
                    phrases.append(text)
        elif isinstance(parsed, str):
            text = parsed.strip()
            if text:
                phrases.append(text)
    return phrases
