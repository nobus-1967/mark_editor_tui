"""Helper utilities for Mark Editor TUI.

This module provides theme/config persistence, cache/temp-file management,
Markdown conversion helpers, and table-of-contents operations.
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from mark_editor_tui.constants import (
    CACHE_DIR,
    CONFIG_DIR,
    CONVERT_FORMATS,
    DEFAULT_THEME,
    TEMP_MD,
    THEME_FILE,
    THEMES,
)
from mark_editor_tui.markdown_to_html5 import MarkdownToHTML
from mark_editor_tui.markdown_to_txt import markdown_to_txt


def _read_config() -> dict:
    """Read ``theme.json`` as a dictionary, falling back to an empty config."""
    with contextlib.suppress(OSError, ValueError, TypeError):
        data = json.loads(THEME_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _write_config(**updates: object) -> None:
    """Merge *updates* into ``theme.json`` while ignoring write failures."""
    with contextlib.suppress(OSError, TypeError, ValueError):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = _read_config()
        data.update(updates)
        THEME_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_theme() -> str:
    """Load the saved appearance mode from the theme configuration file."""
    name = str(_read_config().get("mode", DEFAULT_THEME)).lower()
    return name if name in THEMES else DEFAULT_THEME


def save_theme(name: str) -> None:
    """Save the current appearance mode."""
    _write_config(mode=name)


def ensure_cache_dir() -> Path:
    """Create and return the application cache directory."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR


def get_temp_md_path(current_file: Path | None) -> Path:
    """Return the temporary Markdown path for the current document.

    Unsaved buffers use ``~/.cache/mark_editor_tui/Temp.md``. Open files use a
    sibling ``~<name>.md`` file so temporary data stays near the source file.
    """
    if current_file is None:
        return ensure_cache_dir() / TEMP_MD
    return current_file.parent / f"~{current_file.name}"


def save_temp_md(text: str, current_file: Path | None) -> None:
    """Save *text* to the temporary Markdown file for *current_file*."""
    path = get_temp_md_path(current_file)
    path.write_text(text, encoding="utf-8")


def load_temp_md(current_file: Path | None) -> str | None:
    """Load text from the temporary Markdown file.

    Returns ``None`` when the file is missing or cannot be read.
    """
    path = get_temp_md_path(current_file)
    try:
        if path.exists():
            return path.read_text(encoding="utf-8")
    except Exception:
        return None
    return None


def _delete_tilde_files(directory: Path, suffix: str) -> None:
    """Delete ``~*<suffix>`` files in *directory* on a best-effort basis."""
    try:
        if directory.exists():
            for path in directory.iterdir():
                if (
                    path.is_file()
                    and path.name.startswith("~")
                    and path.name.endswith(suffix)
                ):
                    path.unlink()
    except Exception:
        return


def cleanup_temp_md(directory: Path) -> None:
    """Delete temporary Markdown files (``~*.md``) in *directory*."""
    _delete_tilde_files(directory, ".md")


def cleanup_temp_html(directory: Path) -> None:
    """Delete temporary HTML files (``~*.html``) in *directory*."""
    _delete_tilde_files(directory, ".html")


def clear_pending_text() -> None:
    """Delete the cached unsaved-buffer file used for session restore."""
    (ensure_cache_dir() / TEMP_MD).unlink(missing_ok=True)


@lru_cache(maxsize=1)
def get_converter() -> MarkdownToHTML:
    """Return the singleton Markdown-to-HTML converter."""
    return MarkdownToHTML()


def md_to_html(text: str, *, page_layout: str = "portrait") -> str:
    """Convert Markdown *text* to a complete styled HTML5 document."""
    converter = get_converter()
    html = converter.convert(text, page_layout=page_layout)
    if html:
        return html
    return converter.empty_document(page_layout)


def md_to_plain(text: str) -> str:
    """Convert Markdown *text* to plain TXT using the local TXT converter."""
    return markdown_to_txt(text)


