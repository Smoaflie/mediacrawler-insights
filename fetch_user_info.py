from __future__ import annotations

import argparse
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

from config import load_settings
from database import DatabaseClient

PROFILE_URL_TEMPLATE = "https://www.xiaohongshu.com/user/profile/{user_id}"


COOKIE_POOL = [
    "gid=yj0KYj00dY3Jyj0KYj0jJAW1K01S38YydhkyEhTMx4lF1K28j1U3qq88848W4KW8KJqqYjK0; websectiga=16f444b9ff5e3d7e258b5f7674489196303a0b160e16647c6c2b4dcb609f4134; sec_poison_id=9472dbb5-ebb1-41f4-92af-b5051928181f; acw_tc=0a00d96117626920407715591ed109cc03133e106e36d4ebfa1ef612b2580c; abRequestId=99e5221d-2b32-5aee-b9a8-1bfb9c6413b7; webBuild=4.84.4; xsecappid=xhs-pc-web; a1=19a68a20af3n5b95erc464ngo9hugnrph2augfzpd50000153211; webId=d5bd7a8d51b37462ca0f12f895580b29; web_session=040069b90b7b426581e28ec3253b4b6407deed; loadts=1762692085868"
]



def _extract_text(element) -> Optional[str]:
    if element is None:
        return None
    text = element.get_text(strip=True)
    return text or None


def _parse_gender_from_svg(soup: BeautifulSoup) -> Optional[int]:
    svg = soup.select_one(".user-tags .gender use")
    if not svg:
        return None
    href = svg.get("xlink:href") or svg.get("href") or ""
    href = href.lower()
    if "female" in href:
        return 2
    if "male" in href:
        return 1
    return None


def _parse_address(soup: BeautifulSoup) -> Optional[str]:
    for tag_item in soup.select(".user-tags .tag-item"):
        text = tag_item.get_text(strip=True)
        if text and text not in {"男", "女"}:
            return text
    return None


def parse_profile_html(html: str) -> Dict[str, Optional[str]]:
    """Extract user metadata from structured DOM nodes."""
    soup = BeautifulSoup(html, "html.parser")
    data: Dict[str, Optional[str]] = {}

    nickname = _extract_text(soup.select_one(".user-name"))
    if nickname:
        data["nickname"] = nickname

    red_id_text = _extract_text(soup.select_one(".user-redId"))
    if red_id_text:
        if "：" in red_id_text:
            red_id_text = red_id_text.split("：", 1)[1]
        data["red_id"] = red_id_text.strip()

    ip_text = _extract_text(soup.select_one(".user-IP"))
    if ip_text:
        ip_text = ip_text.replace("IP属地", "").replace("：", "").strip()
        data["ip_location"] = ip_text

    description = _extract_text(soup.select_one(".user-desc"))
    if description:
        data["description"] = description

    address = _parse_address(soup)
    if address:
        data["address"] = address

    gender_code = _parse_gender_from_svg(soup)
    if gender_code is not None:
        data["gender"] = gender_code

    return data


def fetch_profile_html(
    session: requests.Session, user_id: str, timeout: int, headers: Dict[str, str]
) -> str:
    url = PROFILE_URL_TEMPLATE.format(user_id=user_id)
    response = session.get(url, timeout=timeout, headers=headers)
    # response.raise_for_status()
    return response.text


class UserInfoFetcher:
    def __init__(self, limit: Optional[int], timeout: int, workers: int, sleep: float):
        self.settings = load_settings()
        self.db = DatabaseClient(self.settings.database)
        self.limit = limit
        self.timeout = timeout
        self.workers = max(1, workers)
        self.sleep = sleep
        self.cookies_pool = COOKIE_POOL

    def run(self) -> None:
        self.db.ensure_user_info_table()
        source_ids = self.db.fetch_all_user_ids()
        existing_ids = self.db.fetch_existing_user_ids()
        pending_ids = [uid for uid in source_ids if uid not in existing_ids]

        if self.limit:
            pending_ids = pending_ids[: self.limit]

        total = len(pending_ids)
        print(f"待处理用户数：{total}，数据库已有 {len(existing_ids)} 条记录。")
        if total == 0:
            self.db.close()
            return

        executor = ThreadPoolExecutor(
            max_workers=self.workers,
            thread_name_prefix="user-fetcher",
        )
        results = 0
        progress = tqdm(total=total, desc="Fetching users", unit="user")

        try:
            future_to_user = {}
            for idx, user_id in enumerate(pending_ids):
                header = self._select_header(idx)
                future = executor.submit(
                    self._fetch_single_user, user_id, header, self.timeout, self.sleep
                )
                future_to_user[future] = user_id

            for future in as_completed(future_to_user):
                user_id = future_to_user[future]
                try:
                    record = future.result()
                    if record:
                        self.db.upsert_user_info(user_id, record)
                        results += 1
                    else:
                        progress.write(f"[信息] user_id={user_id} 未解析到有效数据。")
                except KeyboardInterrupt:
                    print("\n检测到 Ctrl+C，正在停止抓取…")
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise
                except Exception as exc:  # noqa: BLE001
                    progress.write(f"[警告] user_id={user_id} 抓取失败：{exc}")
                finally:
                    progress.update(1)
        finally:
            progress.close()
            executor.shutdown(wait=False, cancel_futures=True)
            self.db.close()
        print(f"用户信息采集完成，共成功写入 {results} 条记录。")

    @staticmethod
    def _fetch_single_user(
        user_id: str, headers: Dict[str, str], timeout: int, sleep_interval: float
    ) -> Optional[Dict[str, str]]:
        session = requests.Session()
        session.headers.update(headers)
        max_retries = 3
        try:
            for attempt in range(1, max_retries + 1):
                try:
                    html = fetch_profile_html(session, user_id, timeout, headers)
                    parsed = parse_profile_html(html)
                    if not parsed:
                        return None
                    return {
                        **parsed,
                        "profile_url": PROFILE_URL_TEMPLATE.format(user_id=user_id),
                        "raw_json": json.dumps(parsed, ensure_ascii=False),
                    }
                except requests.RequestException:
                    if attempt == max_retries:
                        raise
                    backoff = sleep_interval or 1.0
                    time.sleep(backoff * attempt * random.uniform(0.8, 1.2))
        finally:
            session.close()
            if sleep_interval > 0:
                time.sleep(sleep_interval * random.uniform(0.8, 1.2))

    def _select_header(self, idx: int) -> Dict[str, str]:
        if not self.cookies_pool:
            return {}
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Cache-Control": "max-age=0",
            "DNT": "1",
            "Priority": "u=0, i",
            "Sec-CH-UA": "\"Chromium\";v=\"142\", \"Microsoft Edge\";v=\"142\", \"Not_A Brand\";v=\"99\"",
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": "\"Windows\"",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0"
        }

        headers["Cookie"] = self.cookies_pool[idx % len(self.cookies_pool)]
        return headers

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch xiaohongshu user info by user_id.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="最多处理的用户数量，默认处理全部缺失记录。",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="HTTP 请求超时时间（秒）。",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="并发抓取线程数（默认 4）。",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=1.5,
        help="每次请求后的随机休眠基准值（秒，默认 1.5）。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    fetcher = UserInfoFetcher(
        limit=args.limit,
        timeout=args.timeout,
        workers=args.workers,
        sleep=args.sleep,
    )
    try:
        fetcher.run()
    except KeyboardInterrupt:
        print("已收到中断信号，程序终止。")


if __name__ == "__main__":
    main()
