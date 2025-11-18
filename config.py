from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv


@dataclass
class DatabaseConfig:
    host: str
    port: int
    user: str
    password: str
    database: str = "media_crawler"
    charset: str = "utf8mb4"


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 1500


@dataclass
class EmbeddingConfig:
    base_url: str
    api_key: str
    model: str
    batch_size: int = 32


@dataclass
class ClusterConfig:
    min_cluster_size: int = 5
    min_samples: Optional[int] = None


@dataclass
class Settings:
    database: DatabaseConfig
    llm: LLMConfig
    llm_analyse: LLMConfig
    embedding: EmbeddingConfig
    cluster: ClusterConfig
    batch_size: int = 5
    target_column: str = "analysis_json"
    tmp_dir: str = "tmp"
    cluster_labels_path: str = "tmp/cluster_labels.json"


def _require_env(name: str, default: Optional[str] = None) -> str:
    value = os.getenv(name, default)
    if value is None or value == "":
        raise RuntimeError(f"Environment variable '{name}' is required but missing.")
    return value


def load_settings() -> Settings:
    """Load application settings from environment variables and defaults."""
    load_dotenv()

    db_cfg = DatabaseConfig(
        host=_require_env("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=_require_env("MYSQL_USER"),
        password=_require_env("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE", "media_crawler"),
    )

    llm_cfg = LLMConfig(
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1/chat/completions"),
        api_key=_require_env("LLM_API_KEY"),
        model=os.getenv("LLM_MODEL", "gpt-3.5-turbo"),
        temperature=float(os.getenv("LLM_TEMPERATURE", "0.2")),
        max_tokens=int(os.getenv("LLM_MAX_TOKENS", "1500")),
    )

    llm_analyse_cfg = LLMConfig(
        base_url=os.getenv("LLM_ANALYSE_BASE_URL", "https://api.openai.com/v1/chat/completions"),
        api_key=_require_env("LLM_ANALYSE_API_KEY"),
        model=os.getenv("LLM_ANALYSE_MODEL", "gpt-3.5-turbo"),
        temperature=float(os.getenv("LLM_ANALYSE_TEMPERATURE", "0.2")),
        max_tokens=int(os.getenv("LLM_ANALYSE_MAX_TOKENS", "1500")),
    )

    embedding_cfg = EmbeddingConfig(
        base_url=os.getenv("EMBEDDING_BASE_URL", "https://api.openai.com/v1/embeddings"),
        api_key=_require_env("EMBEDDING_API_KEY"),
        model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        batch_size=int(os.getenv("EMBEDDING_BATCH_SIZE", "32")),
    )

    cluster_cfg = ClusterConfig(
        min_cluster_size=int(os.getenv("CLUSTER_MIN_SIZE", "5")),
        min_samples=int(os.getenv("CLUSTER_MIN_SAMPLES", "5"))
        if os.getenv("CLUSTER_MIN_SAMPLES")
        else None,
    )

    batch_size = int(os.getenv("BATCH_SIZE", "5"))
    target_column = os.getenv("TARGET_COLUMN", "analysis_json")
    tmp_dir = os.getenv("TMP_DIR", "tmp")
    cluster_labels_path = os.getenv("CLUSTER_LABELS_PATH", "tmp/cluster_labels.json")

    return Settings(
        database=db_cfg,
        llm=llm_cfg,
        llm_analyse=llm_analyse_cfg,
        embedding=embedding_cfg,
        cluster=cluster_cfg,
        batch_size=batch_size,
        target_column=target_column,
        tmp_dir=tmp_dir,
        cluster_labels_path=cluster_labels_path,
    )
