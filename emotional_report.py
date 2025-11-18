from __future__ import annotations

import argparse
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, Set

from flask import Flask, jsonify, render_template, request, g

from config import load_settings
from database import DatabaseClient


SUPPORTED_DIMENSIONS = {"major", "minor"}
DEFAULT_DIMENSION = "major"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200
SORTABLE_COLUMNS = {
    "content": "content_length",
    "likes": "like_score",
}
NOTE_URL_TEMPLATE = "https://www.xiaohongshu.com/explore/{note_id}"


settings = load_settings()
app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False


def get_db_client() -> DatabaseClient:
    client: Optional[DatabaseClient] = g.get("db_client")
    if client is None:
        client = DatabaseClient(settings.database)
        g.db_client = client
    return client


@app.teardown_appcontext
def teardown_db(_exception: Optional[BaseException]) -> None:
    client: Optional[DatabaseClient] = g.pop("db_client", None)
    if client is not None:
        client.close()


def _extract_multi_arg(name: str) -> List[str]:
    values = request.args.getlist(name)
    if not values and name.endswith("[]"):
        values = request.args.getlist(name[:-2])
    clean = [value.strip() for value in values if value and value.strip()]
    return clean


def _sanitize_dimension(value: Optional[str]) -> str:
    if not value:
        return DEFAULT_DIMENSION
    lowered = value.lower()
    return lowered if lowered in SUPPORTED_DIMENSIONS else DEFAULT_DIMENSION


def _extract_filters(dimension: str, dimension_value: Optional[str]) -> Dict[str, Any]:
    major_filters = _extract_multi_arg("major_filters")
    minor_filters = _extract_multi_arg("minor_filters")
    if dimension == "major" and dimension_value:
        if dimension_value not in major_filters:
            major_filters.append(dimension_value)
    if dimension == "minor" and dimension_value:
        if dimension_value not in minor_filters:
            minor_filters.append(dimension_value)

    payload: Dict[str, Optional[Sequence[str]]] = {
        "major_filters": major_filters or None,
        "minor_filters": minor_filters or None,
        "role_filter": request.args.get("role") or None,
        "intent_filter": request.args.get("intent") or None,
        "emotion_filter": request.args.get("emotion") or None,
        "role_excluded": _extract_multi_arg("role_excluded") or None,
        "intent_excluded": _extract_multi_arg("intent_excluded") or None,
        "emotion_excluded": _extract_multi_arg("emotion_excluded") or None,
    }
    return payload


def _extract_exclusions() -> List[str]:
    excluded = _extract_multi_arg("excluded")
    return excluded


def _extract_sorting() -> List[Tuple[str, str, str]]:
    raw_rules = _extract_multi_arg("sort")
    valid_rules: List[Tuple[str, str, str]] = []
    seen: Set[str] = set()
    for raw in raw_rules:
        if ":" not in raw:
            continue
        key, dir_value = raw.split(":", 1)
        key_clean = key.strip()
        column = SORTABLE_COLUMNS.get(key_clean)
        if not column or column in seen:
            continue
        direction = dir_value.strip().upper()
        if direction not in {"ASC", "DESC"}:
            continue
        valid_rules.append((key_clean, column, direction))
        seen.add(column)
    return valid_rules


def _extract_pagination() -> Tuple[int, int]:
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    try:
        page_size = int(request.args.get("page_size", str(DEFAULT_PAGE_SIZE)))
    except ValueError:
        page_size = DEFAULT_PAGE_SIZE
    page = max(page, 1)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    return page, page_size


@app.route("/")
def dashboard() -> str:
    return render_template(
        "emotional_report.html",
        default_dimension=DEFAULT_DIMENSION,
        default_page_size=DEFAULT_PAGE_SIZE,
        max_page_size=MAX_PAGE_SIZE,
    )


