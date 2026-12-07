"""SQLite 存储与每日上新、价格变动 Diff 计算模块（仅保留最早价格与最新价格）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3

from src.fetcher import RawItem


@dataclass
class PriceChangeItem:
    item: RawItem
    brand: str
    initial_price: float
    previous_price: float
    current_price: float


@dataclass
class TrackedItem:
    item_id: str
    title: str
    brand: str
    seller: str
    url: str
    cover_img: str
    initial_price: float
    current_price: float
    status: str
    first_seen_at: str
    last_seen_at: str


@dataclass
class DiffResult:
    new_items: list[tuple[RawItem, str]]
    price_changes: list[PriceChangeItem]


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            item_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            brand TEXT NOT NULL,
            seller TEXT NOT NULL,
            url TEXT NOT NULL,
            cover_img TEXT NOT NULL DEFAULT '',
            initial_price REAL NOT NULL,
            current_price REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'on_sale',
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        )
        """
    )
    # 兼容旧表结构：若缺少 initial_price 列则自动迁移
    cols = {row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()}
    if "initial_price" not in cols:
        conn.execute("ALTER TABLE items ADD COLUMN initial_price REAL")
        conn.execute("UPDATE items SET initial_price = current_price WHERE initial_price IS NULL")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id TEXT NOT NULL,
            price REAL NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_price_history_item_id ON price_history (item_id)"
    )


def _trim_price_history(conn: sqlite3.Connection, item_id: str) -> None:
    """仅保留该商品最早的一条与最新的一条价格记录。"""
    rows = conn.execute(
        "SELECT id FROM price_history WHERE item_id = ? ORDER BY id ASC",
        (item_id,),
    ).fetchall()
    if len(rows) <= 2:
        return
    keep_ids = (rows[0][0], rows[-1][0])
    conn.execute(
        "DELETE FROM price_history WHERE item_id = ? AND id NOT IN (?, ?)",
        (item_id, keep_ids[0], keep_ids[1]),
    )


def sync_and_diff(db_path: str | Path, filtered_items: list[tuple[RawItem, str]]) -> DiffResult:
    """将今日有效商品同步到 SQLite，仅保留最早与最新价格，并返回上新与调价结果。"""
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    now = datetime.now().isoformat(timespec="seconds")
    new_items: list[tuple[RawItem, str]] = []
    price_changes: list[PriceChangeItem] = []
    seen_ids: set[str] = set()

    with sqlite3.connect(db_file) as conn:
        _init_schema(conn)

        for item, brand in filtered_items:
            seen_ids.add(item.item_id)
            row = conn.execute(
                "SELECT initial_price, current_price FROM items WHERE item_id = ?",
                (item.item_id,),
            ).fetchone()

            if row is None:
                conn.execute(
                    """
                    INSERT INTO items (
                        item_id, title, brand, seller, url, cover_img,
                        initial_price, current_price, status, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'on_sale', ?, ?)
                    """,
                    (
                        item.item_id,
                        item.title,
                        brand,
                        item.seller,
                        item.url,
                        item.cover_img,
                        item.price,
                        item.price,
                        now,
                        now,
                    ),
                )
                conn.execute(
                    "INSERT INTO price_history (item_id, price, recorded_at) VALUES (?, ?, ?)",
                    (item.item_id, item.price, now),
                )
                new_items.append((item, brand))
            else:
                initial_price = float(row[0]) if row[0] is not None else float(row[1])
                previous_price = float(row[1])
                if abs(item.price - previous_price) > 1e-6:
                    conn.execute(
                        "INSERT INTO price_history (item_id, price, recorded_at) VALUES (?, ?, ?)",
                        (item.item_id, item.price, now),
                    )
                    _trim_price_history(conn, item.item_id)
                    price_changes.append(
                        PriceChangeItem(
                            item=item,
                            brand=brand,
                            initial_price=initial_price,
                            previous_price=previous_price,
                            current_price=item.price,
                        )
                    )

                conn.execute(
                    """
                    UPDATE items
                    SET title = ?, brand = ?, seller = ?, url = ?, cover_img = ?,
                        current_price = ?, status = 'on_sale', last_seen_at = ?
                    WHERE item_id = ?
                    """,
                    (
                        item.title,
                        brand,
                        item.seller,
                        item.url,
                        item.cover_img,
                        item.price,
                        now,
                        item.item_id,
                    ),
                )

        if seen_ids:
            placeholders = ",".join("?" for _ in seen_ids)
            conn.execute(
                f"UPDATE items SET status = 'missing' WHERE status = 'on_sale' AND item_id NOT IN ({placeholders})",
                tuple(seen_ids),
            )

    return DiffResult(new_items=new_items, price_changes=price_changes)


def list_on_sale_items(db_path: str | Path) -> list[TrackedItem]:
    """读取当前所有在售商品（包含最早价格与最新价格），按最新价格升序排列。"""
    db_file = Path(db_path)
    if not db_file.exists():
        return []

    with sqlite3.connect(db_file) as conn:
        _init_schema(conn)
        rows = conn.execute(
            """
            SELECT item_id, title, brand, seller, url, cover_img,
                   initial_price, current_price, status, first_seen_at, last_seen_at
            FROM items
            WHERE status = 'on_sale'
            ORDER BY current_price ASC, last_seen_at DESC
            """
        ).fetchall()

    return [
        TrackedItem(
            item_id=r[0],
            title=r[1],
            brand=r[2],
            seller=r[3],
            url=r[4],
            cover_img=r[5],
            initial_price=float(r[6]),
            current_price=float(r[7]),
            status=r[8],
            first_seen_at=r[9],
            last_seen_at=r[10],
        )
        for r in rows
    ]
