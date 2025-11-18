from __future__ import annotations

import argparse
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Tuple

from tqdm import tqdm

from config import load_settings
from database import DatabaseClient
from llm_client import LLMClient

CLASSIFIER_PROMPT = """你是一个高效率的评论分类器。你必须将评论分为以下五类之一。你只能返回五类中的一个词，不要有任何多余的解释。

Substantive (实质性内容：提供了新信息、新观点或详细经历)
Agreement (表示赞同/共鸣：如 '我也是', '+1', '是的')
Emotional (纯情绪表达：如 '哭了', '抱抱', '加油')
Noise (噪音/无意义/广告/水军：如 '...', '???', '路过', '已阅', 'xxx(专有名词)很好使，可以联系我试试)
Advice (提出自己的建议：如"多喝水")

请分类以下评论：

{comment_content}
"""


class CommentClassifier:
    def __init__(self, batch_size: int, threads: int):
        self.settings = load_settings()
        self.db = DatabaseClient(self.settings.database)
        self.batch_size = batch_size
        self.thread_count = max(1, threads)
        self.table = "xhs_note_comment"
        self.type_column = "comment_type"
        self._ensure_schema()
        self._thread_local = threading.local()

    def _ensure_schema(self) -> None:
        self.db.ensure_columns(
            self.table,
            {
                self.type_column: "VARCHAR(32) NULL",
            },
        )

    def run(self) -> None:
        pending_total = self._count_pending()
        if pending_total == 0:
            print("没有待处理的评论，任务结束。")
            self.db.close()
            return

        print(f"待分类评论：{pending_total}")
        progress = tqdm(total=pending_total, desc="Classifying comments", unit="comment")

        executor = ThreadPoolExecutor(
            max_workers=self.thread_count,
            thread_name_prefix="comment-worker",
        )
        try:
            while True:
                batch = self._fetch_pending_batch(self.batch_size)
                if not batch:
                    break

                futures = [
                    executor.submit(self._classify_record, record)
                    for record in batch
                ]
                for future in as_completed(futures):
                    try:
                        result = future.result()
                    except Exception as exc:  # noqa: BLE001
                        progress.write(f"[警告] {exc}")
                        choice = ["Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-Coder-7B-Instruct", "Qwen/Qwen2-7B-Instruct"]
                        current_model = self._get_llm().config.model
                        idx = choice.index(current_model)
                        self._get_llm().config.model = choice[(idx + 1) % len(choice)]
                        print(f"更换模型 {choice.index(current_model)}")
                        continue
                    if result:
                        comment_id, label = result
                        self._update_label(comment_id, label)
                        progress.update(1)
                        progress.set_postfix(id=comment_id, label=label)
        except KeyboardInterrupt:
            print("\n检测到 Ctrl+C，正在停止分类…")
            raise
        finally:
            progress.close()
            executor.shutdown(wait=False, cancel_futures=True)
            self.db.close()
        print("评论分类完成。")

    def _count_pending(self) -> int:
        query = (
            f"SELECT COUNT(*) AS total FROM {self.table} "
            f"WHERE {self.type_column} IS NULL OR {self.type_column} = ''"
        )
        with self.db.connection.cursor() as cursor:
            cursor.execute(query)
            return int(cursor.fetchone()["total"])

    def _fetch_pending_batch(self, limit: int):
        query = (
            f"SELECT id, content FROM {self.table} "
            f"WHERE {self.type_column} IS NULL OR {self.type_column} = '' "
            "ORDER BY id ASC LIMIT %s"
        )
        with self.db.connection.cursor() as cursor:
            cursor.execute(query, (limit,))
            return cursor.fetchall()

    def _update_label(self, comment_id: int, label: str) -> None:
        query = (
            f"UPDATE {self.table} SET {self.type_column} = %s "
            "WHERE id = %s"
        )
        with self.db.connection.cursor() as cursor:
            cursor.execute(query, (label, comment_id))
        self.db.connection.commit()

    def _classify_record(self, record: dict) -> Optional[Tuple[int, str]]:
        comment_id = record["id"]
        content = record.get("content") or ""
        if not content.strip():
            return None
        prompt = CLASSIFIER_PROMPT.format(comment_content=content)
        try:
            response = self._get_llm().generate(prompt)
            label = self._clean_label(response)
            if label:
                return comment_id, label
            return None
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"comment_id={comment_id} 分类失败: {exc}") from exc
        finally:
            time.sleep(0.5)

    def _get_llm(self) -> LLMClient:
        client = getattr(self._thread_local, "llm", None)
        if client is None:
            client = LLMClient(self.settings.llm)
            self._thread_local.llm = client
        return client

    @staticmethod
    def _clean_label(raw: str) -> str:
        if not raw:
            return ""
        return raw.strip().split()[0]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Classify all comments.")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="每轮从数据库拉取的记录数（默认 200）。",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=4,
        help="LLM 并发线程数（默认 4）。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    classifier = CommentClassifier(batch_size=args.batch_size, threads=args.threads)
    try:
        classifier.run()
    except KeyboardInterrupt:
        print("已收到中断信号，程序终止。")


if __name__ == "__main__":
    main()
