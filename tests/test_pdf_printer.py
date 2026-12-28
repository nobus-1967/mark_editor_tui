#!/usr/bin/env python3
"""Tests for PDF printer configuration, dialogs and export."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from textual._xterm_parser import XTermParser
from textual.widgets import Button, Label, OptionList, Static

from mark_editor_tui.compat import restore_alt_key_shortcuts
from mark_editor_tui.pdf_printer import (
    CONFIGURE_HINT,
    PDF_PRINTER_CHOICES,
    _is_executable,
    _pdf_html_path,
    detect_pdf_printers,
    find_pdf_printer,
    first_installed_pdf_printer,
    load_pdf_printer,
    load_pdf_printer_command,
    md_to_pdf,
    pdf_printer_command,
    pdf_printer_title,
    resolve_pdf_printer,
    save_pdf_printer,
)


class _IsolatedConfigMixin:
    """Point config and cache paths at a temporary directory."""

    def setUp(self) -> None:
        """Redirect config and cache paths to a fresh temporary directory."""
        import mark_editor_tui.helpers as mh

        self._orig = (mh.CONFIG_DIR, mh.SETTINGS_FILE, mh.CACHE_DIR)
        self._tmp = Path(tempfile.mkdtemp(prefix="mark_editor_tui-pdf-test-"))
        mh.CONFIG_DIR = self._tmp / ".config"
        mh.SETTINGS_FILE = mh.CONFIG_DIR / "settings.json"
        mh.CACHE_DIR = self._tmp / ".cache"

    def tearDown(self) -> None:
        """Restore the original config and cache paths."""
        import mark_editor_tui.helpers as mh

        mh.CONFIG_DIR, mh.SETTINGS_FILE, mh.CACHE_DIR = self._orig


class TestPDFPrinterConfig(_IsolatedConfigMixin, unittest.TestCase):
    """Verify printer choice persistence and executable detection."""

    def test_first_choice_is_cef_pdf_printer(self) -> None:
        """CEF PDF Printer is listed first as the recommended backend."""
        self.assertEqual(
            PDF_PRINTER_CHOICES,
            (
                ("cef-pdf-printer", "CEF PDF Printer"),
                ("chromium", "Chromium"),
                ("google-chrome", "Google Chrome"),
            ),
        )
        self.assertEqual(pdf_printer_title("cef-pdf-printer"), "CEF PDF Printer")
        self.assertEqual(CONFIGURE_HINT, "File -> Configure PDF Printer...")

    def test_default_unset_and_roundtrip(self) -> None:
        """Printer and command are unset by default and persist beside theme."""
        import mark_editor_tui.helpers as mh

        self.assertIsNone(load_pdf_printer())
        self.assertIsNone(load_pdf_printer_command())
        mh.save_theme("green")
        save_pdf_printer("cef-pdf-printer", "cef-pdf-printer")
        self.assertEqual(load_pdf_printer(), "cef-pdf-printer")
        self.assertEqual(load_pdf_printer_command(), "cef-pdf-printer")
        self.assertEqual(mh.load_theme(), "green")
        data = json.loads(mh.SETTINGS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data["mode"], "green")
        self.assertEqual(data["pdf_printer"], "cef-pdf-printer")
        self.assertEqual(data["pdf_printer_command"], "cef-pdf-printer")

    def test_invalid_value_is_ignored(self) -> None:
        """Unknown saved printer names do not break configuration loading."""
        import mark_editor_tui.helpers as mh

        mh.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        mh.SETTINGS_FILE.write_text(
            json.dumps({"pdf_printer": "not-a-printer"}), encoding="utf-8"
        )
        self.assertIsNone(load_pdf_printer())
        save_pdf_printer("unknown", "unknown")
        self.assertIsNone(load_pdf_printer())

    def test_legacy_theme_file_is_ignored(self) -> None:
        """An old theme.json does not provide PDF printer settings."""
        import mark_editor_tui.helpers as mh

        mh.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        (mh.CONFIG_DIR / "theme.json").write_text(
            json.dumps({"pdf_printer": "chromium", "pdf_printer_command": "chromium"}),
            encoding="utf-8",
        )
        self.assertIsNone(load_pdf_printer())
        self.assertIsNone(load_pdf_printer_command())
        self.assertFalse(mh.SETTINGS_FILE.exists())

    def test_find_pdf_printer_probes_name_variants(self) -> None:
        """Distribution-specific binary names are resolved via shutil.which."""
        with (
            mock.patch(
                "mark_editor_tui.pdf_printer.shutil.which",
                side_effect=lambda name: (
                    "/usr/bin/google-chrome-stable"
                    if name == "google-chrome-stable"
                    else None
                ),
            ),
            mock.patch("mark_editor_tui.pdf_printer.Path.is_file", return_value=False),
        ):
            self.assertEqual(find_pdf_printer("google-chrome"), "google-chrome-stable")
            self.assertIsNone(find_pdf_printer("chromium"))
            self.assertIsNone(find_pdf_printer("cef-pdf-printer"))

    def test_resolve_pdf_printer_errors(self) -> None:
        """Missing configuration and missing executables produce actionable hints."""
        with self.assertRaisesRegex(RuntimeError, CONFIGURE_HINT):
            resolve_pdf_printer()
        with mock.patch(
            "mark_editor_tui.pdf_printer.find_pdf_printer", return_value=None
        ):
            with self.assertRaisesRegex(RuntimeError, "Chromium is not installed"):
                resolve_pdf_printer("chromium")
            with self.assertRaisesRegex(RuntimeError, "cef-pdf-printer"):
                resolve_pdf_printer("cef-pdf-printer")

    def test_resolve_repairs_stale_command_when_printer_still_installed(self) -> None:
        """A stale saved command name is repaired by detecting an installed name."""
        save_pdf_printer("chromium", "chromium-old-missing")
        with (
            mock.patch(
                "mark_editor_tui.pdf_printer._is_executable", return_value=False
            ),
            mock.patch(
                "mark_editor_tui.pdf_printer.find_pdf_printer",
                return_value="chromium-browser",
            ),
        ):
            self.assertEqual(resolve_pdf_printer(), ("chromium", "chromium-browser"))
        self.assertEqual(load_pdf_printer_command(), "chromium-browser")

    def test_resolve_errors_when_saved_printer_was_removed(self) -> None:
        """A configured printer that is no longer installed gives an action hint."""
        save_pdf_printer("chromium", "chromium")
        with (
            mock.patch(
                "mark_editor_tui.pdf_printer._is_executable", return_value=False
            ),
            mock.patch(
                "mark_editor_tui.pdf_printer.find_pdf_printer", return_value=None
            ),
            self.assertRaisesRegex(RuntimeError, CONFIGURE_HINT),
        ):
            resolve_pdf_printer()

    def test_resolve_pdf_printer_returns_executable(self) -> None:
        """A configured and installed printer resolves to its executable."""
        save_pdf_printer("chromium", "chromium-browser")
        with mock.patch(
            "mark_editor_tui.pdf_printer._is_executable", return_value=True
        ):
            self.assertEqual(resolve_pdf_printer(), ("chromium", "chromium-browser"))

    def test_is_executable_checks_path_and_which(self) -> None:
        """Absolute paths require an executable file; names are found on PATH."""
        with (
            mock.patch("mark_editor_tui.pdf_printer.Path.is_file", return_value=True),
            mock.patch("mark_editor_tui.pdf_printer.os.access", return_value=True),
        ):
            self.assertTrue(_is_executable("/usr/bin/chromium"))
        with mock.patch(
            "mark_editor_tui.pdf_printer.shutil.which", return_value="/usr/bin/chromium"
        ):
            self.assertTrue(_is_executable("chromium"))


class TestPDFPrinterCommands(unittest.TestCase):
    """Verify the command lines built for every supported PDF printer."""

    def test_cef_pdf_printer_keeps_headers_and_selects_orientation(self) -> None:
        """CEF PDF Printer gets only the orientation flag."""
        output = Path("/tmp/opencode/out.pdf")
        html = Path("/tmp/opencode/out.html")
        self.assertEqual(
            pdf_printer_command(
                "cef-pdf-printer", "/usr/bin/cef-pdf-printer", output, html
            ),
            ["/usr/bin/cef-pdf-printer", str(html), str(output), "--portrait"],
        )
        self.assertEqual(
            pdf_printer_command(
                "cef-pdf-printer",
                "/usr/bin/cef-pdf-printer",
                output,
                html,
                "landscape",
            ),
            ["/usr/bin/cef-pdf-printer", str(html), str(output), "--landscape"],
        )

    def test_browser_printers_use_headless_args(self) -> None:
        """Chromium and Google Chrome use the headless --print-to-pdf invocation."""
        output = Path("/tmp/opencode/out.pdf")
        html = Path("/tmp/opencode/out.html")
        for printer, executable in (
            ("chromium", "/usr/bin/chromium"),
            ("google-chrome", "/usr/bin/google-chrome-stable"),
        ):
            self.assertEqual(
                pdf_printer_command(printer, executable, output, html),
                [
                    executable,
                    "--headless",
                    "--no-pdf-header-footer",
                    f"--print-to-pdf={output}",
                    str(html),
                ],
            )

    def test_unknown_printer_raises(self) -> None:
        """An unknown printer key cannot produce a command line."""
        with self.assertRaisesRegex(RuntimeError, "Unknown PDF printer"):
            pdf_printer_command(
                "missing", "missing", Path("/tmp/opencode/out.pdf"), Path("a.html")
            )

    def test_detect_and_first_installed(self) -> None:
        """Detection returns all keys and picks first installed in menu order."""
        with mock.patch(
            "mark_editor_tui.pdf_printer.find_pdf_printer",
            side_effect=lambda key: "/usr/bin/chromium" if key == "chromium" else None,
        ):
            detected = detect_pdf_printers()
            self.assertEqual(
                list(detected),
                ["cef-pdf-printer", "chromium", "google-chrome"],
            )
            self.assertEqual(
                first_installed_pdf_printer(detected),
                ("chromium", "/usr/bin/chromium"),
            )


class TestPDFPrinterExport(_IsolatedConfigMixin, unittest.TestCase):
    """Verify the HTML5-to-PDF export pipeline."""

    def setUp(self) -> None:
        """Create a source Markdown file and output path for each test."""
        super().setUp()
        self.directory = Path(tempfile.mkdtemp(prefix="mark_editor_tui-pdf-"))
        self.source = self.directory / "report.md"
        self.source.write_text("# Hello", encoding="utf-8")
        self.output = self.directory / "report.pdf"
        self.html = self.directory / "report.html"

    def test_md_to_pdf_uses_cef_printer_from_settings(self) -> None:
        """Saved CEF PDF Printer setting drives the export without header disable."""
        save_pdf_printer("cef-pdf-printer", "cef-pdf-printer")
        observed = {}

        def fake_run(args, **_kwargs):
            """Capture the CEF command and its temporary HTML input."""
            observed["args"] = args
            observed["html"] = Path(args[1]).read_text(encoding="utf-8")
            return mock.MagicMock()

        with (
            mock.patch("mark_editor_tui.pdf_printer._is_executable", return_value=True),
            mock.patch(
                "mark_editor_tui.pdf_printer.subprocess.run", side_effect=fake_run
            ) as run,
        ):
            md_to_pdf(
                "# Hello",
                str(self.output),
                source_file=self.source,
                page_layout="portrait",
            )

        run.assert_called_once()
        self.assertEqual(
            observed["args"],
            [
                "cef-pdf-printer",
                str(self.html),
                str(self.output.resolve()),
                "--portrait",
            ],
        )
        self.assertIn("<h1", observed["html"])
        self.assertFalse(self.html.exists())

    def test_md_to_pdf_uses_chromium_with_landscape_html(self) -> None:
        """Chromium prints a temporary landscape HTML file that is then deleted."""
        observed = {}

        def fake_run(args, **_kwargs):
            """Capture Chromium arguments and inspect the temporary HTML."""
            observed["args"] = args
            observed["html"] = Path(args[-1]).read_text(encoding="utf-8")
            observed["exists"] = Path(args[-1]).exists()
            return mock.MagicMock()

        with (
            mock.patch(
                "mark_editor_tui.pdf_printer.find_pdf_printer",
                return_value="/usr/bin/chromium",
            ),
            mock.patch(
                "mark_editor_tui.pdf_printer.subprocess.run", side_effect=fake_run
            ) as run,
        ):
            md_to_pdf(
                "# Hello",
                str(self.output),
                source_file=self.source,
                page_layout="landscape",
                printer="chromium",
            )

        run.assert_called_once()
        self.assertEqual(
            observed["args"],
            [
                "/usr/bin/chromium",
                "--headless",
                "--no-pdf-header-footer",
                f"--print-to-pdf={self.output.resolve()}",
                str(self.html),
            ],
        )
        self.assertTrue(observed["exists"])
        self.assertIn('data-orientation="landscape"', observed["html"])
        self.assertFalse(self.html.exists())

    def test_md_to_pdf_requires_configured_printer(self) -> None:
        """Unconfigured export fails with an actionable configuration hint."""
        with self.assertRaisesRegex(RuntimeError, CONFIGURE_HINT):
            md_to_pdf("# Hello", str(self.output), source_file=self.source)
        self.assertFalse(self.html.exists())

    def test_md_to_pdf_errors_for_removed_configured_printer(self) -> None:
        """Bad or stale configured printer produces an actionable export error."""
        save_pdf_printer("chromium", "chromium-missing")
        with (
            mock.patch(
                "mark_editor_tui.pdf_printer._is_executable", return_value=False
            ),
            mock.patch(
                "mark_editor_tui.pdf_printer.find_pdf_printer", return_value=None
            ),
            self.assertRaisesRegex(RuntimeError, CONFIGURE_HINT),
        ):
            md_to_pdf("# Hello", str(self.output), source_file=self.source)

    def test_md_to_pdf_cleans_html_after_printer_failure(self) -> None:
        """A failed PDF run still removes the temporary HTML file."""
        save_pdf_printer("chromium", "chromium")
        error = subprocess.CalledProcessError(
            1, "chromium", output="", stderr="print failed"
        )
        with (
            mock.patch("mark_editor_tui.pdf_printer._is_executable", return_value=True),
            mock.patch("mark_editor_tui.pdf_printer.subprocess.run", side_effect=error),
            self.assertRaisesRegex(RuntimeError, "print failed"),
        ):
            md_to_pdf("# Hello", str(self.output), source_file=self.source)
        self.assertFalse(self.html.exists())

    def test_md_to_pdf_reports_missing_executable(self) -> None:
        """A missing executable yields a configuration hint and removes HTML."""
        save_pdf_printer("chromium", "chromium")
        with (
            mock.patch("mark_editor_tui.pdf_printer._is_executable", return_value=True),
            mock.patch(
                "mark_editor_tui.pdf_printer.subprocess.run",
                side_effect=FileNotFoundError("chromium"),
            ),
            self.assertRaisesRegex(RuntimeError, CONFIGURE_HINT),
        ):
            md_to_pdf("# Hello", str(self.output), source_file=self.source)
        self.assertFalse(self.html.exists())

    def test_pdf_html_path_collision(self) -> None:
        """PDF export falls back to a ~~-prefixed HTML file when needed."""
        self.assertEqual(_pdf_html_path(self.output, self.source), self.html)
        self.assertEqual(
            _pdf_html_path(self.output, None), self.directory / "document.html"
        )
        self.html.write_text("user data", encoding="utf-8")
        fallback = self.directory / "~~report.html"
        self.assertEqual(_pdf_html_path(self.output, self.source), fallback)
        fallback.write_text("fallback data", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            _pdf_html_path(self.output, self.source)


class TestPDFPrinterUI(_IsolatedConfigMixin, unittest.IsolatedAsyncioTestCase):
    """Verify the Configure PDF Printer menu command and TUI dialog."""

    def setUp(self) -> None:
        """Apply terminal compatibility fixes before parsing key sequences."""
        super().setUp()
        restore_alt_key_shortcuts()

    async def _make_app(self):
        """Return a new application instance."""
        from mark_editor_tui.app import MarkEditorApp

        return MarkEditorApp()

    def test_ctrl_alt_p_sequence_matches_binding(self) -> None:
        """ESC+Ctrl+P from a terminal is reported as alt+ctrl+p."""
        parser = XTermParser()
        keys = [event.key for event in parser.feed("\x1b\x10")] + [
            event.key for event in parser.feed("")
        ]
        self.assertEqual(keys, ["alt+ctrl+p"])

    async def test_no_installed_printers_warns(self) -> None:
        """With no printer available the dialog is not opened and nothing is saved."""
        app = await self._make_app()
        detected = {
            "cef-pdf-printer": None,
            "chromium": None,
            "google-chrome": None,
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch("mark_editor_tui.app.load_pdf_printer", return_value=None),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer") as save,
                mock.patch.object(app, "notify") as notify,
            ):
                app.action_configure_pdf_printer()
                await pilot.pause()
                save.assert_not_called()
                notify.assert_called_once()
                self.assertEqual(
                    notify.call_args.kwargs["title"], "Configure PDF Printer"
                )
                self.assertIn("No PDF printer is available", notify.call_args.args[0])
                self.assertEqual(len(app.screen_stack), 1)

    async def test_auto_selects_first_installed(self) -> None:
        """With no saved printer the first installed option is selected and saved."""
        from mark_editor_tui.screens import PDFPrinterScreen

        app = await self._make_app()
        detected = {
            "cef-pdf-printer": None,
            "chromium": "/usr/bin/chromium",
            "google-chrome": "/usr/bin/google-chrome-stable",
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch("mark_editor_tui.app.load_pdf_printer", return_value=None),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer") as save,
            ):
                app.action_configure_pdf_printer()
                await pilot.pause()
                save.assert_called_once_with("chromium", "/usr/bin/chromium")
                self.assertIsInstance(app.screen, PDFPrinterScreen)
                options = app.screen.query_one("#printer-list", OptionList)
                self.assertTrue(options.get_option_at_index(0).disabled)
                self.assertFalse(options.get_option_at_index(1).disabled)
                self.assertFalse(options.get_option_at_index(2).disabled)
                self.assertEqual(options.highlighted, 1)
                await pilot.press("escape")
                await pilot.pause()
                self.assertEqual(len(app.screen_stack), 1)

    async def test_stale_config_requires_save(self) -> None:
        """A stale configured printer is preselected to installed until Save."""
        from mark_editor_tui.screens import PDFPrinterScreen

        app = await self._make_app()
        detected = {
            "cef-pdf-printer": None,
            "chromium": "/usr/bin/chromium",
            "google-chrome": None,
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch(
                    "mark_editor_tui.app.load_pdf_printer",
                    return_value="cef-pdf-printer",
                ),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer") as save,
                mock.patch(
                    "mark_editor_tui.app.find_pdf_printer",
                    side_effect=lambda key: detected.get(key),
                ),
            ):
                app.action_configure_pdf_printer()
                await pilot.pause()
                save.assert_not_called()
                self.assertIsInstance(app.screen, PDFPrinterScreen)
                options = app.screen.query_one("#printer-list", OptionList)
                self.assertEqual(options.highlighted, 1)
                await pilot.click("#dialog-ok")
                await pilot.pause()
                save.assert_called_once_with("chromium", "/usr/bin/chromium")
                self.assertEqual(len(app.screen_stack), 1)

    async def test_cancel_does_not_save(self) -> None:
        """Cancel closes the dialog without changing the saved printer."""
        app = await self._make_app()
        detected = {
            "cef-pdf-printer": "/usr/bin/cef-pdf-printer",
            "chromium": "/usr/bin/chromium",
            "google-chrome": None,
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch(
                    "mark_editor_tui.app.load_pdf_printer",
                    return_value="cef-pdf-printer",
                ),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer") as save,
            ):
                app.action_configure_pdf_printer()
                await pilot.pause()
                options = app.screen.query_one("#printer-list", OptionList)
                options.highlighted = 1
                await pilot.click("#dialog-cancel")
                await pilot.pause()
                save.assert_not_called()
                self.assertEqual(len(app.screen_stack), 1)

    async def test_dialog_layout_and_selection(self) -> None:
        """Save/Cancel stay inside the dialog and the hint follows the selection."""
        from mark_editor_tui.screens import PDFPrinterScreen

        app = await self._make_app()
        detected = {
            "cef-pdf-printer": None,
            "chromium": "/usr/bin/chromium",
            "google-chrome": "/usr/bin/google-chrome-stable",
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch("mark_editor_tui.app.load_pdf_printer", return_value=None),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer"),
            ):
                app.action_configure_pdf_printer()
                await pilot.pause()
                self.assertIsInstance(app.screen, PDFPrinterScreen)
                dialog = app.screen.query_one("#dialog")
                for button_id in ("#dialog-ok", "#dialog-cancel"):
                    region = app.screen.query_one(button_id).region
                    self.assertGreaterEqual(region.y, dialog.region.y)
                    self.assertLessEqual(
                        region.y + region.height,
                        dialog.region.y + dialog.region.height,
                    )
                hint = app.screen.query_one("#printer-hint", Static)
                self.assertIn("/usr/bin/chromium", str(hint.render()))
                await pilot.press("down")
                await pilot.pause()
                self.assertIn("/usr/bin/google-chrome-stable", str(hint.render()))
                await pilot.press("escape")
                await pilot.pause()

    async def test_shortcut_opens_dialog(self) -> None:
        """Ctrl+Alt+P opens the Configure PDF Printer dialog."""
        app = await self._make_app()
        detected = {
            "cef-pdf-printer": None,
            "chromium": "/usr/bin/chromium",
            "google-chrome": None,
        }
        async with app.run_test(size=(136, 36)) as pilot:
            await pilot.pause()
            with (
                mock.patch("mark_editor_tui.app.load_pdf_printer", return_value=None),
                mock.patch(
                    "mark_editor_tui.app.detect_pdf_printers", return_value=detected
                ),
                mock.patch("mark_editor_tui.app.save_pdf_printer"),
            ):
                await pilot.press("alt+ctrl+p")
                await pilot.pause()
                self.assertEqual(
                    str(app.screen.query_one("#dialog-title", Label).render()),
                    "Configure PDF Printer",
                )
                self.assertEqual(
                    str(app.screen.query_one("#dialog-ok", Button).label), "Save"
                )
                self.assertEqual(
                    str(app.screen.query_one("#dialog-cancel", Button).label), "Cancel"
                )
                await pilot.press("escape")
                await pilot.pause()