def conversion_settings(key: str) -> tuple[str, str]:
    """Map an export format key to ``(extension, page_layout)``."""
    return CONVERT_FORMATS.get(key, (".txt", "portrait"))


def _pdf_html_path(output: Path, source_file: Path | None) -> Path:
    """Return a free temporary HTML path for Chromium PDF printing."""
    if source_file is None:
        directory, stem = output.parent, "document"
    else:
        directory, stem = source_file.parent.resolve(), source_file.stem
    path = directory / f"{stem}.html"
    if not path.exists():
        return path
    alternate = directory / f"~~{stem}.html"
    if alternate.exists():
        raise FileExistsError(f"Temporary HTML file already exists: {alternate}")
    return alternate


def md_to_pdf(
    text: str,
    path: str,
    *,
    source_file: Path | None = None,
    page_layout: str = "portrait",
) -> None:
    """Save Markdown *text* as PDF via a temporary HTML file printed by Chromium."""
    output = Path(path).resolve()
    html_path = _pdf_html_path(output, source_file)
    try:
        html_path.write_text(
            md_to_html(text, page_layout=page_layout), encoding="utf-8"
        )
        subprocess.run(
            [
                "chromium",
                "--headless",
                "--no-pdf-header-footer",
                f"--print-to-pdf={output}",
                str(html_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Chromium is required for PDF export") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or exc.stdout.strip()
        raise RuntimeError(
            message or f"Chromium failed with code {exc.returncode}"
        ) from exc
    finally:
        html_path.unlink(missing_ok=True)


def _write_export(
    ext: str, content: str, path: Path, source_file: Path | None, page_layout: str
) -> None:
    """Write Markdown *content* to *path* in the requested export format."""
    if ext == ".html":
        path.write_text(md_to_html(content, page_layout=page_layout), encoding="utf-8")
    elif ext == ".txt":
        path.write_text(md_to_plain(content), encoding="utf-8")
    else:
        md_to_pdf(content, str(path), source_file=source_file, page_layout=page_layout)


TOC_BEGIN_MARKER = "[TOC: Begin]: #"
TOC_END_MARKER = "[TOC: End]: #"
TOC_HEADING_LABEL = "Table of Contents"

_TOC_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_TOC_ID_RE = re.compile(r"\s*\{#[^{}]*\}\s*$")
_TOC_ID_TEXT_RE = re.compile(r"\{#([^{}]*)\}\s*$")
_AUTO_ID_RE = re.compile(r"h\d+-\d+")


def _find_toc_block(lines: list[str], fold_lead: bool = True) -> tuple[int, int] | None:
    """Return ``[begin, end]`` line indices of the TOC block in *lines*.

    The block spans from the begin marker to the end marker plus its separating
    ``***`` rule and one following blank line. When *fold_lead* is set, one
    adjacent blank line before the marker is included too.
    """
    begin = next(
        (
            index
            for index, line in enumerate(lines)
            if line.rstrip() == TOC_BEGIN_MARKER
        ),
        None,
    )
    if begin is None:
        return None
    if fold_lead and begin > 0 and not lines[begin - 1].strip():
        begin -= 1
    end = next(
        (
            index
            for index in range(begin + 1, len(lines))
            if lines[index].rstrip() == TOC_END_MARKER
        ),
        None,
    )
    if end is None:
        return None
    cursor = end + 1
    if cursor < len(lines) and not lines[cursor].strip():
        cursor += 1
    if cursor < len(lines) and lines[cursor].strip() == "***":
        end = cursor
        cursor += 1
        if cursor < len(lines) and not lines[cursor].strip():
            end = cursor
    return begin, end


def _process_headings(
    lines: list[str],
    refresh_auto: bool,
    skip: tuple[int, int] | None = None,
) -> tuple[list[tuple[int, str, str]], int | None]:
    """Assign heading IDs in place and return TOC entries and the H1 anchor."""
    counters: dict[int, int] = {}
    entries: list[tuple[int, str, str]] = []
    insert_idx: int | None = None
    in_fence = False
    for index, line in enumerate(lines):
        if skip is not None and skip[0] <= index <= skip[1]:
            continue
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _TOC_HEADING_RE.match(line)
        if not match:
            continue
        level = len(match.group(1))
        if insert_idx is None and level == 1:
            insert_idx = index + 1
        if level < 2:
            continue
        counters[level] = counters.get(level, 0) + 1
        title = _TOC_ID_RE.sub("", match.group(2)).strip()
        existing = _TOC_ID_TEXT_RE.search(line)
        if existing is not None:
            heading_id = existing.group(1).strip() or f"h{level}"
            if refresh_auto and _AUTO_ID_RE.fullmatch(heading_id):
                heading_id = f"h{level}-{counters[level]}"
                lines[index] = _TOC_ID_RE.sub("", line) + f" {{#{heading_id}}}"
        else:
            heading_id = f"h{level}-{counters[level]}"
            lines[index] = line.rstrip() + f" {{#{heading_id}}}"
        entries.append((level, title, heading_id))
    return entries, insert_idx


def _toc_block_text(
    entries: list[tuple[int, str, str]], heading: str = TOC_HEADING_LABEL
) -> str:
    """Build the marked TOC block text for *entries*."""
    lines = [TOC_BEGIN_MARKER, "", f"## {heading} {{#toc}}", ""]
    for _level, title, heading_id in entries:
        lines.append(f"- [{title}](#{heading_id})")
    lines.extend(["", TOC_END_MARKER, "", "***"])
    return "\n".join(lines)


def _insert_toc(
    lines: list[str],
    entries: list[tuple[int, str, str]],
    anchor: int | None,
    heading: str | None = None,
) -> list[str]:
    """Insert the TOC block into *lines* after *anchor*, front matter, or start."""
    if not entries:
        return lines
    if anchor is None:
        if lines and lines[0].strip() == "---":
            closing = next(
                (
                    index
                    for index in range(1, len(lines))
                    if lines[index].strip() == "---"
                ),
                None,
            )
            anchor = closing + 1 if closing is not None else len(lines)
        else:
            anchor = 0
    block = _toc_block_text(entries, heading or TOC_HEADING_LABEL).split("\n")
    if anchor == 0:
        block.append("")
        lines[anchor:anchor] = block
        return lines
    block = ["", *block, ""]
    if anchor < len(lines) and not lines[anchor].strip():
        lines[anchor : anchor + 1] = block
    else:
        lines[anchor:anchor] = block
    return lines


def remove_toc(text: str) -> str:
    """Return *text* without the generated table-of-contents block."""
    lines = text.split("\n")
    block = _find_toc_block(lines, fold_lead=False)
    if block is None:
        return text
    begin, end = block
    del lines[begin : end + 1]
    return "\n".join(lines)


def add_toc(text: str, heading: str | None = None) -> str:
    """Insert a table of contents and missing level-2+ heading IDs."""
    lines = text.split("\n")
    block = _find_toc_block(lines)
    if block is not None:
        del lines[block[0] : block[1] + 1]
    entries, anchor = _process_headings(lines, refresh_auto=False)
    return "\n".join(_insert_toc(lines, entries, anchor, heading))


def regenerate_toc(text: str, heading: str | None = None) -> str:
    """Rebuild the TOC and renumber auto ``#hX-Y`` heading IDs."""
    lines = text.split("\n")
    block = _find_toc_block(lines)
    if block is not None:
        del lines[block[0] : block[1] + 1]
    entries, anchor = _process_headings(lines, refresh_auto=True)
    return "\n".join(_insert_toc(lines, entries, anchor, heading))


def add_heading_ids(text: str) -> str:
    """Add missing ``{#hX-Y}`` IDs to level-2+ headings."""
    lines = text.split("\n")
    skip = _find_toc_block(lines)
    _process_headings(lines, refresh_auto=False, skip=skip)
    return "\n".join(lines)
