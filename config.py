"""Configuration settings for GamePulse Official Game News Hub."""

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DB_PATH = os.path.join(DATA_DIR, "game_news.db")

HOST = os.environ.get("GAMEPULSE_HOST", "127.0.0.1")
PORT = int(os.environ.get("GAMEPULSE_PORT", "8080"))

REQUEST_TIMEOUT = 10
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