@app.get("/api/pie-data")
def pie_data() -> Any:
    dimension = _sanitize_dimension(request.args.get("dimension"))
    filters = _extract_filters(dimension, None)
    excluded_values = _extract_exclusions()

    db_client = get_db_client()
    summary_rows = db_client.fetch_emotional_report_summary_rows(**filters)
    total_records = len(summary_rows)

    exclude_set = {value for value in excluded_values}
    chart_counter = DatabaseClient._aggregate_dimension_counts(
        summary_rows, dimension, exclude_set
    )
    legend_counter = DatabaseClient._aggregate_dimension_counts(
        summary_rows, dimension, set()
    )

    def _counter_to_list(counter, *, mark_excluded: bool = False) -> List[Dict[str, Any]]:
        items = []
        for label, count in counter.most_common():
            items.append(
                {
                    "label": label,
                    "value": count,
                    "excluded": mark_excluded and label in exclude_set,
                }
            )
        return items

    dimension_options: Dict[str, List[Dict[str, Any]]] = {}
    for dim_name in SUPPORTED_DIMENSIONS:
        dim_counter = DatabaseClient._aggregate_dimension_counts(
            summary_rows, dim_name, set()
        )
        dimension_options[dim_name] = _counter_to_list(
            dim_counter, mark_excluded=(dim_name == dimension)
        )
    role_options = DatabaseClient.collect_meta_options(
        summary_rows, "emotional_user_role"
    )
    intent_options = DatabaseClient.collect_meta_options(
        summary_rows, "emotional_intent"
    )
    emotion_options = DatabaseClient.collect_meta_options(
        summary_rows, "emotional_emotion"
    )

    payload = {
        "dimension": dimension,
        "total_records": total_records,
        "slices": _counter_to_list(chart_counter),
        "legend": _counter_to_list(legend_counter, mark_excluded=True),
        "dimension_options": dimension_options,
        "excluded": excluded_values,
        "applied_filters": filters,
        "meta_filters": {
            "roles": role_options,
            "intents": intent_options,
            "emotions": emotion_options,
        },
    }
    return jsonify(payload)


@app.get("/api/records")
def paginated_records() -> Any:
    dimension = _sanitize_dimension(request.args.get("dimension"))
    dimension_value = request.args.get("dimension_value")
    filters = _extract_filters(dimension, dimension_value)
    sort_rules = _extract_sorting()
    page, page_size = _extract_pagination()

    offset = (page - 1) * page_size
    db_client = get_db_client()
    rows = db_client.fetch_emotional_report_records(
        limit=page_size,
        offset=offset,
        sort_rules=[(column, direction) for _, column, direction in sort_rules],
        **filters,
    )
    total_matches = db_client.count_emotional_report_records(**filters)

    parent_map = db_client.fetch_parent_comment_contents(
        row.get("parent_comment_id") for row in rows
    )

    records = []
    for row in rows:
        content = row.get("content") or ""
        like_value = row.get("like_count")
        normalized_like = DatabaseClient.normalize_like_count(like_value)
        note_id = row.get("note_id") or ""
        note_url = row.get("note_url") or ""
        major_labels = [
            str(label).strip()
            for label in DatabaseClient._safe_json_to_list(
                row.get("emotional_major_categories_json")
            )
            if str(label).strip()
        ]
        minor_labels = [
            str(label).strip()
            for label in DatabaseClient._safe_extract_minor_values(
                row.get("emotional_minor_categories_json")
            )
            if str(label).strip()
        ]
        records.append(
            {
                "id": row.get("id"),
                "comment_id": row.get("comment_id"),
                "note_id": note_id,
                "note_url": note_url
                if note_url
                else NOTE_URL_TEMPLATE.format(note_id=note_id) if note_id else "",
                "content": content,
                "content_length": len(content),
                "like_count": like_value,
                "normalized_like_count": normalized_like,
                "parent_comment_id": row.get("parent_comment_id"),
                "parent_content": parent_map.get(row.get("parent_comment_id"), "")
                if row.get("parent_comment_id")
                else "",
                "note_title": row.get("title") or "",
                "note_description": row.get("description") or "",
                "major_labels": major_labels,
                "minor_labels": minor_labels,
                "user_role": row.get("emotional_user_role") or "Unknown",
                "intent": row.get("emotional_intent") or "Unknown",
                "emotion": row.get("emotional_emotion") or "Unknown",
            }
        )

    total_pages = math.ceil(total_matches / page_size) if page_size else 0
    payload = {
        "page": page,
        "page_size": page_size,
        "total": total_matches,
        "total_pages": total_pages,
        "records": records,
        "sort_order": [
            {"key": key, "direction": direction.lower()}
            for key, _, direction in sort_rules
        ],
        "applied_filters": filters,
        "dimension": dimension,
        "dimension_value": dimension_value,
    }
    return jsonify(payload)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emotional needs dashboard server")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind")
    parser.add_argument("--port", type=int, default=5050, help="Port to bind")
    parser.add_argument("--debug", action="store_true", help="Enable Flask debug mode")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
