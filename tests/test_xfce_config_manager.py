import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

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
                with mock.patch("xfce_config_manager.manager.subprocess.Popen"):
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
                with mock.patch("xfce_config_manager.manager.subprocess.Popen"):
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

            real_copy2 = xfce_config_manager.manager.shutil.copy2

            def flaky_copy2(src, dst, *args, **kwargs):
                dst_path = Path(dst)
                if ".tmp-" in dst_path.name and "index.theme" in dst_path.name:
                    (target_themes / "MyTheme").mkdir(parents=True, exist_ok=True)
                    (target_themes / "MyTheme" / "partial.txt").write_text(
                        "partial", encoding="utf-8"
                    )
                    raise OSError("simulated copy failure")
                return real_copy2(src, dst, *args, **kwargs)

            original_run = xfce_config_manager.manager.subprocess.run
            original_copy2 = xfce_config_manager.manager.shutil.copy2
            xfce_config_manager.manager.subprocess.run = fake_run
            xfce_config_manager.manager.shutil.copy2 = flaky_copy2
            try:
                with mock.patch("xfce_config_manager.manager.subprocess.Popen"):
                    result = mgr._safe_apply_xfce_config(source)
            finally:
                xfce_config_manager.manager.subprocess.run = original_run
                xfce_config_manager.manager.shutil.copy2 = original_copy2

            self.assertFalse(result)
            self.assertFalse(target_themes.exists())


