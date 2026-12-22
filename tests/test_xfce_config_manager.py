import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import xfce_config_manager
import xfce_config_manager.manager


class GetNextConfigFolderTests(unittest.TestCase):
    def test_returns_xfce4_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.current_config_dir = Path(tmp)

            self.assertEqual(mgr.get_next_config_folder(), "xfce4")

    def test_increments_counter_when_folders_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "xfce4").mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.current_config_dir = tmp_path

            self.assertEqual(mgr.get_next_config_folder(), "xfce4_1")

            (tmp_path / "xfce4_1").mkdir()
            self.assertEqual(mgr.get_next_config_folder(), "xfce4_2")


class ValidationTests(unittest.TestCase):
    def test_safe_apply_returns_false_when_source_xfce_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "config_without_xfce4"
            source.mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = tmp_path / "home" / ".config" / "xfce4"
            mgr.gtk_css_path = tmp_path / "home" / ".config" / "gtk-3.0" / "gtk.css"

            result = mgr._safe_apply_xfce_config(source)

            self.assertFalse(result)
            self.assertFalse(mgr.xfce_config_path.exists())

    def test_verify_xfce_config_returns_false_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = Path(tmp) / "missing-xfce4"

            self.assertFalse(mgr.verify_xfce_config())


class SafeApplyConfigTests(unittest.TestCase):
    def test_copies_xfce4_and_gtk_css_into_target_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            source = tmp_path / "source"
            source_xfce = source / "xfce4" / "xfconf" / "xfce-perchannel-xml"
            source_xfce.mkdir(parents=True)
            (source_xfce / "xfce4-panel.xml").write_text(
                "<panel>new</panel>", encoding="utf-8"
            )
            (source / "gtk.css").write_text("/* new css */", encoding="utf-8")

            target_root = tmp_path / "home" / ".config"
            target_xfce = target_root / "xfce4" / "xfconf"
            target_xfce.mkdir(parents=True)
            (target_xfce / "old.txt").write_text("old", encoding="utf-8")
            target_gtk = target_root / "gtk-3.0" / "gtk.css"
            target_gtk.parent.mkdir(parents=True, exist_ok=True)
            target_gtk.write_text("/* old css */", encoding="utf-8")

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = target_root / "xfce4"
            mgr.gtk_css_path = target_gtk

            calls = []

            def fake_run(cmd, *args, **kwargs):
                calls.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 1)

            original_run = xfce_config_manager.manager.subprocess.run
            xfce_config_manager.manager.subprocess.run = fake_run
            try:
                result = mgr._safe_apply_xfce_config(source)
            finally:
                xfce_config_manager.manager.subprocess.run = original_run

            self.assertTrue(result)
            self.assertEqual(
                (
                    mgr.xfce_config_path
                    / "xfconf"
                    / "xfce-perchannel-xml"
                    / "xfce4-panel.xml"
                ).read_text(encoding="utf-8"),
                "<panel>new</panel>",
            )
            self.assertFalse((mgr.xfce_config_path / "xfconf" / "old.txt").exists())
            self.assertEqual(mgr.gtk_css_path.read_text(encoding="utf-8"), "/* new css */")
            self.assertTrue(any(cmd[:1] == ["pkill"] for cmd in calls))
            self.assertTrue(any(cmd[:2] == ["xfce4-panel", "-r"] for cmd in calls))


if __name__ == "__main__":
    unittest.main()
