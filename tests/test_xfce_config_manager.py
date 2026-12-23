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


class UserAssetCopyTests(unittest.TestCase):
    def test_copy_user_assets_to_target_copies_only_existing_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            themes = tmp_path / "home" / ".themes"
            icons = tmp_path / "home" / ".icons"
            local_icons = tmp_path / "home" / ".local" / "share" / "icons"
            local_fonts = tmp_path / "home" / ".local" / "share" / "fonts"
            (themes / "MyTheme").mkdir(parents=True)
            (themes / "MyTheme" / "index.theme").write_text("theme", encoding="utf-8")
            local_fonts.mkdir(parents=True)
            (local_fonts / "MyFont.ttf").write_text("font", encoding="utf-8")

            target = tmp_path / "saved"
            target.mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.user_asset_dirs = [
                ("themes", themes),
                ("icons", icons),
                ("local_share_icons", local_icons),
                ("local_share_fonts", local_fonts),
            ]

            mgr._copy_user_assets_to_target(target)

            self.assertTrue((target / "themes" / "MyTheme" / "index.theme").exists())
            self.assertTrue((target / "local_share_fonts" / "MyFont.ttf").exists())
            self.assertFalse((target / "icons").exists())
            self.assertFalse((target / "local_share_icons").exists())

    def test_backup_current_config_copies_xfce_gtk_and_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home_config = tmp_path / "home" / ".config"
            xfce = home_config / "xfce4"
            xfce.mkdir(parents=True)
            (xfce / "xfconf").mkdir()
            gtk = home_config / "gtk-3.0" / "gtk.css"
            gtk.parent.mkdir(parents=True)
            gtk.write_text("css", encoding="utf-8")
            themes = tmp_path / "home" / ".themes" / "MyTheme"
            themes.mkdir(parents=True)
            (themes / "index.theme").write_text("t", encoding="utf-8")

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = xfce
            mgr.gtk_css_path = gtk
            mgr.backup_dir = tmp_path / "backups"
            mgr.current_config_dir = tmp_path / "current_config"
            mgr.user_asset_dirs = [
                ("themes", tmp_path / "home" / ".themes"),
                ("icons", tmp_path / "home" / ".icons"),
                ("local_share_icons", tmp_path / "home" / ".local" / "share" / "icons"),
                ("local_share_fonts", tmp_path / "home" / ".local" / "share" / "fonts"),
            ]

            result = mgr.backup_current_config()

            self.assertTrue(result)
            backups = list(mgr.backup_dir.iterdir())
            self.assertEqual(len(backups), 1)
            backup = backups[0]
            self.assertTrue((backup / "xfce4" / "xfconf").exists())
            self.assertEqual((backup / "gtk.css").read_text(encoding="utf-8"), "css")
            self.assertEqual(
                (backup / "themes" / "MyTheme" / "index.theme").read_text(
                    encoding="utf-8"
                ),
                "t",
            )
            self.assertFalse((backup / "icons").exists())


