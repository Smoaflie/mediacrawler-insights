from __future__ import annotations

import argparse
from pathlib import Path
from typing import List

import pandas as pd

from config import load_settings
from database import DatabaseClient

QUERY = """
SELECT
    x.*,
    g.comment_count,
    u.red_id,
    u.gender,
    u.ip_location,
    u.address
FROM xhs_note_comment x
JOIN (
    SELECT
        user_id,
        COUNT(*) AS comment_count
    FROM xhs_note_comment
    WHERE emotional_user_role = '家长'
    GROUP BY user_id
    HAVING COUNT(*) > 1
) g ON x.user_id = g.user_id
LEFT JOIN xhs_user_info u ON x.user_id = u.user_id
ORDER BY g.comment_count DESC
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Export parent-role comment data with aggregated counts to an Excel file."
        )
    )
    parser.add_argument(
        "-o",
        "--output",
        default="tmp/parent_comment_summary.xlsx",
        help="Path to the Excel file to write (default: %(default)s).",
    )
    return parser.parse_args()


def fetch_rows(client: DatabaseClient) -> List[dict]:
    with client.connection.cursor() as cursor:
        cursor.execute(QUERY)
        return list(cursor.fetchall())


def export_to_excel(rows: List[dict], output_path: Path) -> None:
    df = pd.DataFrame(rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(output_path, index=False)


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).expanduser()

    settings = load_settings()
    client = DatabaseClient(settings.database)

    try:
        rows = fetch_rows(client)
    finally:
        client.close()

    if not rows:
        print("No eligible comments found; nothing exported.")
        return

    export_to_excel(rows, output_path)
    print(f"Exported {len(rows)} rows to {output_path}")


if __name__ == "__main__":
    main()
