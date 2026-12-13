"""SQLite database initialization and CRUD helpers."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from config import DATA_DIR, DB_PATH


def utc_now_iso() -> str:
    """Return current UTC/local-friendly ISO timestamp string."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_conn():
    """Yield a sqlite3 connection with Row factory and foreign keys enabled."""
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create tables and indexes if they do not exist."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                english_name TEXT DEFAULT '',
                developer TEXT DEFAULT '',
                icon_emoji TEXT DEFAULT '',
                icon_url TEXT DEFAULT '',
                banner_url TEXT DEFAULT '',
                accent_color TEXT DEFAULT '#60A5FA',
                tags_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_slug TEXT NOT NULL,
                platform TEXT NOT NULL,
                source_name TEXT NOT NULL,
                collector_type TEXT NOT NULL,
                config_json TEXT DEFAULT '{}',
                official_url TEXT DEFAULT '',
                enabled INTEGER DEFAULT 1,
                last_sync_at TEXT DEFAULT '',
                last_status TEXT DEFAULT 'idle',
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (game_slug) REFERENCES games(slug) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS news_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT NOT NULL,
                game_slug TEXT NOT NULL,
                platform TEXT NOT NULL,
                source_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                summary TEXT DEFAULT '',
                content TEXT DEFAULT '',
                cover_image TEXT DEFAULT '',
                original_url TEXT DEFAULT '',
                category TEXT DEFAULT '官方公告',
                is_official INTEGER DEFAULT 1,
                is_pinned INTEGER DEFAULT 0,
                is_bookmarked INTEGER DEFAULT 0,
                published_at TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                UNIQUE(source_id, external_id),
                FOREIGN KEY (game_slug) REFERENCES games(slug) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_news_published ON news_items(published_at DESC);
            CREATE INDEX IF NOT EXISTS idx_news_game ON news_items(game_slug);
            CREATE INDEX IF NOT EXISTS idx_news_platform ON news_items(platform);
            CREATE INDEX IF NOT EXISTS idx_news_category ON news_items(category);
            """
        )
        # Safe lightweight migration for existing databases
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(games)").fetchall()
        }
        if "icon_url" not in existing_cols:
            conn.execute("ALTER TABLE games ADD COLUMN icon_url TEXT DEFAULT ''")
        if "banner_url" not in existing_cols:
            conn.execute("ALTER TABLE games ADD COLUMN banner_url TEXT DEFAULT ''")


def list_games() -> list[dict]:
    """Return all registered games with news counts."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT g.*, COUNT(n.id) AS news_count
            FROM games g
            LEFT JOIN news_items n ON g.slug = n.game_slug
            GROUP BY g.id
            ORDER BY news_count DESC, g.id ASC
            """
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["tags"] = json.loads(item.pop("tags_json") or "[]")
            except json.JSONDecodeError:
                item["tags"] = []
            result.append(item)
        return result


def create_game(
    slug: str,
    name: str,
    english_name: str = "",
    developer: str = "",
    icon_emoji: str = "",
    icon_url: str = "",
    banner_url: str = "",
    accent_color: str = "#60A5FA",
    tags: list[str] | None = None,
) -> dict:
    """Insert or update icon assets for an existing game by slug."""
    now = utc_now_iso()
    tags_json = json.dumps(tags or [], ensure_ascii=False)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO games
            (slug, name, english_name, developer, icon_emoji, icon_url, banner_url, accent_color, tags_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (slug, name, english_name, developer, icon_emoji, icon_url, banner_url, accent_color, tags_json, now),
        )
        if icon_url or banner_url:
            conn.execute(
                """
                UPDATE games
                SET icon_url = CASE WHEN ? != '' THEN ? ELSE icon_url END,
                    banner_url = CASE WHEN ? != '' THEN ? ELSE banner_url END
                WHERE slug = ?
                """,
                (icon_url, icon_url, banner_url, banner_url, slug),
            )
        row = conn.execute("SELECT * FROM games WHERE slug = ?", (slug,)).fetchone()
        data = dict(row)
        data["tags"] = json.loads(data.pop("tags_json") or "[]")
        return data


def list_sources(only_enabled: bool = False) -> list[dict]:
    """Return configured news sources joined with game info."""
    query = """
        SELECT s.*, g.name AS game_name, g.icon_emoji AS game_emoji,
               g.icon_url AS game_icon_url, g.banner_url AS game_banner_url,
               COUNT(n.id) AS item_count
        FROM sources s
        JOIN games g ON s.game_slug = g.slug
        LEFT JOIN news_items n ON s.id = n.source_id
    """
    if only_enabled:
        query += " WHERE s.enabled = 1"
    query += " GROUP BY s.id ORDER BY s.enabled DESC, s.id ASC"

    with get_conn() as conn:
        rows = conn.execute(query).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["config"] = json.loads(item.pop("config_json") or "{}")
            except json.JSONDecodeError:
                item["config"] = {}
            item["enabled"] = bool(item["enabled"])
            result.append(item)
        return result


def create_source(
    game_slug: str,
    platform: str,
    source_name: str,
    collector_type: str,
    config: dict | None = None,
    official_url: str = "",
    enabled: bool = True,
) -> dict:
    """Create a new collector source."""
    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sources
            (game_slug, platform, source_name, collector_type, config_json, official_url, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_slug,
                platform,
                source_name,
                collector_type,
                json.dumps(config or {}, ensure_ascii=False),
                official_url,
                1 if enabled else 0,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (cur.lastrowid,)).fetchone()
        data = dict(row)
        data["config"] = json.loads(data.pop("config_json") or "{}")
        data["enabled"] = bool(data["enabled"])
        return data


def update_source_status(source_id: int, status: str, error: str = "") -> None:
    """Update sync timestamp and status of a source."""
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE sources
            SET last_sync_at = ?, last_status = ?, last_error = ?
            WHERE id = ?
            """,
            (utc_now_iso(), status, error[:500], source_id),
        )


