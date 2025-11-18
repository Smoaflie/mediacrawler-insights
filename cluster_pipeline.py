from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from config import Settings
from database import DatabaseClient
from embedding_client import EmbeddingClient
from llm_client import LLMClient
from phrase_clusterer import (
    CLUSTER_NAMING_PROMPT,
    PhraseClusterer,
    extract_phrases_from_json,
)


class ClusterPipeline:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = DatabaseClient(settings.database)
        self.embedding_client = EmbeddingClient(settings.embedding)
        self.llm = LLMClient(settings.llm)
        self.clusterer = PhraseClusterer(
            embedding_client=self.embedding_client,
            llm_client=self.llm,
            min_cluster_size=self.settings.cluster.min_cluster_size,
            min_samples=self.settings.cluster.min_samples,
        )
        self.tmp_dir = Path(settings.tmp_dir)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.embedding_cache = self.tmp_dir / "embeddings.json"
        self.cluster_cache = self.tmp_dir / "clusters.json"
        self.labels_file = self.tmp_dir / "cluster_labels.json"

    def run(self) -> None:
        raw_values = self.db.fetch_analyzed_phrases(self.settings.target_column)
        phrases = extract_phrases_from_json(raw_values)

        if not phrases:
            print("未找到可用于聚类的短语，请先运行分析流程。")
            return

        print(f"准备处理 {len(phrases)} 条短语。")
        embeddings = self._load_or_generate_embeddings(phrases)
        clusters = self._load_or_generate_clusters(embeddings)
        label_results = self._generate_labels(clusters)
        self._save_json(self.labels_file, label_results)
        self.db.close()
        print(f"聚类标签已写入 {self.labels_file}")

    def _load_or_generate_embeddings(
        self, phrases: List[str]
    ) -> List[Dict[str, Any]]:
        if self.embedding_cache.exists():
            print(f"检测到缓存的向量文件 {self.embedding_cache} ，将直接读取。")
            return self._load_json(self.embedding_cache)

        print("开始生成短语向量...")
        results = self.clusterer.embed_phrases(phrases)
        self._save_json(self.embedding_cache, results)
        print(f"向量已缓存至 {self.embedding_cache}")
        return results

    def _load_or_generate_clusters(
        self, embeddings: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        if self.cluster_cache.exists():
            print(f"检测到缓存的聚类文件 {self.cluster_cache} ，将直接读取。")
            return self._load_json(self.cluster_cache)

        clusters = self.clusterer.cluster_embeddings(embeddings)
        self._save_json(self.cluster_cache, clusters)
        print(f"聚类结果已缓存至 {self.cluster_cache}")
        return clusters

    def _generate_labels(self, clusters: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        print("开始为每个簇生成标签...")
        results = self.clusterer.label_clusters(
            clusters, prompt_template=CLUSTER_NAMING_PROMPT
        )
        return results

    @staticmethod
    def _save_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _load_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))
