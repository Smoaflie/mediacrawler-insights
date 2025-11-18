from __future__ import annotations

import json
from typing import Any, Dict, List

from tqdm import tqdm

from config import Settings
from database import DatabaseClient
from llm_client import LLMClient

PROMPT = """
你是一位专攻心理和社交媒体的资深数据分析师。你的任务是分析以下关于ADHD的帖子及其热门评论，提炼出8到10个“核心主题短语”(Keyphrases)。

分析目标： 这些短语必须精确、具体，能共同反映出：

帖子的核心话题（例如：关于药物、诊断、还是人际关系）。

发帖人的主要意图（例如：是求助、分享、还是情绪宣泄）。

（如果能看出）发帖人或评论区的关键角色（例如：患者本人、家长、伴侣）。

输出要求：

格式： 必须返回一个JSON列表（Array of strings）。

风格： 优先提炼“意图+主题”或“角色+主题”的组合短语。短语应精炼，但包含足够上下文。

【示例1】

输入（样例）: title: "刚确诊，医生开了XX药，好焦虑", desc: "...", comments: ["我也是，刚开始吃副作用很大...", "别怕，过两周就好了..."]

你的输出（样例）: ["刚确诊的焦虑情绪", "药物副作用担忧", "寻求用药经验", "患者本人分享", "寻求情感支持"]

【示例2】

输入（样例）: title: "孩子上课总走神怎么办", desc: "老师天天投诉，愁死了...", comments: ["试试XX专注力训练...", "要不要去医院看看是不是..."]

你的输出（样例）: ["孩子专注力问题", "家长求助", "寻求非药物治疗方案", "怀疑孩子ADHD", "应对学校压力"]

【示例3】

输入（样例）: title: "求ADHD医院推荐", desc: "老感觉自己工作时候容易分心，结果赛博确诊了ADHD，现在想去线下医院咨询，求友友们给点建议。", comments: ["看你地址，直接去北京六院吧"]

你的输出（样例）: ["成人ADHD诊断流程", "工作效率低下", "自我怀疑", "寻求确诊建议"]

【正式任务】 请分析以下内容，并严格按照JSON列表格式返回你的提炼结果
{data}
"""

class NoteProcessor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = DatabaseClient(settings.database)
        self.llm = LLMClient(settings.llm)

    def run(self) -> None:
        target_column = self.settings.target_column
        self.db.ensure_analysis_column(target_column)
        total = self.db.count_pending_notes(target_column)

        if total == 0:
            print("所有记录均已处理，无需重复执行。")
            return

        print(f"待处理记录: {total}")
        progress = tqdm(total=total, desc="Processing notes", unit="note")

        try:
            while True:
                batch = self.db.fetch_notes_batch(
                    column_name=target_column, limit=self.settings.batch_size
                )
                if not batch:
                    break

                for note in batch:
                    try:
                        payload = self._build_payload(note)
                        prompt_text = PROMPT.format(
                            data=json.dumps(payload, ensure_ascii=False, indent=2)
                        )
                        llm_output = self.llm.generate(prompt_text)
                        parsed = self._parse_llm_output(llm_output)
                        serialized = json.dumps(parsed, ensure_ascii=False)
                        self.db.update_note_analysis(
                            note_id=note["id"],
                            column_name=target_column,
                            payload=serialized,
                        )
                        progress.update(1)
                        progress.set_postfix(note_id=note["note_id"])
                    except Exception as exc:  # noqa: BLE001
                        progress.write(
                            f"[警告] note_id={note['note_id']} 处理失败: {exc}"
                        )
        finally:
            progress.close()
            self.db.close()
        print("处理完成。")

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
                    "like_count": comment.get("normalized_like_count")
                    if comment.get("normalized_like_count") is not None
                    else DatabaseClient.normalize_like_count(comment.get("like_count")),
                    "children": [
                        {
                            "comment_id": child.get("comment_id"),
                            "content": child.get("content"),
                            "like_count": child.get("normalized_like_count")
                            if child.get("normalized_like_count") is not None
                            else DatabaseClient.normalize_like_count(
                                child.get("like_count")
                            ),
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

    @staticmethod
    def _parse_llm_output(raw_text: str) -> Dict[str, Any]:
        text = raw_text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:].strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:  # noqa: B904
            raise ValueError("LLM 未返回合法 JSON，请检查模型输出。") from exc

    @staticmethod
    def _parse_tags(tag_list_raw: Any) -> List[str]:
        if not tag_list_raw:
            return []
        text = str(tag_list_raw).strip()
        if not text:
            return []
        # try to parse JSON array
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        except json.JSONDecodeError:
            pass
        # fallback comma separation
        return [tag.strip() for tag in text.split(",") if tag.strip()]
