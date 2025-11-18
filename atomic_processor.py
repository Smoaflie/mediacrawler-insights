from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from tqdm import tqdm

from config import Settings
from database import DatabaseClient
from llm_client import LLMClient

ATOMIC_PROMPT_TEMPLATE = """你是一个严格的数据分类助手。请分析下方帖子数据，并以 JSON 对象形式返回结果：

数据 (JSON):
{data}

JSON 输出要求：
{{
  "atomic_tags": {{
    "user_role": "...",
    "intent": "...",
    "emotion": "..."
  }},
  "rich_topics": ["...", "..."]
}}

约束：
1. user_role 必须从 {user_role_options} 中选择；信息不足时选 "Unknown"。
2. intent 必须从 {intent_options} 中选择；无法判断时选 "Unknown"。
3. emotion 必须从 {emotion_options} 中选择；无明显情绪时选 "Unknown"。
4. rich_topics 只能从官方富主题列表中选择，最多 3 个；若均不匹配返回 []。

规则： 对于上述任一“维度”，如果原文没有提供足够信息（例如，完全看不出“用户角色”），你**必须“跳过”**该维度，不选择该维度的任何标签。

官方富主题列表：
{official_topics}

请直接输出 JSON，不要添加任何解释。
"""


class AtomicTagProcessor:
    USER_ROLES = [
        "Patient_Self",
        "Parent",
        "Partner_Friend",
        "Observer",
        "Unknown",
    ]
    INTENTS = [
        "Seeking_Advice",
        "Sharing_Experience",
        "Venting_Emotions",
        "Providing_Resources",
        "Other",
        "Unknown",
    ]
    EMOTIONS = [
        "Anxiety",
        "Sadness",
        "Anger",
        "Positive",
        "Neutral",
        "Unknown",
    ]

    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = DatabaseClient(settings.database)
        self.llm = LLMClient(settings.llm)
        self.atomic_tags_column = "atomic_tags_json"
        self.user_role_column = "atomic_user_role"
        self.intent_column = "atomic_intent"
        self.emotion_column = "atomic_emotion"
        self.rich_topics_column = "rich_topics_json"
        self.official_topics = self._load_official_topics(settings.cluster_labels_path)
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        columns = {
            self.atomic_tags_column: "TEXT NULL",
            self.user_role_column: "VARCHAR(64) NULL",
            self.intent_column: "VARCHAR(64) NULL",
            self.emotion_column: "VARCHAR(64) NULL",
            self.rich_topics_column: "TEXT NULL",
        }
        self.db.ensure_columns("xhs_note", columns)

    def run(self) -> None:
        total = self._count_pending()
        if total == 0:
            print("原子标签字段已全部生成，无需重复执行。")
            self.db.close()
            return

        print(f"待处理记录: {total}")
        progress = tqdm(total=total, desc="Atomic tagging", unit="note")

        try:
            while True:
                batch = self.db.fetch_notes_for_atomic(
                    limit=self.settings.batch_size,
                    atomic_tags_column=self.atomic_tags_column,
                    rich_topics_column=self.rich_topics_column,
                )
                if not batch:
                    break

                for note in batch:
                    try:
                        payload = self._build_payload(note)
                        prompt = self._build_prompt(payload)
                        llm_output = self.llm.generate(prompt)
                        parsed = self._parse_output(llm_output)

                        atomic_tags_json = json.dumps(
                            parsed["atomic_tags"], ensure_ascii=False
                        )
                        rich_topics_json = json.dumps(
                            parsed["rich_topics"], ensure_ascii=False
                        )

                        self.db.update_atomic_results(
                            note_id=note["id"],
                            atomic_tags_json=atomic_tags_json,
                            atomic_user_role=parsed["atomic_tags"]["user_role"],
                            atomic_intent=parsed["atomic_tags"]["intent"],
                            atomic_emotion=parsed["atomic_tags"]["emotion"],
                            rich_topics_json=rich_topics_json,
                            atomic_tags_column=self.atomic_tags_column,
                            user_role_column=self.user_role_column,
                            intent_column=self.intent_column,
                            emotion_column=self.emotion_column,
                            rich_topics_column=self.rich_topics_column,
                        )
                        progress.update(1)
                        progress.set_postfix(note_id=note["note_id"])
                    except Exception as exc:  # noqa: BLE001
                        progress.write(
                            f"[警告] note_id={note['note_id']} 原子标签生成失败: {exc}"
                        )
        finally:
            progress.close()
            self.db.close()
        print("原子标签生成完成。")

    def _count_pending(self) -> int:
        query = (
            "SELECT COUNT(*) AS total FROM xhs_note "
            f"WHERE ({self.atomic_tags_column} IS NULL OR {self.atomic_tags_column} = '') "
            f"OR ({self.rich_topics_column} IS NULL OR {self.rich_topics_column} = '')"
        )
        with self.db.connection.cursor() as cursor:
            cursor.execute(query)
            result = cursor.fetchone()
            return int(result["total"])

    def _build_payload(self, note: Dict[str, Any]) -> Dict[str, Any]:
        comments = self.db.fetch_top_comments(
            note_id=note["note_id"], root_limit=10, child_limit=10
        )
        formatted_comments = []
        for comment in comments:
            formatted_comments.append(
                {
                    "comment_id": comment.get("comment_id"),
                    "content": comment.get("content"),
                    "like_count": comment.get("normalized_like_count"),
                    "children": [
                        {
                            "comment_id": child.get("comment_id"),
                            "content": child.get("content"),
                            "like_count": child.get("normalized_like_count"),
                        }
                        for child in comment.get("children", [])
                    ],
                }
            )

        return {
            "note_id": note["note_id"],
            "type": note.get("type"),
            "title": note.get("title"),
            "description": note.get("description"),
            "tags": self._parse_tags(note.get("tag_list")),
            "comments": formatted_comments,
        }

    def _build_prompt(self, payload: Dict[str, Any]) -> str:
        return ATOMIC_PROMPT_TEMPLATE.format(
            data=json.dumps(payload, ensure_ascii=False, indent=2),
            user_role_options=json.dumps(self.USER_ROLES, ensure_ascii=False),
            intent_options=json.dumps(self.INTENTS, ensure_ascii=False),
            emotion_options=json.dumps(self.EMOTIONS, ensure_ascii=False),
            official_topics=json.dumps(self.official_topics, ensure_ascii=False),
        )

    def _parse_output(self, raw_text: str) -> Dict[str, Any]:
        text = raw_text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:].strip()
        data = json.loads(text)
        atomic_tags = data.get("atomic_tags") or {}
        rich_topics = data.get("rich_topics") or []

        user_role = atomic_tags.get("user_role", "Unknown")
        intent = atomic_tags.get("intent", "Unknown")
        emotion = atomic_tags.get("emotion", "Unknown")

        atomic_tags = {
            "user_role": self._normalize_choice(user_role, self.USER_ROLES),
            "intent": self._normalize_choice(intent, self.INTENTS),
            "emotion": self._normalize_choice(emotion, self.EMOTIONS),
        }

        filtered_topics = [
            topic for topic in rich_topics if topic in self.official_topics
        ]
        rich_topics = filtered_topics[:3]

        return {
            "atomic_tags": atomic_tags,
            "rich_topics": rich_topics,
        }

    @staticmethod
    def _parse_tags(tag_list_raw: Any) -> List[str]:
        if not tag_list_raw:
            return []
        text = str(tag_list_raw).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except json.JSONDecodeError:
            pass
        return [tag.strip() for tag in text.split(",") if tag.strip()]

    @staticmethod
    def _normalize_choice(value: str, options: List[str]) -> str:
        if value in options:
            return value
        return "Unknown"

    @staticmethod
    def _load_official_topics(path_str: str) -> List[str]:
        path = Path(path_str)
        if not path.exists():
            raise FileNotFoundError(
                f"未找到 cluster_labels.json 文件 ({path}). 请先运行 cluster_phrases 流程。"
            )
        content = json.loads(path.read_text(encoding="utf-8"))
        topics = []
        if isinstance(content, list):
            for item in content:
                topic = item.get("topic") if isinstance(item, dict) else item
                if topic:
                    topics.append(str(topic))
        return topics