def toggle_source_enabled(source_id: int, enabled: bool) -> dict | None:
    """Enable or disable a news source."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE sources SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, source_id),
        )
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["config"] = json.loads(data.pop("config_json") or "{}")
        data["enabled"] = bool(data["enabled"])
        return data


def upsert_news_items(items: list[dict]) -> int:
    """Insert or update news items while preserving bookmark state. Returns count of newly inserted items."""
    if not items:
        return 0
    now = utc_now_iso()
    inserted = 0
    with get_conn() as conn:
        for item in items:
            exists = conn.execute(
                "SELECT id FROM news_items WHERE source_id = ? AND external_id = ?",
                (item["source_id"], item["external_id"]),
            ).fetchone()
            if exists:
                conn.execute(
                    """
                    UPDATE news_items
                    SET title = ?, summary = ?, content = ?, cover_image = ?,
                        original_url = ?, category = ?, published_at = ?, fetched_at = ?
                    WHERE id = ?
                    """,
                    (
                        item["title"],
                        item.get("summary", ""),
                        item.get("content", ""),
                        item.get("cover_image", ""),
                        item.get("original_url", ""),
                        item.get("category", "官方公告"),
                        item["published_at"],
                        now,
                        exists["id"],
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO news_items
                    (external_id, game_slug, platform, source_id, title, summary, content,
                     cover_image, original_url, category, is_official, is_pinned,
                     is_bookmarked, published_at, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["external_id"],
                        item["game_slug"],
                        item["platform"],
                        item["source_id"],
                        item["title"],
                        item.get("summary", ""),
                        item.get("content", ""),
                        item.get("cover_image", ""),
                        item.get("original_url", ""),
                        item.get("category", "官方公告"),
                        1 if item.get("is_official", True) else 0,
                        1 if item.get("is_pinned", False) else 0,
                        1 if item.get("is_bookmarked", False) else 0,
                        item["published_at"],
                        now,
                    ),
                )
                inserted += 1
    return inserted


def query_news(
    game_slug: str = "",
    platform: str = "",
    category: str = "",
    search: str = "",
    bookmarked_only: bool = False,
    limit: int = 80,
    offset: int = 0,
) -> dict:
    """Filter and return news items with game/source metadata and total count."""
    conditions = []
    params: list = []

    if game_slug and game_slug != "all":
        conditions.append("n.game_slug = ?")
        params.append(game_slug)
    if platform and platform != "all":
        conditions.append("n.platform = ?")
        params.append(platform)
    if category and category != "all":
        conditions.append("n.category = ?")
        params.append(category)
    if bookmarked_only:
        conditions.append("n.is_bookmarked = 1")
    if search:
        like = f"%{search.strip()}%"
        conditions.append("(n.title LIKE ? OR n.summary LIKE ? OR g.name LIKE ?)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with get_conn() as conn:
        total = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM news_items n
            JOIN games g ON n.game_slug = g.slug
            {where_sql}
            """,
            params,
        ).fetchone()["cnt"]

        rows = conn.execute(
            f"""
            SELECT n.*, g.name AS game_name, g.icon_emoji AS game_emoji,
                   g.icon_url AS game_icon_url, g.banner_url AS game_banner_url,
                   g.accent_color AS game_color, g.developer AS game_developer,
                   s.source_name, s.collector_type
            FROM news_items n
            JOIN games g ON n.game_slug = g.slug
            JOIN sources s ON n.source_id = s.id
            {where_sql}
            ORDER BY n.is_pinned DESC, n.published_at DESC, n.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        items = []
        for row in rows:
            d = dict(row)
            d["is_official"] = bool(d["is_official"])
            d["is_pinned"] = bool(d["is_pinned"])
            d["is_bookmarked"] = bool(d["is_bookmarked"])
            items.append(d)

        return {"total": total, "items": items}


def toggle_bookmark(news_id: int) -> dict | None:
    """Toggle bookmark state of a news item."""
    with get_conn() as conn:
        row = conn.execute("SELECT id, is_bookmarked FROM news_items WHERE id = ?", (news_id,)).fetchone()
        if not row:
            return None
        new_val = 0 if row["is_bookmarked"] else 1
        conn.execute("UPDATE news_items SET is_bookmarked = ? WHERE id = ?", (new_val, news_id))
        return {"id": news_id, "is_bookmarked": bool(new_val)}


def get_stats() -> dict:
    """Return aggregate statistics for the dashboard."""
    with get_conn() as conn:
        total_news = conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0]
        total_games = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
        active_sources = conn.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1").fetchone()[0]
        bookmarked_count = conn.execute("SELECT COUNT(*) FROM news_items WHERE is_bookmarked = 1").fetchone()[0]

        platform_rows = conn.execute(
            """
            SELECT platform, COUNT(*) AS count
            FROM news_items
            GROUP BY platform
            ORDER BY count DESC
            """
        ).fetchall()

        category_rows = conn.execute(
            """
            SELECT category, COUNT(*) AS count
            FROM news_items
            GROUP BY category
            ORDER BY count DESC
            """
        ).fetchall()

        last_sync_row = conn.execute(
            "SELECT MAX(last_sync_at) AS latest FROM sources WHERE last_sync_at != ''"
        ).fetchone()

        return {
            "total_news": total_news,
            "total_games": total_games,
            "active_sources": active_sources,
            "bookmarked_count": bookmarked_count,
            "last_sync_at": last_sync_row["latest"] if last_sync_row and last_sync_row["latest"] else "",
            "platforms": [dict(r) for r in platform_rows],
            "categories": [dict(r) for r in category_rows],
        }
