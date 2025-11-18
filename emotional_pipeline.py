from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed

from tqdm import tqdm

from config import load_settings
from database import DatabaseClient
from emotional_config import (
    EMOTIONAL_CATEGORY_TREE,
    L2_PROMPT_TEMPLATE,
    MAJOR_CATEGORY_OVERVIEW,
    MAJOR_CATEGORY_PROMPT_TEMPLATE,
    PATH_SUBSET_OUTPUT,
    SUBSET_COMMENT_TYPES,
)
from llm_client import LLMClient


class EmotionalNeedsPipeline:
    def __init__(self, step: str):
        self.settings = load_settings()
        self.db = DatabaseClient(self.settings.database)
        self.llm = LLMClient(self.settings.llm)
        self.llm_analyse = LLMClient(self.settings.llm_analyse)
        self.step = step
        self._ensure_dirs()
        self.db.ensure_emotional_columns()

    def _ensure_dirs(self) -> None:
        Path(PATH_SUBSET_OUTPUT).parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _parse_output(raw_text: str) -> Dict[str, Any]:
        text = raw_text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:].strip()
        return json.loads(text)

    def run(self) -> None:
        if self.step in {"subset", "all"}:
            subset = self.build_subset()
            self.save_subset(subset)

        if self.step in {"classify", "all"}:
            self.run_classification()

        if self.step == "all":
            print(
                "情感需求管线已完成。如需查看可视化，请运行: "
                "python emotional_report.py --host 0.0.0.0 --port 5050"
            )

        self.db.close()

    # ---------- Subset ----------
    def build_subset(self) -> List[Dict[str, Any]]:
        comments = self.db.fetch_emotional_comments(
            SUBSET_COMMENT_TYPES
        )
        subset: List[Dict[str, Any]] = []
        for item in comments:
            subset.append(
                {
                    "source": "comment",
                    "db_id": item["id"],
                    "note_id": item["note_id"],
                    "comment_id": item["comment_id"],
                    "parent_comment_id": item["parent_comment_id"],
                    "content": item.get("content") or "",
                    "like_count": item.get("like_count"),
                    "label": item.get("emotional_need_label"),
                }
            )
        print(
            f"子集构建完成：评论 {len(comments)} 条"
        )
        return subset

    def save_subset(self, subset: List[Dict[str, Any]]) -> None:
        payload = {
            "config": {
                "comment_types": SUBSET_COMMENT_TYPES,
            },
            "total": len(subset),
            "records": subset,
        }
        Path(PATH_SUBSET_OUTPUT).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"子集已保存至 {PATH_SUBSET_OUTPUT}")

    # ---------- Classification ----------
    def run_classification(self) -> None:
        comment_batch = self.db.fetch_emotional_comments(SUBSET_COMMENT_TYPES)
        total = len(comment_batch)
        if total == 0:
            print("没有待分类的记录。")
            return

        print(f"开始执行情感需求分类，共 {total} 条记录。")
        progress = tqdm(total=total, desc="Classify", unit="item")
        
        executor = ThreadPoolExecutor(
            max_workers=10,
            thread_name_prefix="emotional_Classify",
        )
        futures = []
        
        try:
            for item in comment_batch:
                future = executor.submit(
                    self._process_comment_record, item, progress
                )
                futures.append(future)
            for future in as_completed(futures):
                result = future.result()  # 获取异常并触发 KeyboardInterrupt
                if result:
                    self.db.update_comment_emotional_details(
                        **result
                    )
        except KeyboardInterrupt:
            print("\n检测到中断信号，正在终止线程...")
            executor.shutdown(wait=False, cancel_futures=True)
            sys.exit(1)
        finally:
            progress.close()
            print("分类任务结束。")

    def _process_comment_record(self, item: Dict[str, Any], progress: tqdm) -> None:
        result = {}
        content = (item.get("content") or "").strip()
        if not content:
            progress.update(1)
            return
        try:
            major_info = self._classify_major_info(content)

            major_categories = major_info.get("main_topics", [])
            atomic_tags = major_info.get("atomic_tags", {})
            user_role = atomic_tags.get('user_role')
            intent = atomic_tags.get('intent')
            emotion = atomic_tags.get('emotion')
            
            minor_labels = self._classify_minor_categories(content, major_categories)
            major_json = json.dumps(major_categories, ensure_ascii=False)
            minor_json = json.dumps(minor_labels, ensure_ascii=False)
            
            result = {
                "comment_db_id":item["id"],
                "major_categories_json":major_json,
                "minor_categories_json":minor_json,
                "user_role":user_role,
                "intent":intent,
                "emotion":emotion
            }
            
        except Exception as exc:  # noqa: BLE001
            progress.write(f"[警告] comment id={item['id']} 分类失败: {traceback.format_exc()}")
        finally:
            progress.update(1)
            return result

    def _classify_major_info(self, content: str) -> List[str]:
        prompt = MAJOR_CATEGORY_PROMPT_TEMPLATE.format(
            category_overview=MAJOR_CATEGORY_OVERVIEW,
            content=content,
        )
        response = self.llm_analyse.generate(prompt)
        raw_categories = self._parse_output(response)
        return raw_categories

    def _classify_minor_categories(
        self, content: str, major_categories: List
    ) -> Tuple[List[str], Dict[str, Any], str, str, str]:
        minor_label_dict = {}
        for major_category in major_categories:
            if not major_category in EMOTIONAL_CATEGORY_TREE.keys():
                print(f"unknown process category: {major_category}")
                continue
            minor_labels_list = EMOTIONAL_CATEGORY_TREE[major_category]['labels']

            labels_text = "\n".join(f"- {label}" for label in minor_labels_list)
            prompt = L2_PROMPT_TEMPLATE.format(labels_list=labels_text, content=content)
            response = self.llm_analyse.generate(prompt)
            minor_labels = self._parse_output(response)
            minor_label_dict[major_category] = minor_labels

        return minor_label_dict

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="情感需求分析管线")
    parser.add_argument(
        "--step",
        choices=("subset", "classify", "all"),
        default="all",
        help="选择执行阶段：subset 构建子集，classify 分类，all 全流程。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    pipeline = EmotionalNeedsPipeline(step=args.step)
    pipeline.run()


if __name__ == "__main__":
    main()