class RestoreUserAssetsTests(unittest.TestCase):
    def test_restore_merges_assets_without_deleting_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            source = tmp_path / "source"
            source_xfce = source / "xfce4" / "xfconf"
            source_xfce.mkdir(parents=True)
            (source_xfce / "xfce4-panel.xml").write_text("new", encoding="utf-8")
            source_themes = source / "themes" / "MyTheme"
            source_themes.mkdir(parents=True)
            (source_themes / "index.theme").write_text("new-theme", encoding="utf-8")
            source_fonts = source / "local_share_fonts"
            source_fonts.mkdir(parents=True)
            (source_fonts / "new.ttf").write_text("new-font", encoding="utf-8")

            target_root = tmp_path / "home"
            target_xfce = target_root / ".config" / "xfce4"
            target_xfce.mkdir(parents=True)
            target_themes = target_root / ".themes"
            (target_themes / "ExistingTheme").mkdir(parents=True)
            (target_themes / "ExistingTheme" / "keep.txt").write_text(
                "keep", encoding="utf-8"
            )
            (target_themes / "MyTheme").mkdir(parents=True)
            (target_themes / "MyTheme" / "old.txt").write_text("old", encoding="utf-8")
            target_fonts = target_root / ".local" / "share" / "fonts"
            target_fonts.mkdir(parents=True)
            (target_fonts / "existing.ttf").write_text("keep-font", encoding="utf-8")

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = target_xfce
            mgr.gtk_css_path = target_root / ".config" / "gtk-3.0" / "gtk.css"
            mgr.user_asset_dirs = [
                ("themes", target_themes),
                ("icons", target_root / ".icons"),
                ("local_share_icons", target_root / ".local" / "share" / "icons"),
                ("local_share_fonts", target_fonts),
            ]

            def fake_run(cmd, *args, **kwargs):
                return subprocess.CompletedProcess(cmd, 1)

            original_run = xfce_config_manager.manager.subprocess.run
            xfce_config_manager.manager.subprocess.run = fake_run
            try:
                result = mgr._safe_apply_xfce_config(source)
            finally:
                xfce_config_manager.manager.subprocess.run = original_run

            self.assertTrue(result)
            self.assertTrue((target_xfce / "xfconf" / "xfce4-panel.xml").exists())
            self.assertEqual(
                (target_themes / "ExistingTheme" / "keep.txt").read_text(
                    encoding="utf-8"
                ),
                "keep",
            )
            self.assertEqual(
                (target_themes / "MyTheme" / "index.theme").read_text(
                    encoding="utf-8"
                ),
                "new-theme",
            )
            self.assertEqual(
                (target_themes / "MyTheme" / "old.txt").read_text(encoding="utf-8"),
                "old",
            )
            self.assertEqual(
                (target_fonts / "existing.ttf").read_text(encoding="utf-8"),
                "keep-font",
            )
            self.assertEqual(
                (target_fonts / "new.ttf").read_text(encoding="utf-8"),
                "new-font",
            )
            self.assertFalse((target_root / ".icons").exists())

    def test_restore_removes_new_asset_dir_when_copy_fails_midway(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            source = tmp_path / "source"
            source_xfce = source / "xfce4" / "xfconf"
            source_xfce.mkdir(parents=True)
            (source_xfce / "xfce4-panel.xml").write_text("new", encoding="utf-8")
            source_themes = source / "themes" / "MyTheme"
            source_themes.mkdir(parents=True)
            (source_themes / "index.theme").write_text("new-theme", encoding="utf-8")

            target_root = tmp_path / "home"
            target_xfce = target_root / ".config" / "xfce4"
            target_xfce.mkdir(parents=True)
            target_themes = target_root / ".themes"

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = target_xfce
            mgr.gtk_css_path = target_root / ".config" / "gtk-3.0" / "gtk.css"
            mgr.user_asset_dirs = [
                ("themes", target_themes),
                ("icons", target_root / ".icons"),
                ("local_share_icons", target_root / ".local" / "share" / "icons"),
                ("local_share_fonts", target_root / ".local" / "share" / "fonts"),
            ]

            def fake_run(cmd, *args, **kwargs):
                return subprocess.CompletedProcess(cmd, 1)

            real_copytree = xfce_config_manager.manager.shutil.copytree

            def flaky_copytree(src, dst, *args, **kwargs):
                if Path(dst) == target_themes and kwargs.get("dirs_exist_ok"):
                    Path(dst).mkdir(parents=True, exist_ok=True)
                    (Path(dst) / "partial.txt").write_text("partial", encoding="utf-8")
                    raise OSError("simulated copy failure")
                return real_copytree(src, dst, *args, **kwargs)

            original_run = xfce_config_manager.manager.subprocess.run
            original_copytree = xfce_config_manager.manager.shutil.copytree
            xfce_config_manager.manager.subprocess.run = fake_run
            xfce_config_manager.manager.shutil.copytree = flaky_copytree
            try:
                result = mgr._safe_apply_xfce_config(source)
            finally:
                xfce_config_manager.manager.subprocess.run = original_run
                xfce_config_manager.manager.shutil.copytree = original_copytree

            self.assertFalse(result)
            self.assertFalse(target_themes.exists())


if __name__ == "__main__":
    unittest.main()
