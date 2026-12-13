"""Main HTTP server and REST API for GamePulse Official Game News Hub."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import re
import threading
from urllib.parse import parse_qs, unquote, urlparse

from collectors import sync_all_sources, sync_single_source
from config import HOST, PORT, STATIC_DIR
from database import (
    create_game,
    create_source,
    get_stats,
    init_db,
    list_games,
    list_sources,
    query_news,
    toggle_bookmark,
    toggle_source_enabled,
    upsert_news_items,
    utc_now_iso,
)
from seed_data import ensure_seed_data


_SYNC_LOCK = threading.Lock()


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip().lower()).strip("-")
    return cleaned or f"game-{abs(hash(text)) % 100000}"


def _lookup_official_icon(name: str) -> str:
    """Best-effort lookup for an official game app icon URL via App Store CN search."""
    try:
        import requests

        resp = requests.get(
            "https://itunes.apple.com/search",
            params={"term": name, "country": "cn", "entity": "software", "limit": 1},
            timeout=4,
        )
        results = resp.json().get("results", [])
        if results:
            return results[0].get("artworkUrl512") or results[0].get("artworkUrl100") or ""
    except Exception:
        pass
    return ""


class GamePulseHandler(BaseHTTPRequestHandler):
    """Serve static frontend assets and JSON REST API endpoints."""

    server_version = "GamePulse/1.0"

    def log_message(self, format: str, *args) -> None:
        # Keep console output concise
        print(f"[{self.log_date_time_string()}] {format % args}")

    def _send_json(self, payload: dict | list, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, req_path: str) -> None:
        rel_path = "index.html" if req_path in ("", "/") else req_path.lstrip("/")
        safe_path = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
        if not safe_path.startswith(os.path.abspath(STATIC_DIR)) or not os.path.isfile(safe_path):
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        mime_type, _ = mimetypes.guess_type(safe_path)
        if safe_path.endswith(".css"):
            mime_type = "text/css; charset=utf-8"
        elif safe_path.endswith(".js"):
            mime_type = "application/javascript; charset=utf-8"
        elif safe_path.endswith(".html"):
            mime_type = "text/html; charset=utf-8"
        elif not mime_type:
            mime_type = "application/octet-stream"

        with open(safe_path, "rb") as f:
            content = f.read()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"status": "ok", "time": utc_now_iso()})
            return

        if path == "/api/stats":
            self._send_json(get_stats())
            return

        if path == "/api/games":
            self._send_json({"games": list_games()})
            return

        if path == "/api/sources":
            self._send_json({"sources": list_sources()})
            return

        if path == "/api/news":
            game_slug = qs.get("game", [""])[0]
            platform = qs.get("platform", [""])[0]
            category = qs.get("category", [""])[0]
            search = qs.get("q", [""])[0]
            bookmarked_only = qs.get("bookmarked", [""])[0] in ("1", "true", "yes")
            limit = min(int(qs.get("limit", ["80"])[0] or 80), 200)
            offset = max(int(qs.get("offset", ["0"])[0] or 0), 0)

            data = query_news(
                game_slug=game_slug,
                platform=platform,
                category=category,
                search=search,
                bookmarked_only=bookmarked_only,
                limit=limit,
                offset=offset,
            )
            self._send_json(data)
            return

        if path.startswith("/api/"):
            self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        try:
            if path == "/api/sync":
                with _SYNC_LOCK:
                    report = sync_all_sources()
                self._send_json(report)
                return

            m_src_sync = re.fullmatch(r"/api/sources/(\d+)/sync", path)
            if m_src_sync:
                source_id = int(m_src_sync.group(1))
                matched = [s for s in list_sources() if s["id"] == source_id]
                if not matched:
                    self._send_json({"error": "Source not found"}, HTTPStatus.NOT_FOUND)
                    return
                with _SYNC_LOCK:
                    result = sync_single_source(matched[0])
                self._send_json(result)
                return

            m_src_toggle = re.fullmatch(r"/api/sources/(\d+)/toggle", path)
            if m_src_toggle:
                source_id = int(m_src_toggle.group(1))
                body = self._read_json_body()
                updated = toggle_source_enabled(source_id, bool(body.get("enabled", True)))
                if not updated:
                    self._send_json({"error": "Source not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"source": updated})
                return

            m_bookmark = re.fullmatch(r"/api/news/(\d+)/bookmark", path)
            if m_bookmark:
                news_id = int(m_bookmark.group(1))
                result = toggle_bookmark(news_id)
                if not result:
                    self._send_json({"error": "News item not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(result)
                return

            if path == "/api/games":
                body = self._read_json_body()
                name = (body.get("name") or "").strip()
                if not name:
                    self._send_json({"error": "游戏名称不能为空"}, HTTPStatus.BAD_REQUEST)
                    return
                slug = (body.get("slug") or "").strip() or _slugify(body.get("english_name") or name)
                icon_url = (body.get("icon_url") or "").strip() or _lookup_official_icon(name)
                game = create_game(
                    slug=slug,
                    name=name,
                    english_name=(body.get("english_name") or "").strip(),
                    developer=(body.get("developer") or "").strip(),
                    icon_emoji=(body.get("icon_emoji") or "").strip(),
                    icon_url=icon_url,
                    banner_url=(body.get("banner_url") or "").strip(),
                    accent_color=(body.get("accent_color") or "#60A5FA").strip(),
                    tags=body.get("tags") or [],
                )
                self._send_json({"game": game}, HTTPStatus.CREATED)
                return

            if path == "/api/sources":
                body = self._read_json_body()
                game_slug = (body.get("game_slug") or "").strip()
                platform = (body.get("platform") or "").strip()
                source_name = (body.get("source_name") or "").strip()
                collector_type = (body.get("collector_type") or "").strip()
                official_url = (body.get("official_url") or "").strip()
                config = body.get("config") or {}

                if not (game_slug and platform and source_name and collector_type):
                    self._send_json(
                        {"error": "请填写完整的游戏、平台、源名称和采集类型"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                source = create_source(
                    game_slug=game_slug,
                    platform=platform,
                    source_name=source_name,
                    collector_type=collector_type,
                    config=config,
                    official_url=official_url,
                    enabled=True,
                )
                sync_report = None
                if body.get("sync_now", True) and collector_type in ("steam", "mihoyo_ann", "rss"):
                    with _SYNC_LOCK:
                        sync_report = sync_single_source(source)
                self._send_json({"source": source, "sync": sync_report}, HTTPStatus.CREATED)
                return

            if path == "/api/news/manual":
                body = self._read_json_body()
                game_slug = (body.get("game_slug") or "").strip()
                platform = (body.get("platform") or "官方网站").strip()
                title = (body.get("title") or "").strip()
                if not (game_slug and title):
                    self._send_json({"error": "请选择游戏并填写资讯标题"}, HTTPStatus.BAD_REQUEST)
                    return

                sources = [s for s in list_sources() if s["game_slug"] == game_slug]
                if sources:
                    source_id = sources[0]["id"]
                else:
                    created = create_source(
                        game_slug=game_slug,
                        platform=platform,
                        source_name=f"{game_slug} 手动收录",
                        collector_type="curated",
                        official_url=(body.get("original_url") or "").strip(),
                    )
                    source_id = created["id"]

                now_str = utc_now_iso()
                inserted = upsert_news_items(
                    [
                        {
                            "external_id": f"manual-{abs(hash(title + now_str))}",
                            "game_slug": game_slug,
                            "platform": platform,
                            "source_id": source_id,
                            "title": title,
                            "summary": (body.get("summary") or body.get("content") or title)[:160],
                            "content": (body.get("content") or body.get("summary") or title).strip(),
                            "cover_image": (body.get("cover_image") or "").strip(),
                            "original_url": (body.get("original_url") or "").strip(),
                            "category": (body.get("category") or "官方公告").strip(),
                            "is_official": True,
                            "is_pinned": bool(body.get("is_pinned", False)),
                            "published_at": now_str,
                        }
                    ]
                )
                self._send_json({"inserted": inserted}, HTTPStatus.CREATED)
                return

            self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)
        except json.JSONDecodeError:
            self._send_json({"error": "Invalid JSON payload"}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)


def bootstrap() -> None:
    """Initialize database, seed defaults, and perform an initial background sync."""
    init_db()
    ensure_seed_data()

    def _bg_sync():
        with _SYNC_LOCK:
            report = sync_all_sources()
            print(
                f"[Bootstrap Sync] live_ok={report['live_ok']}, "
                f"fetched={report['total_fetched']}, inserted={report['total_inserted']}"
            )

    threading.Thread(target=_bg_sync, daemon=True).start()


def main() -> None:
    bootstrap()
    server = ThreadingHTTPServer((HOST, PORT), GamePulseHandler)
    print(f"GamePulse server running at http://{HOST}:{PORT}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down GamePulse server...")
        server.server_close()


if __name__ == "__main__":
    main()
