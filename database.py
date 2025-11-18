from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pymysql
from pymysql.cursors import DictCursor

from config import DatabaseConfig


class DatabaseClient:
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self._connection: Optional[pymysql.connections.Connection] = None

    @property
    def connection(self) -> pymysql.connections.Connection:
        if self._connection is None:
            self._connection = pymysql.connect(
                host=self.config.host,
                port=self.config.port,
                user=self.config.user,
                password=self.config.password,
                database=self.config.database,
                charset=self.config.charset,
                cursorclass=DictCursor,
                autocommit=False,
            )
        return self._connection

    def ensure_analysis_column(self, column_name: str) -> None:
        query = "SHOW COLUMNS FROM xhs_note LIKE %s"
        with self.connection.cursor() as cursor:
            cursor.execute(query, (column_name,))
            exists = cursor.fetchone()
            if not exists:
                cursor.execute(
                    f"ALTER TABLE xhs_note ADD COLUMN {column_name} TEXT NULL"
                )
                self.connection.commit()

    def ensure_columns(self, table: str, columns: Dict[str, str]) -> None:
        with self.connection.cursor() as cursor:
            for column, definition in columns.items():
                cursor.execute(f"SHOW COLUMNS FROM {table} LIKE %s", (column,))
                exists = cursor.fetchone()
                if not exists:
                    cursor.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                    )
        self.connection.commit()

    def count_pending_notes(self, column_name: str) -> int:
        query = f"SELECT COUNT(*) AS total FROM xhs_note WHERE {column_name} IS NULL"
        with self.connection.cursor() as cursor:
            cursor.execute(query)
            result = cursor.fetchone()
            return int(result["total"])

    def fetch_notes_batch(self, column_name: str, limit: int) -> List[Dict]:
        """Fetch a batch of notes that still need to be processed."""
        query = (
            "SELECT id, note_id, type, title, `desc` AS description, tag_list "
            f"FROM xhs_note WHERE {column_name} IS NULL ORDER BY id ASC LIMIT %s"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(query, (limit,))
            return list(cursor.fetchall())

    def fetch_top_comments(
        self,
        note_id: str,
        root_limit: int = 10,
        child_limit: int = 10,
    ) -> List[Dict]:
        """Fetch root comments with optional child comments."""
        root_query = """
            SELECT comment_id, note_id, content, parent_comment_id, like_count
            FROM xhs_note_comment
            WHERE note_id = %s AND parent_comment_id = '0'
        """
        child_query = """
            SELECT comment_id, note_id, content, parent_comment_id, like_count
            FROM xhs_note_comment
            WHERE parent_comment_id = %s
        """

        with self.connection.cursor() as cursor:
            cursor.execute(root_query, (note_id,))
            root_comments = self._sort_and_limit_comments(cursor.fetchall(), root_limit)

            for comment in root_comments:
                cursor.execute(child_query, (comment["comment_id"],))
                comment["children"] = self._sort_and_limit_comments(
                    cursor.fetchall(), child_limit
                )

        return root_comments

    def update_note_analysis(
        self, note_id: int, column_name: str, payload: str
    ) -> None:
        query = f"UPDATE xhs_note SET {column_name} = %s WHERE id = %s"
        with self.connection.cursor() as cursor:
            cursor.execute(query, (payload, note_id))
        self.connection.commit()

    def fetch_analyzed_phrases(self, column_name: str) -> List[str]:
        """Return non-null analysis values to serve as phrases for clustering."""
        query = f"SELECT {column_name} AS phrase FROM xhs_note WHERE {column_name} IS NOT NULL"
        with self.connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()
        return [row["phrase"] for row in rows if row.get("phrase")]

    def ensure_user_info_table(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS xhs_user_info (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id VARCHAR(255) NOT NULL UNIQUE,
            red_id VARCHAR(255),
            nickname VARCHAR(255),
            gender TINYINT,
            ip_location VARCHAR(255),
            address VARCHAR(255),
            description TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """
        with self.connection.cursor() as cursor:
            cursor.execute(ddl)
        self.connection.commit()

    def fetch_all_user_ids(self) -> List[str]:
        """Collect distinct user_id values from note and comment tables."""
        user_ids: Set[str] = set()
        tables = ("xhs_note", "xhs_note_comment")
        query_template = "SELECT DISTINCT user_id FROM {table} WHERE user_id IS NOT NULL AND user_id <> ''"
        with self.connection.cursor() as cursor:
            for table in tables:
                cursor.execute(query_template.format(table=table))
                rows = cursor.fetchall()
                for row in rows:
                    if row.get("user_id"):
                        user_ids.add(row["user_id"])
        return sorted(user_ids)

    def fetch_existing_user_ids(self) -> Set[str]:
        query = "SELECT user_id FROM xhs_user_info"
        with self.connection.cursor() as cursor:
            cursor.execute(query)
            rows = cursor.fetchall()
        return {row["user_id"] for row in rows if row.get("user_id")}

    def upsert_user_info(self, user_id: str, data: Dict[str, Any]) -> None:
        query = """
        INSERT INTO xhs_user_info
            (user_id, red_id, nickname, gender, ip_location, address, description)
        VALUES
            (%s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            red_id = VALUES(red_id),
            nickname = VALUES(nickname),
            gender = VALUES(gender),
            ip_location = VALUES(ip_location),
            address = VALUES(address),
            description = VALUES(description)
        """
        payload = (
            user_id,
            data.get("red_id"),
            data.get("nickname"),
            data.get("gender"),
            data.get("ip_location"),
            data.get("address"),
            data.get("description"),
        )
        with self.connection.cursor() as cursor:
            cursor.execute(query, payload)
        self.connection.commit()

    def ensure_emotional_columns(self) -> None:
        comment_columns = {
            "emotional_major_categories_json": "TEXT NULL",
            "emotional_minor_categories_json": "TEXT NULL",
            "emotional_user_role": "VARCHAR(64) NULL",
            "emotional_intent": "VARCHAR(64) NULL",
            "emotional_emotion": "VARCHAR(64) NULL",
        }
        self.ensure_columns("xhs_note_comment", comment_columns)

    def fetch_emotional_comments(
        self,
        comment_types: Iterable[str],
    ) -> List[Dict]:
        if not comment_types:
            return []
        placeholders = ",".join(["%s"] * len(comment_types))
        query = (
            "SELECT c.id, c.comment_id, c.note_id, c.parent_comment_id, c.content, "
            "c.like_count, c.comment_type, "
            "c.emotional_major_categories_json, c.emotional_minor_categories_json, "
            "c.emotional_user_role, c.emotional_intent, c.emotional_emotion, "
            "n.title, n.`desc` AS description "
            "FROM xhs_note_comment c "
            "LEFT JOIN xhs_note n ON c.note_id = n.note_id "
            f"WHERE c.comment_type IN ({placeholders})"
        )
        query += " ORDER BY c.id ASC"
        with self.connection.cursor() as cursor:
            cursor.execute(query, tuple(comment_types))
            return list(cursor.fetchall())

    def update_comment_emotional_details(
        self,
        comment_db_id: int,
        major_categories_json: str,
        minor_categories_json: str,
        user_role: str,
        intent: str,
        emotion: str,
    ) -> None:
        query = """
        UPDATE xhs_note_comment
        SET emotional_major_categories_json = %s,
            emotional_minor_categories_json = %s,
            emotional_user_role = %s,
            emotional_intent = %s,
            emotional_emotion = %s
        WHERE id = %s
        """
        with self.connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    major_categories_json,
                    minor_categories_json,
                    user_role,
                    intent,
                    emotion,
                    comment_db_id,
                ),
            )
        self.connection.commit()

    def fetch_parent_comment_contents(self, comment_ids: Iterable[str]) -> Dict[str, str]:
        ids = [cid for cid in comment_ids if cid and cid != "0"]
        if not ids:
            return {}
        placeholders = ",".join(["%s"] * len(ids))
        query = (
            f"SELECT comment_id, content FROM xhs_note_comment "
            f"WHERE comment_id IN ({placeholders})"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(query, tuple(ids))
            rows = cursor.fetchall()
        return {row["comment_id"]: row.get("content", "") for row in rows}

    def _build_emotional_report_filters(
        self,
        major_filters: Optional[Sequence[str]] = None,
        minor_filters: Optional[Sequence[str]] = None,
        role_filter: Optional[str] = None,
        intent_filter: Optional[str] = None,
        emotion_filter: Optional[str] = None,
        role_excluded: Optional[Sequence[str]] = None,
        intent_excluded: Optional[Sequence[str]] = None,
        emotion_excluded: Optional[Sequence[str]] = None,
    ) -> Tuple[str, List[Any]]:
        conditions = [
            "c.comment_type = 'Substantive'",
            "c.emotional_major_categories_json IS NOT NULL",
            "c.emotional_major_categories_json <> ''",
            "c.emotional_minor_categories_json IS NOT NULL",
            "c.emotional_minor_categories_json <> ''",
            "JSON_VALID(c.emotional_major_categories_json)",
            "JSON_VALID(c.emotional_minor_categories_json)",
        ]
        params: List[Any] = []

        def _append_json_filter(column: str, values: Sequence[str]) -> None:
            clean = [value.strip() for value in values if value and value.strip()]
            if not clean:
                return
            clause = " OR ".join(
                [
                    f"JSON_SEARCH({column}, 'one', %s COLLATE utf8mb4_unicode_ci) IS NOT NULL"
                    for _ in clean
                ]
            )
            conditions.append(f"({clause})")
            params.extend(clean)

        if major_filters:
            _append_json_filter("c.emotional_major_categories_json", major_filters)
        if minor_filters:
            _append_json_filter("c.emotional_minor_categories_json", minor_filters)
        if role_filter:
            conditions.append("COALESCE(c.emotional_user_role, 'Unknown') = %s")
            params.append(role_filter)
        if intent_filter:
            conditions.append("COALESCE(c.emotional_intent, 'Unknown') = %s")
            params.append(intent_filter)
        if emotion_filter:
            conditions.append("COALESCE(c.emotional_emotion, 'Unknown') = %s")
            params.append(emotion_filter)

        def _append_exclusion(column: str, values: Optional[Sequence[str]]) -> None:
            if not values:
                return
            clean = [value.strip() for value in values if value and value.strip()]
            if not clean:
                return
            placeholders = ",".join(["%s"] * len(clean))
            conditions.append(f"COALESCE({column}, 'Unknown') NOT IN ({placeholders})")
            params.extend(clean)

        _append_exclusion("c.emotional_user_role", role_excluded)
        _append_exclusion("c.emotional_intent", intent_excluded)
        _append_exclusion("c.emotional_emotion", emotion_excluded)

        where_clause = " AND ".join(conditions)
        return where_clause, params

    def fetch_emotional_report_records(
        self,
        limit: Optional[int],
        offset: int = 0,
        major_filters: Optional[Sequence[str]] = None,
        minor_filters: Optional[Sequence[str]] = None,
        role_filter: Optional[str] = None,
        intent_filter: Optional[str] = None,
        emotion_filter: Optional[str] = None,
        role_excluded: Optional[Sequence[str]] = None,
        intent_excluded: Optional[Sequence[str]] = None,
        emotion_excluded: Optional[Sequence[str]] = None,
        sort_rules: Optional[Sequence[Tuple[str, str]]] = None,
    ) -> List[Dict]:
        where_clause, params = self._build_emotional_report_filters(
            major_filters=major_filters,
            minor_filters=minor_filters,
            role_filter=role_filter,
            intent_filter=intent_filter,
            emotion_filter=emotion_filter,
            role_excluded=role_excluded,
            intent_excluded=intent_excluded,
            emotion_excluded=emotion_excluded,
        )
        order_parts: List[str] = []
        if sort_rules:
            for column, direction in sort_rules:
                if column == "content_length":
                    order_parts.append(f"CHAR_LENGTH(COALESCE(c.content, '')) {direction}")
                elif column == "like_score":
                    order_parts.append(f"CAST(COALESCE(c.like_count, 0) AS SIGNED) {direction}")
        order_parts.append("c.id DESC")
        order_clause = ", ".join(order_parts)

        query = (
            "SELECT c.id, c.comment_id, c.note_id, c.parent_comment_id, c.content, "
            "c.like_count, "
            "c.emotional_major_categories_json, c.emotional_minor_categories_json, "
            "c.emotional_user_role, c.emotional_intent, c.emotional_emotion, "
            "n.note_url, n.title, n.`desc` AS description "
            "FROM xhs_note_comment c "
            "LEFT JOIN xhs_note n ON c.note_id = n.note_id "
            f"WHERE {where_clause} "
            f"ORDER BY {order_clause} "
        )
        if limit is not None:
            query += "LIMIT %s OFFSET %s"
            params.extend([limit, max(0, offset)])
        with self.connection.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
        return rows

    def summarize_emotional_dimension(
        self,
        dimension: str,
        major_filters: Optional[Sequence[str]] = None,
        minor_filters: Optional[Sequence[str]] = None,
        role_filter: Optional[str] = None,
        intent_filter: Optional[str] = None,
        emotion_filter: Optional[str] = None,
        exclude_values: Optional[Sequence[str]] = None,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        """Return total rows + counts per requested emotional dimension."""
        rows = self.fetch_emotional_report_summary_rows(
            major_filters=major_filters,
            minor_filters=minor_filters,
            role_filter=role_filter,
            intent_filter=intent_filter,
            emotion_filter=emotion_filter,
        )
        total_records = len(rows)
        exclude_set = {
            value.strip()
            for value in (exclude_values or [])
            if value and value.strip()
        }
        counter = self._aggregate_dimension_counts(rows, dimension, exclude_set)

        ordered = [
            {"label": label, "value": count}
            for label, count in counter.most_common()
        ]
        return total_records, ordered

    def fetch_emotional_report_summary_rows(
        self,
        major_filters: Optional[Sequence[str]] = None,
        minor_filters: Optional[Sequence[str]] = None,
        role_filter: Optional[str] = None,
        intent_filter: Optional[str] = None,
        emotion_filter: Optional[str] = None,
        role_excluded: Optional[Sequence[str]] = None,
        intent_excluded: Optional[Sequence[str]] = None,
        emotion_excluded: Optional[Sequence[str]] = None,
    ) -> List[Dict]:
        where_clause, params = self._build_emotional_report_filters(
            major_filters=major_filters,
            minor_filters=minor_filters,
            role_filter=role_filter,
            intent_filter=intent_filter,
            emotion_filter=emotion_filter,
            role_excluded=role_excluded,
            intent_excluded=intent_excluded,
            emotion_excluded=emotion_excluded,
        )
        query = (
            "SELECT c.id, c.emotional_major_categories_json, "
            "c.emotional_minor_categories_json, c.emotional_user_role, "
            "c.emotional_intent, c.emotional_emotion "
            "FROM xhs_note_comment c "
            f"WHERE {where_clause}"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
        return rows

    def count_emotional_report_records(
        self,
        major_filters: Optional[Sequence[str]] = None,
        minor_filters: Optional[Sequence[str]] = None,
        role_filter: Optional[str] = None,
        intent_filter: Optional[str] = None,
        emotion_filter: Optional[str] = None,
        role_excluded: Optional[Sequence[str]] = None,
        intent_excluded: Optional[Sequence[str]] = None,
        emotion_excluded: Optional[Sequence[str]] = None,
    ) -> int:
        where_clause, params = self._build_emotional_report_filters(
            major_filters=major_filters,
            minor_filters=minor_filters,
            role_filter=role_filter,
            intent_filter=intent_filter,
            emotion_filter=emotion_filter,
            role_excluded=role_excluded,
            intent_excluded=intent_excluded,
            emotion_excluded=emotion_excluded,
        )
        query = f"SELECT COUNT(*) AS total FROM xhs_note_comment c WHERE {where_clause}"
        with self.connection.cursor() as cursor:
            cursor.execute(query, tuple(params))
            row = cursor.fetchone() or {}
        return int(row.get("total", 0))

    @staticmethod
    def collect_meta_options(rows: Sequence[Dict[str, Any]], key: str) -> List[str]:
        values: Set[str] = set()
        for row in rows:
            raw = row.get(key)
            value = str(raw).strip() if raw is not None else ""
            if not value:
                value = "Unknown"
            values.add(value)
        ordered = sorted(values) if values else ["Unknown"]
        return ordered

    def fetch_notes_for_atomic(
        self,
        limit: int,
        atomic_tags_column: str,
        rich_topics_column: str,
    ) -> List[Dict]:
        query = (
            "SELECT id, note_id, type, title, `desc` AS description, tag_list "
            f"FROM xhs_note WHERE ({atomic_tags_column} IS NULL OR {atomic_tags_column} = '') "
            f"OR ({rich_topics_column} IS NULL OR {rich_topics_column} = '') "
            "ORDER BY id ASC LIMIT %s"
        )
        with self.connection.cursor() as cursor:
            cursor.execute(query, (limit,))
            return list(cursor.fetchall())

    def update_atomic_results(
        self,
        note_id: int,
        atomic_tags_json: str,
        atomic_user_role: str,
        atomic_intent: str,
        atomic_emotion: str,
        rich_topics_json: str,
        atomic_tags_column: str,
        user_role_column: str,
        intent_column: str,
        emotion_column: str,
        rich_topics_column: str,
    ) -> None:
        query = f"""
        UPDATE xhs_note
        SET
            {atomic_tags_column} = %s,
            {user_role_column} = %s,
            {intent_column} = %s,
            {emotion_column} = %s,
            {rich_topics_column} = %s
        WHERE id = %s
        """
        with self.connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    atomic_tags_json,
                    atomic_user_role,
                    atomic_intent,
                    atomic_emotion,
                    rich_topics_json,
                    note_id,
                ),
            )
        self.connection.commit()

    def close(self) -> None:
        if self._connection:
            self._connection.close()
            self._connection = None

    def _sort_and_limit_comments(
        self, rows: List[Dict], limit: int
    ) -> List[Dict]:
        rows = list(rows)
        for row in rows:
            row["normalized_like_count"] = self.normalize_like_count(
                row.get("like_count")
            )
        rows.sort(key=lambda item: item["normalized_like_count"], reverse=True)
        if limit and len(rows) > limit:
            return rows[:limit]
        return rows

    @staticmethod
    def normalize_like_count(value: Any) -> int:
        if value is None:
            return 0
        text = str(value).strip()
        if not text:
            return 0

        multiplier = 1
        symbols = [
            ("万", 10000),
            ("W", 10000),
            ("w", 10000),
            ("千", 1000),
            ("K", 1000),
            ("k", 1000),
        ]
        for symbol, mult in symbols:
            if symbol in text:
                text = text.replace(symbol, "")
                multiplier = mult
                break

        text = text.replace(",", "").replace("+", "").strip()
        cleaned = re.sub(r"[^0-9.]", "", text)
        if cleaned == "":
            return 0
        try:
            return int(float(cleaned) * multiplier)
        except ValueError:
            match = re.search(r"(\d+)", cleaned)
            return int(match.group(1)) if match else 0

    @staticmethod
    def _safe_json_loads(raw: Optional[str]) -> Any:
        if raw is None or raw == "":
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    @classmethod
    def _safe_json_to_list(cls, raw: Optional[str]) -> List[Any]:
        payload = cls._safe_json_loads(raw)
        if isinstance(payload, list):
            return payload
        if isinstance(payload, str):
            return [payload]
        return []

    @classmethod
    def _safe_extract_minor_values(cls, raw: Optional[str]) -> List[Any]:
        payload = cls._safe_json_loads(raw)
        if payload is None:
            return []
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            results: List[Any] = []
            for value in payload.values():
                if isinstance(value, list):
                    results.extend(value)
                elif value:
                    results.append(value)
            return results
        return []

    @classmethod
    def _aggregate_dimension_counts(
        cls,
        rows: Sequence[Dict[str, Any]],
        dimension: str,
        exclude_set: Optional[Set[str]] = None,
    ) -> Counter[str]:
        counter: Counter[str] = Counter()
        exclude_set = exclude_set or set()
        for row in rows:
            if dimension == "major":
                categories = cls._safe_json_to_list(
                    row.get("emotional_major_categories_json")
                )
            elif dimension == "minor":
                categories = cls._safe_extract_minor_values(
                    row.get("emotional_minor_categories_json")
                )
            else:
                continue

            if not categories:
                continue

            for category in categories:
                label = str(category).strip()
                if not label or label in exclude_set:
                    continue
                counter[label] += 1
        return counter
