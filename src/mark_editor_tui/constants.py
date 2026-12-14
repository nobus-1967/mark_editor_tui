"""Application constants for Mark Editor TUI."""

from __future__ import annotations

from pathlib import Path

APP_NAME = "Mark Editor TUI"
VERSION = "1.0.0"
RELEASE = "2026.11"

CONFIG_DIR = Path.home() / ".config" / "mark_editor_tui"
THEME_FILE = CONFIG_DIR / "theme.json"

CACHE_DIR = Path.home() / ".cache" / "mark_editor_tui"
TEMP_MD = "Temp.md"

THEMES: tuple[str, ...] = ("default", "green", "magenta", "blue")
DEFAULT_THEME = "default"

EMOJIS: list[str] = [
    "joy",
    "smile",
    "heart",
    "thumbsup",
    "thumbsdown",
    "wink",
    "tada",
    "rocket",
    "fire",
    "star",
    "cry",
    "thinking",
    "100",
    "sparkles",
    "eyes",
    "bulb",
    "warning",
    "ok",
    "check_mark",
]

SPECIAL_SIGNS: list[str] = [
    "(c)",
    "(tm)",
    "(r)",
    "+/-",
    "!=",
    "<=",
    ">=",
    "<=>",
    "->",
    "<-",
    "=>",
    "^|^",
    "v|v",
    "1/2",
    "1/3",
    "2/3",
    "1/4",
    "3/4",
    "--",
    "---",
    "...",
    "&/",
    "&\\",
    "\\<<",
    ">>",
    "\\``",
    "\\''",
    "``",
    "''",
    "^\\",
    "@\\",
    "@{",
    "}@",
    "\\@",
    "&^",
]

LANGUAGE_CODES: list[str] = [
    "en",
    "de",
    "fr",
    "it",
    "pt",
    "es",
    "ru",
    "uk",
    "el",
    "ja",
    "ko",
    "zh-Hans-CN",
    "zh-Hant-TW",
]

LANGUAGE_TAGS: dict[str, str] = {
    "Basic English": "en",
    "German": "de",
    "French": "fr",
    "Italian": "it",
    "Portuguese": "pt",
    "Spanish": "es",
    "Russian": "ru",
    "Ukrainian": "uk",
    "Modern Greek": "el",
    "Japanese": "ja",
    "Korean": "ko",
    "Simplified Chinese (China)": "zh-Hans-CN",
    "Traditional Chinese (Taiwan)": "zh-Hant-TW",
}

CONVERT_FORMATS: dict[str, tuple[str, str]] = {
    "html": (".html", "portrait"),
    "text": (".txt", "portrait"),
    "pdf": (".pdf", "portrait"),
    "pdf_landscape": (".pdf", "landscape"),
}