class AssetsGuideTests(unittest.TestCase):
    def _write_xfconf(self, base_xfce, channel, properties):
        channel_dir = base_xfce / "xfconf" / "xfce-perchannel-xml"
        channel_dir.mkdir(parents=True, exist_ok=True)
        root = ET.Element("channel", {"name": channel, "version": "1.0"})
        nodes = {(): root}
        for parts, value in properties:
            for i in range(len(parts)):
                key = tuple(parts[: i + 1])
                if key not in nodes:
                    parent = nodes[key[:-1]]
                    node = ET.SubElement(parent, "property", {"name": parts[i], "type": "empty"})
                    nodes[key] = node
            node = nodes[tuple(parts)]
            node.attrib["type"] = "string"
            node.attrib["value"] = value
        tree = ET.ElementTree(root)
        tree.write(channel_dir / f"{channel}.xml", encoding="utf-8", xml_declaration=True)

    def test_generate_assets_guide_writes_markdown_with_detected_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            xfce = home / ".config" / "xfce4"
            gtk = home / ".config" / "gtk-3.0" / "gtk.css"
            gtk.parent.mkdir(parents=True, exist_ok=True)
            gtk.write_text("/* gtk css */", encoding="utf-8")

            self._write_xfconf(
                xfce,
                "xsettings",
                [
                    (["Net", "ThemeName"], "Adwaita-dark"),
                    (["Net", "IconThemeName"], "MoreWaita"),
                    (["Gtk", "CursorThemeName"], "Breeze"),
                    (["Gtk", "CursorThemeSize"], "24"),
                    (["Gtk", "FontName"], "Noto Sans 10"),
                    (["Gtk", "MonospaceFontName"], "IosevkaTerm Nerd Font 11"),
                ],
            )
            self._write_xfconf(xfce, "xfwm4", [(["general", "theme"], "Adwaita-dark")])

            themes_dir = home / ".themes" / "MyTheme"
            themes_dir.mkdir(parents=True)
            (themes_dir / "index.theme").write_text("[Theme]\nName=MyTheme\n", encoding="utf-8")

            icons_dir = home / ".icons" / "MoreWaita"
            icons_dir.mkdir(parents=True)
            (icons_dir / "index.theme").write_text(
                "[Icon Theme]\nName=MoreWaita\nComment=See https://github.com/somepaulo/MoreWaita\n",
                encoding="utf-8",
            )

            local_icons = home / ".local" / "share" / "icons" / "hicolor"
            local_icons.mkdir(parents=True)

            fonts_dir = home / ".local" / "share" / "fonts"
            fonts_dir.mkdir(parents=True)
            (fonts_dir / "IosevkaTermNerdFont-Regular.ttf").write_text("font1", encoding="utf-8")
            (fonts_dir / "IosevkaTermNerdFont-Bold.ttf").write_text("font2", encoding="utf-8")
            (fonts_dir / "README.md").write_text(
                "Downloaded from https://github.com/ryanoasis/nerd-fonts/releases\nUpstream: https://github.com/be5invis/Iosevka\n",
                encoding="utf-8",
            )

            base_dir = tmp_path / "project"
            base_dir.mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.base_dir = base_dir
            mgr.xfce_config_path = xfce
            mgr.gtk_css_path = gtk
            mgr.user_asset_dirs = [
                ("themes", home / ".themes"),
                ("icons", home / ".icons"),
                ("local_share_icons", home / ".local" / "share" / "icons"),
                ("local_share_fonts", fonts_dir),
            ]

            guide_path = mgr.generate_assets_guide(interactive=False)

            self.assertEqual(guide_path, base_dir / "GUIA_ASSETS.md")
            self.assertTrue(guide_path.exists())
            content = guide_path.read_text(encoding="utf-8")

            self.assertIn("# Guía de instalación y configuración de assets (XFCE)", content)
            self.assertIn("Adwaita-dark", content)
            self.assertIn("MoreWaita", content)
            self.assertIn("IosevkaTerm Nerd Font 11", content)
            self.assertIn("`/general/theme`", content)
            self.assertIn(str(gtk), content)
            self.assertIn("Estado: existe", content)
            self.assertIn("## Temas GTK instalados (`~/.themes`)", content)
            self.assertIn("MyTheme", content)
            self.assertIn("## Temas de iconos instalados (`~/.icons`)", content)
            self.assertIn("https://github.com/somepaulo/MoreWaita", content)
            self.assertIn("## Iconos en `~/.local/share/icons` (resumen)", content)
            self.assertIn("hicolor/", content)
            self.assertIn("## Fuentes en `~/.local/share/fonts` (resumen)", content)
            self.assertIn("IosevkaTermNerdFont (2 archivos)", content)
            self.assertIn("https://github.com/ryanoasis/nerd-fonts/releases", content)
            self.assertIn("fc-cache -fv", content)
            self.assertIn("## Cómo aplicar", content)
            self.assertIn("no copia binarios pesados", content.lower())

    def test_generate_assets_guide_cancelled_when_interactive_declined(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base_dir = tmp_path / "project"
            base_dir.mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.base_dir = base_dir
            mgr.xfce_config_path = tmp_path / "missing-xfce4"
            mgr.gtk_css_path = tmp_path / "missing-gtk.css"
            mgr.user_asset_dirs = [
                ("themes", tmp_path / "home" / ".themes"),
                ("icons", tmp_path / "home" / ".icons"),
                ("local_share_icons", tmp_path / "home" / ".local" / "share" / "icons"),
                ("local_share_fonts", tmp_path / "home" / ".local" / "share" / "fonts"),
            ]

            with mock.patch("builtins.input", return_value="n"):
                result = mgr.generate_assets_guide(interactive=True)

            self.assertIsNone(result)
            self.assertFalse((base_dir / "GUIA_ASSETS.md").exists())

    def test_generate_assets_guide_handles_missing_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base_dir = tmp_path / "project"
            base_dir.mkdir()

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.base_dir = base_dir
            mgr.xfce_config_path = tmp_path / "home" / ".config" / "xfce4"
            mgr.gtk_css_path = tmp_path / "home" / ".config" / "gtk-3.0" / "gtk.css"
            mgr.user_asset_dirs = [
                ("themes", tmp_path / "home" / ".themes"),
                ("icons", tmp_path / "home" / ".icons"),
                ("local_share_icons", tmp_path / "home" / ".local" / "share" / "icons"),
                ("local_share_fonts", tmp_path / "home" / ".local" / "share" / "fonts"),
            ]

            guide_path = mgr.generate_assets_guide(interactive=False)

            self.assertTrue(guide_path.exists())
            content = guide_path.read_text(encoding="utf-8")
            self.assertIn("(no detectado)", content)
            self.assertIn("Estado: no existe", content)
            self.assertIn("(directorio `~/.themes` no encontrado)", content)
            self.assertIn("No se detectó una fuente conocida automáticamente", content)


class AssetMergeTests(unittest.TestCase):
    def test_merges_readonly_files_and_skips_git_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "source"
            dest = tmp_path / "dest"
            (source / "MyTheme" / ".git").mkdir(parents=True)
            (source / "MyTheme" / "read-only.pack").write_text("new", encoding="utf-8")
            (source / "MyTheme" / ".git" / "HEAD").write_text("new-git", encoding="utf-8")
            (dest / "MyTheme").mkdir(parents=True)
            ro_file = dest / "MyTheme" / "read-only.pack"
            ro_file.write_text("old", encoding="utf-8")
            ro_file.chmod(0o444)
            (dest / "MyTheme" / ".git").mkdir()
            (dest / "MyTheme" / ".git" / "HEAD").write_text("old-git", encoding="utf-8")

            xfce_config_manager.XFCEConfigManager._merge_asset_dir(source, dest)

            self.assertEqual(ro_file.read_text(encoding="utf-8"), "new")
            self.assertEqual(
                (dest / "MyTheme" / ".git" / "HEAD").read_text(encoding="utf-8"),
                "old-git",
            )


class WindowManagerReloadTests(unittest.TestCase):
    def test_reload_uses_configured_wm_and_falls_back_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            xfce = tmp_path / "xfce4"
            channel_dir = xfce / "xfconf" / "xfce-perchannel-xml"
            channel_dir.mkdir(parents=True)
            custom_wm = tmp_path / "xfwm4-custom"
            custom_wm.write_text("binary", encoding="utf-8")
            custom_wm.chmod(0o755)
            (channel_dir / "xfce4-session.xml").write_text(
                '<channel name="xfce4-session" version="1.0">'
                '  <property name="sessions" type="empty">'
                '    <property name="Failsafe" type="empty">'
                '      <property name="Client0_Command" type="array">'
                f'        <value type="string" value="{custom_wm}"/>'
                "      </property>"
                "    </property>"
                "  </property>"
                "</channel>",
                encoding="utf-8",
            )

            mgr = xfce_config_manager.XFCEConfigManager()
            mgr.xfce_config_path = xfce

            self.assertEqual(mgr._configured_wm_command(), str(custom_wm))

            with mock.patch("xfce_config_manager.manager.subprocess.run"), mock.patch(
                "xfce_config_manager.manager.subprocess.Popen"
            ) as fake_popen:
                mgr._reload_xfce_components()
                wm_calls = [
                    call.args[0]
                    for call in fake_popen.call_args_list
                    if call.args[0][1:] == ["--replace"] and "xfsettingsd" not in call.args[0][0]
                ]
                self.assertEqual(wm_calls, [[str(custom_wm), "--replace"]])

                # Si el binario configurado desaparece, se usa xfwm4 del sistema.
                custom_wm.unlink()
                fake_popen.reset_mock()
                mgr._reload_xfce_components()
                wm_calls = [
                    call.args[0]
                    for call in fake_popen.call_args_list
                    if call.args[0][1:] == ["--replace"] and "xfsettingsd" not in call.args[0][0]
                ]
                self.assertEqual(len(wm_calls), 1)
                self.assertEqual(wm_calls[0][0], "xfwm4")


if __name__ == "__main__":
    unittest.main()
