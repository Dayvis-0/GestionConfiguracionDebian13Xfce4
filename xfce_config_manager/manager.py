"""
Core logic for XFCE Configuration Manager.
"""

import errno
import getpass
import os
import platform
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path


class XFCEConfigManager:
    def __init__(self):
        self.xfce_config_path = Path.home() / ".config" / "xfce4"
        self.gtk_css_path = Path.home() / ".config" / "gtk-3.0" / "gtk.css"
        self.user_asset_dirs = [
            ("themes", Path.home() / ".themes"),
            ("local_share_themes", Path.home() / ".local" / "share" / "themes"),
            ("icons", Path.home() / ".icons"),
            ("local_share_icons", Path.home() / ".local" / "share" / "icons"),
            ("local_share_fonts", Path.home() / ".local" / "share" / "fonts"),
        ]

        base_dir = Path(__file__).resolve().parent.parent
        self.base_dir = base_dir
        self.backup_dir = base_dir / "backups"
        self.current_config_dir = base_dir / "current_config"

    def detect_environment(self):
        """Detecta si es Linux y XFCE"""
        os_name = platform.system()
        desktop_session = os.environ.get("DESKTOP_SESSION", "").lower()
        xdg_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()

        if os_name != "Linux":
            print("❌ Este script solo funciona en Linux")
            return False

        if "xfce" not in desktop_session and "xfce" not in xdg_desktop:
            print("❌ No se detectó XFCE como entorno de escritorio")
            print(f"   DESKTOP_SESSION: {desktop_session}")
            print(f"   XDG_CURRENT_DESKTOP: {xdg_desktop}")
            return False

        print("✅ Sistema: Linux")
        print("✅ Entorno: XFCE")
        return True

    def verify_xfce_config(self):
        """Verifica que exista la configuración de XFCE"""
        if not self.xfce_config_path.exists():
            print(f"❌ No existe la configuración de XFCE en: {self.xfce_config_path}")
            return False

        print(f"✅ Configuración encontrada en: {self.xfce_config_path}")
        return True

    def create_directories(self):
        """Crea directorios necesarios"""
        self.backup_dir.mkdir(exist_ok=True)
        self.current_config_dir.mkdir(exist_ok=True)

    def _cleanup_temp_backup(self, temp_backup_dir, preserve=False):
        """Elimina el respaldo temporal si no se necesita conservar."""
        if not temp_backup_dir:
            return
        temp_path = Path(temp_backup_dir)
        if preserve:
            return
        if temp_path.exists():
            self._rmtree_robust(temp_path, ignore_errors=True)

    def _rmtree_robust(self, path, retries=5, delay=0.2, ignore_errors=False):
        """Elimina un árbol con reintentos ante carreras (ENOTEMPTY/EBUSY)."""
        path = Path(path)
        for attempt in range(retries):
            try:
                if not path.exists():
                    return True
                shutil.rmtree(path)
                return True
            except FileNotFoundError:
                return True
            except OSError as e:
                if e.errno in (errno.ENOTEMPTY, errno.EBUSY) and attempt < retries - 1:
                    time.sleep(delay * (attempt + 1))
                    continue
                if ignore_errors:
                    shutil.rmtree(path, ignore_errors=True)
                    return not path.exists()
                raise
        if ignore_errors and path.exists():
            shutil.rmtree(path, ignore_errors=True)
        return not path.exists()

    def _unique_path(self, parent, prefix):
        """Genera una ruta única dentro de parent."""
        parent = Path(parent)
        base = f"{prefix}{os.getpid()}-{int(time.time() * 1000)}"
        candidate = parent / base
        counter = 0
        while candidate.exists():
            counter += 1
            candidate = parent / f"{base}-{counter}"
        return candidate

    def _replace_dir_by_swap(self, dest_dir, source_dir, label="directorio"):
        """Reemplaza dest_dir por source_dir usando staging+renames (seguro en sesión activa).

        Evita borrar la ruta viva con rmtree (que falla si XFCE recrea archivos dentro).
        """
        dest_dir = Path(dest_dir)
        source_dir = Path(source_dir)
        parent = dest_dir.parent
        parent.mkdir(parents=True, exist_ok=True)

        staging = self._unique_path(parent, f".{dest_dir.name}.staging-")
        old_dir = self._unique_path(parent, f".{dest_dir.name}.old-")

        shutil.copytree(source_dir, staging)
        try:
            # Asegurar que xfconfd no reaparezca en la ventana crítica.
            self._stop_xfconfd()

            for attempt in range(5):
                try:
                    if dest_dir.exists():
                        # Si algo recreó un directorio en la ruta viva entre intentos,
                        # lo apartamos también.
                        if old_dir.exists():
                            self._rmtree_robust(old_dir, ignore_errors=True)
                            old_dir = self._unique_path(parent, f".{dest_dir.name}.old-")
                        os.replace(str(dest_dir), str(old_dir))
                    else:
                        old_dir = None

                    try:
                        os.replace(str(staging), str(dest_dir))
                    except OSError:
                        # Revertir si el movimiento del staging falló.
                        if old_dir and Path(old_dir).exists() and not dest_dir.exists():
                            os.replace(str(old_dir), str(dest_dir))
                        raise
                    break
                except OSError as e:
                    if e.errno in (errno.ENOTEMPTY, errno.EBUSY, errno.EACCES) and attempt < 4:
                        # Alguien pudo recrear dest_dir en la ventana; limpiamos y reintentamos.
                        self._stop_xfconfd()
                        if dest_dir.exists():
                            self._rmtree_robust(dest_dir, retries=3, delay=0.15, ignore_errors=True)
                        time.sleep(0.1 * (attempt + 1))
                        continue
                    raise
            else:
                raise OSError(f"No se pudo reemplazar {label}: {dest_dir}")

        finally:
            # Limpiar staging si quedó (fallo antes del swap final).
            if staging.exists():
                self._rmtree_robust(staging, ignore_errors=True)

        # Borrar la config vieja fuera de ruta (best-effort; ya no es la ruta viva).
        if old_dir and Path(old_dir).exists():
            self._rmtree_robust(Path(old_dir), ignore_errors=True)

    def _copy_user_assets_to_target(self, target_path):
        """Copia directorios de assets del usuario al destino si existen."""
        for stored_name, system_path in self.user_asset_dirs:
            if system_path.exists() and system_path.is_dir():
                shutil.copytree(system_path, target_path / stored_name)

    @staticmethod
    def _merge_asset_dir(source_dir, dest_dir):
        """Mergea archivos de assets sin copiar .git y sobrescribiendo archivos de solo lectura."""
        for root, dirs, files in os.walk(source_dir):
            dirs[:] = [d for d in dirs if d != ".git"]
            target_dir = dest_dir / Path(root).relative_to(source_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            for name in files:
                src_file = Path(root) / name
                dst_file = target_dir / name
                tmp_file = target_dir / f".{name}.tmp-{os.getpid()}"
                try:
                    shutil.copy2(src_file, tmp_file)
                    # os.replace permite sobrescribir destinos 0444 si el directorio es escribible.
                    os.replace(str(tmp_file), str(dst_file))
                finally:
                    if tmp_file.exists():
                        tmp_file.unlink()

    def _restore_user_assets_from_source(self, source_path, temp_backup_dir, backed_up_assets):
        """Restaura assets del usuario (merge/copy-over) con respaldo para rollback."""
        for stored_name, system_path in self.user_asset_dirs:
            asset_source = source_path / stored_name
            if not (asset_source.exists() and asset_source.is_dir()):
                continue

            existed_before = system_path.exists() and system_path.is_dir()
            backup_dest = None
            if existed_before:
                backup_dest = temp_backup_dir / stored_name
                shutil.copytree(system_path, backup_dest)
            backed_up_assets[stored_name] = {
                "backup": backup_dest,
                "dest": system_path,
                "existed_before": existed_before,
            }

            system_path.parent.mkdir(parents=True, exist_ok=True)
            self._merge_asset_dir(asset_source, system_path)
            print(f"📦 Asset restaurado (merge): {stored_name}")

    def _rollback_user_assets(self, backed_up_assets):
        """Restaura assets respaldados tras un fallo (best-effort)."""
        errors = []
        for stored_name, info in backed_up_assets.items():
            backup_path = info["backup"]
            dest_path = info["dest"]
            existed_before = info.get("existed_before", backup_path is not None)
            try:
                if backup_path and backup_path.exists():
                    if dest_path.exists():
                        shutil.rmtree(dest_path)
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(backup_path, dest_path)
                elif not existed_before and dest_path.exists():
                    shutil.rmtree(dest_path)
            except Exception as e:
                errors.append(f"{stored_name}: {e}")
        return errors

    def _is_xfconfd_running(self, user):
        """Comprueba si xfconfd sigue en ejecución para el usuario indicado."""
        try:
            result = subprocess.run(
                ["pgrep", "-u", user, "xfconfd"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            return result.returncode == 0
        except FileNotFoundError:
            # Si pgrep no está disponible, asumimos que puede seguir en ejecución.
            return True

    def _stop_xfconfd(self):
        """Detiene xfconfd de forma controlada (SIGTERM y luego SIGKILL si es necesario)."""
        user = getpass.getuser()
        print("⏳ Deteniendo demonio xfconfd en segundo plano...")

        try:
            term_result = subprocess.run(
                ["pkill", "-u", user, "xfconfd"],
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except FileNotFoundError:
            print("⚠️  No se encontró 'pkill'; no se pudo detener xfconfd automáticamente.")
            return

        # Si no había proceso, pkill devuelve distinto de 0; no es un error.
        if term_result.returncode != 0 and not self._is_xfconfd_running(user):
            return

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if not self._is_xfconfd_running(user):
                return
            time.sleep(0.1)

        if self._is_xfconfd_running(user):
            print("⚠️  xfconfd no respondió a SIGTERM; enviando SIGKILL...")
            try:
                subprocess.run(
                    ["pkill", "-9", "-u", user, "xfconfd"],
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            except FileNotFoundError:
                return

    def _configured_wm_command(self):
        """Lee el gestor de ventanas configurado en xfce4-session.xml."""
        session_xml = (
            self.xfce_config_path
            / "xfconf"
            / "xfce-perchannel-xml"
            / "xfce4-session.xml"
        )
        if session_xml.is_file():
            try:
                root = ET.parse(session_xml).getroot()
                for prop in root.iter("property"):
                    if (
                        prop.attrib.get("name") == "Client0_Command"
                        and prop.attrib.get("type") == "array"
                    ):
                        values = [
                            value.attrib.get("value")
                            for value in prop.findall("value")
                            if value.attrib.get("type") == "string"
                            and value.attrib.get("value")
                        ]
                        if values:
                            return values[0]
            except Exception:
                pass
        return "xfwm4"

    @staticmethod
    def _is_executable(command):
        candidate = Path(command)
        if candidate.is_absolute():
            return candidate.is_file() and os.access(candidate, os.X_OK)
        return shutil.which(command) is not None

    def _reload_xfce_components(self):
        """Recarga componentes XFCE para aplicar cambios en la sesión actual."""
        # El panel se reinicia para reflejar la nueva configuración.
        subprocess.run(["xfce4-panel", "-r"], stderr=subprocess.DEVNULL, check=False)
        # Recargar escritorio si está disponible.
        if shutil.which("xfdesktop"):
            subprocess.run(["xfdesktop", "--reload"], stderr=subprocess.DEVNULL, check=False)
        # Reaplicar settings (tema, fuentes, xsettings) en la sesión viva.
        if shutil.which("xfsettingsd"):
            try:
                subprocess.Popen(
                    ["xfsettingsd", "--replace"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                pass
        # Reiniciar el WM indicado por la configuración restaurada (o xfwm4 por defecto)
        # para aplicar xfwm4.xml y el binario configurado sin cerrar sesión.
        wm_cmd = self._configured_wm_command()
        if not self._is_executable(wm_cmd):
            wm_cmd = "xfwm4"
        if self._is_executable(wm_cmd):
            try:
                subprocess.Popen(
                    [wm_cmd, "--replace"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                pass

    def _safe_apply_xfce_config(self, source_path):
        """Aplica la configuración deteniendo xfconfd y con respaldo temporal para rollback"""
        source_path = Path(source_path)
        source_xfce = source_path / "xfce4"
        source_gtk = source_path / "gtk.css"

        if not source_xfce.exists() or not source_xfce.is_dir():
            print(f"❌ La configuración seleccionada no contiene una carpeta válida: {source_xfce}")
            return False

        temp_backup_dir = None
        backed_up_xfce = None
        backed_up_gtk = None
        backed_up_assets = {}
        preserve_temp_backup = False

        try:
            self._stop_xfconfd()

            temp_backup_dir = Path(tempfile.mkdtemp(prefix="xfce_config_backup_"))

            # Respaldar configuración actual antes de modificarla
            if self.xfce_config_path.exists():
                backed_up_xfce = temp_backup_dir / "xfce4"
                shutil.copytree(self.xfce_config_path, backed_up_xfce)

            if self.gtk_css_path.exists():
                backed_up_gtk = temp_backup_dir / "gtk.css"
                shutil.copy2(self.gtk_css_path, backed_up_gtk)

            # Reemplazar xfce4 con staging + renames (evita borrar la ruta viva)
            self._replace_dir_by_swap(self.xfce_config_path, source_xfce, label="xfce4")

            # Restablecer archivo gtk.css si está presente en la configuración seleccionada
            if source_gtk.exists():
                self.gtk_css_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_gtk, self.gtk_css_path)
                print("🎨 Estilos GTK (gtk.css) aplicados correctamente.")

            # Restaurar assets de usuario (merge/copy-over, sin borrar extras)
            self._restore_user_assets_from_source(source_path, temp_backup_dir, backed_up_assets)

            print("✅ Configuración restaurada a tu usuario.")

            # Recargar componentes XFCE para aplicar al instante en la sesión actual
            self._reload_xfce_components()
            print("🔄 Panel y componentes de XFCE recargados.")
            return True

        except Exception as e:
            print(f"❌ Error al aplicar configuración: {e}")
            rollback_errors = []

            # Intentar rollback de xfce4 usando el mismo esquema de swap robusto
            try:
                if backed_up_xfce and backed_up_xfce.exists():
                    self._replace_dir_by_swap(
                        self.xfce_config_path, backed_up_xfce, label="xfce4 (rollback)"
                    )
                elif backed_up_xfce is None:
                    # No había configuración previa respaldada; no hay nada que restaurar.
                    pass
            except Exception as rollback_error:
                rollback_errors.append(f"xfce4: {rollback_error}")

            # Intentar rollback de gtk.css (solo si había respaldo previo)
            try:
                if backed_up_gtk and backed_up_gtk.exists():
                    self.gtk_css_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backed_up_gtk, self.gtk_css_path)
            except Exception as rollback_error:
                rollback_errors.append(f"gtk.css: {rollback_error}")

            rollback_errors.extend(self._rollback_user_assets(backed_up_assets))

            if rollback_errors:
                preserve_temp_backup = True
                print("❌ No se pudo completar el rollback automáticamente:")
                for err in rollback_errors:
                    print(f"   - {err}")
                if temp_backup_dir and temp_backup_dir.exists():
                    print(f"⚠️  Respaldo temporal conservado en: {temp_backup_dir}")
            else:
                if backed_up_xfce or backed_up_gtk or backed_up_assets:
                    print("↩️  Se restauró la configuración previa desde el respaldo temporal.")
                else:
                    print("ℹ️  No había configuración previa que restaurar.")

            return False

        finally:
            self._cleanup_temp_backup(temp_backup_dir, preserve=preserve_temp_backup)

    def get_next_config_folder(self):
        """Genera dinámicamente xfce4, xfce4_1, xfce4_2, etc."""
        if not (self.current_config_dir / "xfce4").exists():
            return "xfce4"

        counter = 1
        while (self.current_config_dir / f"xfce4_{counter}").exists():
            counter += 1
        return f"xfce4_{counter}"

    def save_current_config(self):
        """Guarda configuración creando carpetas numeradas (xfce4, xfce4_1, xfce4_2...)"""
        if not self.verify_xfce_config():
            input("Presione Enter para continuar...")
            return

        target_folder_name = self.get_next_config_folder()
        print(f"\n📂 Se guardará como: current_config/{target_folder_name}")

        confirm = input("¿Guardar la configuración actual del sistema? (s/N): ")
        if confirm.lower() != "s":
            print("❌ Operación cancelada")
            input("Presione Enter para continuar...")
            return

        try:
            self.current_config_dir.mkdir(parents=True, exist_ok=True)
            target_path = self.current_config_dir / target_folder_name
            target_path.mkdir(parents=True, exist_ok=True)

            # Copiar xfce4
            shutil.copytree(self.xfce_config_path, target_path / "xfce4")

            # Copiar gtk.css si existe
            if self.gtk_css_path.exists():
                shutil.copy2(self.gtk_css_path, target_path / "gtk.css")

            # Copiar assets de usuario (temas, iconos, fuentes) si existen
            self._copy_user_assets_to_target(target_path)

            size = sum(f.stat().st_size for f in target_path.rglob("*") if f.is_file())
            size_mb = size / (1024 * 1024)

            print(f"✅ Configuración guardada en: current_config/{target_folder_name}")
            print(f"   Tamaño: {size_mb:.2f} MB")

        except Exception as e:
            print(f"❌ Error al guardar configuración: {e}")
            input("Presione Enter para continuar...")
            return

        input("\nPresione Enter para continuar...")

    def restore_from_saved_configs(self):
        """Muestra menú para elegir qué configuración guardada restaurar (xfce4, xfce4_1, etc.)"""
        if not self.current_config_dir.exists():
            print("❌ No existen configuraciones guardadas en current_config/")
            input("Presione Enter para continuar...")
            return

        saved_configs = [
            d for d in self.current_config_dir.iterdir() if d.is_dir() and (d / "xfce4").exists()
        ]
        saved_configs.sort(key=lambda x: x.name)

        if not saved_configs:
            print("❌ No se encontraron carpetas válidas en current_config/")
            input("Presione Enter para continuar...")
            return

        print("\n📦 CONFIGURACIONES GUARDADAS EN REPO:")
        print("=" * 50)
        for idx, cfg in enumerate(saved_configs, 1):
            print(f"  [{idx}] {cfg.name}")
        print("=" * 50)

        try:
            choice = int(
                input("\nSelecciona el número de configuración a restaurar (0 para cancelar): ")
            )
            if choice > 0 and choice <= len(saved_configs):
                selected = saved_configs[choice - 1]
                source = selected / "xfce4"
                destination = self.xfce_config_path
                confirm = input(
                    f"¿Restaurar '{selected.name}' desde {source} hacia {destination}? (s/N): "
                )
                if confirm.lower() == "s":
                    self._safe_apply_xfce_config(selected)
                else:
                    print("❌ Operación cancelada")
        except ValueError:
            print("Opción no válida.")

        input("Presione Enter para continuar...")

    def backup_current_config(self):
        """Guarda una copia de respaldo en backups/ con fecha y hora"""
        if not self.verify_xfce_config():
            return False

        print("💾 Guardando nuevo respaldo por fecha...")

        try:
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            backup_name = f"backup_{timestamp}"
            backup_path = self.backup_dir / backup_name
            backup_path.mkdir(parents=True, exist_ok=True)

            shutil.copytree(self.xfce_config_path, backup_path / "xfce4")

            if self.gtk_css_path.exists():
                shutil.copy2(self.gtk_css_path, backup_path / "gtk.css")

            # Copiar assets de usuario (temas, iconos, fuentes) si existen
            self._copy_user_assets_to_target(backup_path)

            size = sum(f.stat().st_size for f in backup_path.rglob("*") if f.is_file())
            size_mb = size / (1024 * 1024)

            print(f"✅ Respaldo creado exitosamente en backups/{backup_name}")
            print(f"   Tamaño: {size_mb:.2f} MB")
            return True

        except Exception as e:
            print(f"❌ Error al crear respaldo: {e}")
            return False

    def restore_from_backups(self):
        """Muestra la lista de respaldos por fecha para restaurar"""
        if not self.backup_dir.exists():
            print("❌ No existe la carpeta de respaldos")
            input("Presione Enter para continuar...")
            return

        backups = [d for d in self.backup_dir.iterdir() if d.is_dir()]
        backups.sort(key=lambda x: x.name, reverse=True)

        if not backups:
            print("❌ No hay respaldos guardados")
            input("Presione Enter para continuar...")
            return

        print("\n📂 RESPALDOS DISPONIBLES EN BACKUPS/:")
        print("=" * 50)
        for idx, b in enumerate(backups, 1):
            print(f"  [{idx}] {b.name}")
        print("=" * 50)

        try:
            choice = int(
                input("\nSelecciona el número de respaldo a restaurar (0 para cancelar): ")
            )
            if choice > 0 and choice <= len(backups):
                selected = backups[choice - 1]
                source = selected / "xfce4"
                destination = self.xfce_config_path
                confirm = input(
                    f"¿Restaurar '{selected.name}' desde {source} hacia {destination}? (s/N): "
                )
                if confirm.lower() == "s":
                    self._safe_apply_xfce_config(selected)
                else:
                    print("❌ Operación cancelada")
        except ValueError:
            print("Opción no válida.")
        input("Presione Enter para continuar...")

    def _asset_dir(self, stored_name):
        for name, path in self.user_asset_dirs:
            if name == stored_name:
                return path
        return Path.home() / stored_name

    def _read_xfconf_channel(self, channel_name):
        """Lee un canal xfconf XML y devuelve un dict {ruta_propiedad: valor}."""
        channel_path = (
            self.xfce_config_path / "xfconf" / "xfce-perchannel-xml" / f"{channel_name}.xml"
        )
        if not channel_path.exists():
            return {}

        try:
            tree = ET.parse(channel_path)
        except Exception:
            return {}

        values = {}

        def walk(node, path_parts):
            for prop in node.findall("property"):
                name = prop.attrib.get("name")
                if not name:
                    continue
                next_parts = path_parts + [name]
                prop_type = prop.attrib.get("type")
                if prop_type and prop_type != "empty":
                    value = prop.attrib.get("value", "")
                    values["/" + "/".join(next_parts)] = value
                walk(prop, next_parts)

        root = tree.getroot()
        walk(root, [])
        return values

    def _get_xfconf_selection(self, channel_values, key, default="(no detectado)"):
        value = channel_values.get(key)
        if value is None or value == "":
            return default
        return value

    def _collect_configured_selections(self):
        """Obtiene selecciones actuales desde xfconf (si existen)."""
        xsettings = self._read_xfconf_channel("xsettings")
        xfwm4 = self._read_xfconf_channel("xfwm4")

        return {
            "Tema GTK (Net/ThemeName)": self._get_xfconf_selection(xsettings, "/Net/ThemeName"),
            "Tema de iconos (Net/IconThemeName)": self._get_xfconf_selection(xsettings, "/Net/IconThemeName"),
            "Tema de cursor (Gtk/CursorThemeName)": self._get_xfconf_selection(xsettings, "/Gtk/CursorThemeName"),
            "Tamaño de cursor (Gtk/CursorThemeSize)": self._get_xfconf_selection(xsettings, "/Gtk/CursorThemeSize"),
            "Fuente UI (Gtk/FontName)": self._get_xfconf_selection(xsettings, "/Gtk/FontName"),
            "Fuente monoespaciada (Gtk/MonospaceFontName)": self._get_xfconf_selection(xsettings, "/Gtk/MonospaceFontName"),
            "Tema XFWM4 (/general/theme)": self._get_xfconf_selection(xfwm4, "/general/theme"),
        }

    def _read_small_text(self, path, max_chars=20000):
        try:
            if path.is_file() and path.stat().st_size <= 1024 * 1024:
                return path.read_text(encoding="utf-8", errors="ignore")[:max_chars]
        except Exception:
            return ""
        return ""

    def _detect_dir_source(self, path):
        """Detecta origen conocido leyendo nombres/README/index.theme."""
        names_to_check = [
            "README",
            "README.md",
            "readme",
            "readme.md",
            "index.theme",
            "LICENSE",
            "LICENSE.txt",
        ]
        haystack_parts = [path.name.lower()]
        for name in names_to_check:
            candidate = path / name
            text = self._read_small_text(candidate)
            if text:
                haystack_parts.append(text.lower())
        haystack = "\n".join(haystack_parts)

        if "somepaulo/morewaita" in haystack or "morewaita" in haystack:
            return {
                "name": "MoreWaita",
                "source": "https://github.com/somepaulo/MoreWaita",
                "install": "Clonar el repositorio y copiar/enlazar la carpeta del tema en `~/.local/share/icons/` o `~/.icons/`.",
                "apply": "Seleccionar el tema de iconos en Configuración de apariencia de XFCE > Iconos (o ajustar `Net/IconThemeName` en xsettings).",
            }

        return None

    def _detect_font_sources(self, fonts_dir):
        """Detecta fuentes conocidas en un directorio de fuentes."""
        detections = []
        if not fonts_dir.exists() or not fonts_dir.is_dir():
            return detections

        haystack_parts = []
        for name in ["README", "README.md", "readme.md", "LICENSE", "LICENSE.txt", "COPYING"]:
            text = self._read_small_text(fonts_dir / name)
            if text:
                haystack_parts.append(text.lower())

        try:
            file_names = [p.name.lower() for p in fonts_dir.iterdir() if p.is_file()]
        except Exception:
            file_names = []
        haystack_parts.extend(file_names[:200])
        haystack = "\n".join(haystack_parts)

        if "ryanoasis/nerd-fonts" in haystack or "iosevka" in haystack:
            detections.append(
                {
                    "name": "Iosevka / IosevkaTerm Nerd Font (Nerd Fonts)",
                    "source": "https://github.com/ryanoasis/nerd-fonts/releases (upstream: https://github.com/be5invis/Iosevka)",
                    "install": "Descargar el release de Nerd Fonts (IosevkaTerm), descomprimir los archivos `.ttf`/`.otf` en `~/.local/share/fonts/` y ejecutar `fc-cache -fv`.",
                    "apply": "Seleccionar la fuente en Configuración de apariencia de XFCE > Tipografías (UI y monoespaciada).",
                }
            )

        return detections

    def _summarize_directory_entries(self, path, limit=40):
        """Resume entradas de primer nivel de un directorio."""
        if not path.exists() or not path.is_dir():
            return []
        try:
            entries = sorted(path.iterdir(), key=lambda p: p.name.lower())
        except Exception:
            return []
        names = [entry.name + ("/" if entry.is_dir() else "") for entry in entries[:limit]]
        if len(entries) > limit:
            names.append(f"... ({len(entries) - limit} más)")
        return names

    def _summarize_fonts(self, fonts_dir, limit=30):
        """Resume fuentes por prefijo/familia sin listar cada archivo."""
        if not fonts_dir.exists() or not fonts_dir.is_dir():
            return {"count": 0, "families": [], "total_files": 0}

        try:
            files = [p for p in fonts_dir.iterdir() if p.is_file()]
        except Exception:
            return {"count": 0, "families": [], "total_files": 0}

        font_files = [
            p
            for p in files
            if p.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2"}
        ]
        families = {}
        for font in font_files:
            stem = font.stem
            family = stem.split("-")[0].split("_")[0].strip() or stem
            families[family] = families.get(family, 0) + 1

        sorted_families = sorted(families.items(), key=lambda item: (-item[1], item[0].lower()))
        summary = [f"{name} ({count} archivos)" for name, count in sorted_families[:limit]]
        if len(sorted_families) > limit:
            summary.append(f"... ({len(sorted_families) - limit} familias más)")
        return {"count": len(font_files), "families": summary, "total_files": len(files)}

    def _format_bullet_list(self, items, empty_text="- (ninguno)"):
        if not items:
            return [empty_text]
        return [f"- {item}" for item in items]

    def generate_assets_guide(self, output_path=None, interactive=True):
        """Genera una guía Markdown de assets/configuración (solo lectura + escritura de guía)."""
        guide_path = Path(output_path) if output_path else self.base_dir / "GUIA_ASSETS.md"

        if interactive:
            confirm = input(f"¿Generar guía de assets en {guide_path}? (s/N): ")
            if confirm.lower() != "s":
                print("❌ Operación cancelada")
                return None

        selections = self._collect_configured_selections()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        lines = []
        lines.append("# Guía de instalación y configuración de assets (XFCE)")
        lines.append("")
        lines.append(f"- Generado: {now}")
        lines.append(f"- Host (usuario): {getpass.getuser()}")
        lines.append("- Alcance: guía informativa (no instala ni modifica configuración del sistema)")
        lines.append("")
        lines.append("## Selecciones actuales detectadas (xfconf)")
        lines.append("")
        for label, value in selections.items():
            lines.append(f"- **{label}**: `{value}`")
        lines.append("")

        lines.append("## Estado de gtk.css")
        lines.append("")
        gtk_status = "existe" if self.gtk_css_path.exists() else "no existe"
        lines.append(f"- Ruta: `{self.gtk_css_path}`")
        lines.append(f"- Estado: {gtk_status}")
        if self.gtk_css_path.exists():
            try:
                size = self.gtk_css_path.stat().st_size
                lines.append(f"- Tamaño: {size} bytes")
            except Exception:
                pass
        lines.append("")

        themes_dir = self._asset_dir("themes")
        lines.append("## Temas GTK instalados (`~/.themes`)")
        lines.append("")
        lines.extend(self._format_bullet_list(self._summarize_directory_entries(themes_dir)))
        lines.append("")
        lines.append("### Detalle / instalación / aplicación (temas)")
        lines.append("")
        if themes_dir.exists() and themes_dir.is_dir():
            try:
                theme_dirs = sorted([p for p in themes_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
            except Exception:
                theme_dirs = []
            if not theme_dirs:
                lines.append("- (sin temas detectados)")
            for theme in theme_dirs:
                source = self._detect_dir_source(theme)
                lines.append(f"- **{theme.name}**")
                lines.append("  - Qué es: tema GTK/ventanas (carpeta en `~/.themes`).")
                if source:
                    lines.append(f"  - Fuente detectada: {source['source']}")
                    lines.append(f"  - Cómo instalar: {source['install']}")
                    lines.append("  - Config a aplicar: Apariencia > Estilo (`Net/ThemeName`) y/o Gestor de ventanas > Tema (`/general/theme` en xfwm4).")
                else:
                    lines.append("  - Cómo instalar: copiar la carpeta del tema a `~/.themes/` (o instalar el paquete del sistema que lo provea).")
                    lines.append("  - Fuente: (no detectada automáticamente)")
                    lines.append("  - Config a aplicar: Apariencia > Estilo (`Net/ThemeName`) y/o Gestor de ventanas > Tema (`/general/theme` en xfwm4).")
        else:
            lines.append("- (directorio `~/.themes` no encontrado)")
        lines.append("")

        local_share_themes_dir = self._asset_dir("local_share_themes")
        lines.append("## Temas GTK en `~/.local/share/themes` (resumen)")
        lines.append("")
        lines.extend(self._format_bullet_list(self._summarize_directory_entries(local_share_themes_dir)))
        lines.append("")
        if local_share_themes_dir.exists() and local_share_themes_dir.is_dir():
            try:
                local_theme_dirs = sorted([p for p in local_share_themes_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
            except Exception:
                local_theme_dirs = []
            if local_theme_dirs:
                lines.append("### Detalle (temas en `~/.local/share/themes`)")
                lines.append("")
                for theme in local_theme_dirs:
                    source = self._detect_dir_source(theme)
                    lines.append(f"- **{theme.name}**")
                    lines.append("  - Qué es: tema GTK/ventanas (carpeta en `~/.local/share/themes`).")
                    if source:
                        lines.append(f"  - Fuente detectada: {source['source']}")
                        lines.append(f"  - Cómo instalar: {source['install']}")
                        lines.append("  - Config a aplicar: Apariencia > Estilo (`Net/ThemeName`) y/o Gestor de ventanas > Tema (`/general/theme` en xfwm4).")
                    else:
                        lines.append("  - Cómo instalar: copiar la carpeta del tema a `~/.local/share/themes/` (o `~/.themes/`).")
                        lines.append("  - Fuente: (no detectada automáticamente)")
                        lines.append("  - Config a aplicar: Apariencia > Estilo (`Net/ThemeName`) y/o Gestor de ventanas > Tema (`/general/theme` en xfwm4).")
                lines.append("")

        icons_dir = self._asset_dir("icons")
        lines.append("## Temas de iconos instalados (`~/.icons`)")
        lines.append("")
        lines.extend(self._format_bullet_list(self._summarize_directory_entries(icons_dir)))
        lines.append("")
        lines.append("### Detalle / instalación / aplicación (iconos en `~/.icons`)")
        lines.append("")
        if icons_dir.exists() and icons_dir.is_dir():
            try:
                icon_dirs = sorted([p for p in icons_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
            except Exception:
                icon_dirs = []
            if not icon_dirs:
                lines.append("- (sin temas de iconos detectados)")
            for icon_theme in icon_dirs:
                source = self._detect_dir_source(icon_theme)
                lines.append(f"- **{icon_theme.name}**")
                lines.append("  - Qué es: tema de iconos (carpeta en `~/.icons`).")
                if source:
                    lines.append(f"  - Fuente detectada: {source['source']}")
                    lines.append(f"  - Cómo instalar: {source['install']}")
                    lines.append(f"  - Config a aplicar: {source['apply']}")
                else:
                    lines.append("  - Cómo instalar: copiar la carpeta del tema a `~/.icons/` o `~/.local/share/icons/`.")
                    lines.append("  - Fuente: (no detectada automáticamente)")
                    lines.append("  - Config a aplicar: Apariencia > Iconos (`Net/IconThemeName`).")
        else:
            lines.append("- (directorio `~/.icons` no encontrado)")
        lines.append("")

        local_icons_dir = self._asset_dir("local_share_icons")
        lines.append("## Iconos en `~/.local/share/icons` (resumen)")
        lines.append("")
        lines.extend(self._format_bullet_list(self._summarize_directory_entries(local_icons_dir)))
        lines.append("")
        if local_icons_dir.exists() and local_icons_dir.is_dir():
            try:
                local_icon_dirs = sorted([p for p in local_icons_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
            except Exception:
                local_icon_dirs = []
            if local_icon_dirs:
                lines.append("### Detalle (iconos locales)")
                lines.append("")
                for icon_theme in local_icon_dirs:
                    source = self._detect_dir_source(icon_theme)
                    lines.append(f"- **{icon_theme.name}**")
                    lines.append("  - Qué es: tema/carpeta de iconos en `~/.local/share/icons`.")
                    if source:
                        lines.append(f"  - Fuente detectada: {source['source']}")
                        lines.append(f"  - Cómo instalar: {source['install']}")
                        lines.append(f"  - Config a aplicar: {source['apply']}")
                    else:
                        lines.append("  - Cómo instalar: copiar la carpeta a `~/.local/share/icons/`.")
                        lines.append("  - Fuente: (no detectada automáticamente)")
                        lines.append("  - Config a aplicar: Apariencia > Iconos (`Net/IconThemeName`).")
                lines.append("")

        fonts_dir = self._asset_dir("local_share_fonts")
        lines.append("## Fuentes en `~/.local/share/fonts` (resumen)")
        lines.append("")
        font_summary = self._summarize_fonts(fonts_dir)
        lines.append(f"- Total archivos de fuente detectados: {font_summary.get('count', 0)}")
        lines.append(f"- Total de archivos en el directorio: {font_summary.get('total_files', 0)}")
        lines.append("")
        lines.append("### Familias/prefijos detectados")
        lines.append("")
        lines.extend(self._format_bullet_list(font_summary.get("families", [])))
        lines.append("")

        font_sources = self._detect_font_sources(fonts_dir)
        lines.append("### Detalle / instalación / aplicación (fuentes)")
        lines.append("")
        if font_sources:
            for src in font_sources:
                lines.append(f"- **{src['name']}**")
                lines.append("  - Qué es: familia de fuentes detectada en `~/.local/share/fonts`.")
                lines.append(f"  - Fuente detectada: {src['source']}")
                lines.append(f"  - Cómo instalar: {src['install']}")
                lines.append(f"  - Config a aplicar: {src['apply']}")
        else:
            lines.append("- No se detectó una fuente conocida automáticamente (Iosevka/Nerd Fonts) por README/nombres.")
            lines.append("- Qué es: fuentes locales del usuario (`~/.local/share/fonts`).")
            lines.append("- Cómo instalar: copiar archivos `.ttf`/`.otf` a `~/.local/share/fonts/` y ejecutar `fc-cache -fv`.")
            lines.append("- Fuente: (no detectada automáticamente)")
            lines.append("- Config a aplicar: Apariencia > Tipografías (UI y monoespaciada).")
        lines.append("")

        lines.append("## Cómo aplicar")
        lines.append("")
        lines.append("1. Instalar/copiar los assets necesarios (temas en `~/.themes` o `~/.local/share/themes`, iconos en `~/.icons` o `~/.local/share/icons`, fuentes en `~/.local/share/fonts`).")
        lines.append("2. Si instalaste fuentes nuevas, ejecutar `fc-cache -fv`.")
        lines.append("3. Aplicar la configuración de XFCE con este script (opciones de restauración) o manualmente en Configuración de XFCE:")
        lines.append("   - Apariencia > Estilo (tema GTK)")
        lines.append("   - Apariencia > Iconos")
        lines.append("   - Apariencia > Tipografías (UI y monoespaciada)")
        lines.append("   - Gestor de ventanas > Tema (XFWM4)")
        lines.append("   - Ratón y panel táctil > Tema de cursor / tamaño")
        lines.append("4. Si restaurás con este script, puede ser necesario cerrar sesión o reiniciar XFCE para ver todos los cambios.")
        lines.append("")
        lines.append("## Nota")
        lines.append("")
        lines.append("Esta guía no copia binarios pesados al repositorio. Sirve como referencia para reinstalar/configurar los assets.")
        lines.append("")

        content = "\n".join(lines)
        guide_path = Path(guide_path)
        guide_path.parent.mkdir(parents=True, exist_ok=True)
        guide_path.write_text(content, encoding="utf-8")

        print(f"✅ Guía de assets generada en: {guide_path}")
        return guide_path

    def show_menu(self):
        """Muestra el menú principal"""
        self.create_directories()
        first = True
        while True:
            if not first:
                os.system("clear")
            first = False
            print("\n" + "=" * 50)
            print("🎬 XFCE CONFIGURATION MANAGER - 🐧 Linux")
            print("=" * 50)

            current_status = "✅" if self.xfce_config_path.exists() else "❌"
            print(f"Configuración en tu sistema: {current_status}")
            print(f"📍 Ruta: {self.xfce_config_path}")

            saved_count = (
                len([d for d in self.current_config_dir.iterdir() if d.is_dir() and (d / "xfce4").exists()])
                if self.current_config_dir.exists()
                else 0
            )
            b_count = len([d for d in self.backup_dir.iterdir() if d.is_dir()]) if self.backup_dir.exists() else 0

            print(f"Configuraciones en current_config/: {saved_count}")
            print(f"Backups en backups/: {b_count}")
            print("=" * 50)

            print("  1. Guardar configuración actual (Crear xfce4, xfce4_1, xfce4_2...)")
            print("  2. Restaurar una configuración guardada (current_config/)")
            print("  3. Restaurar un respaldo por fecha (backups/)")
            print("  4. Crear respaldo por fecha ahora")
            print("  5. Generar guía de instalación/configuración de assets (temas/iconos/fuentes)")
            print("  6. Salir")
            print("=" * 50)

            try:
                opc = input("Selecciona opción (1-6): ").strip()
                if opc == "1":
                    self.save_current_config()
                elif opc == "2":
                    self.restore_from_saved_configs()
                elif opc == "3":
                    self.restore_from_backups()
                elif opc == "4":
                    confirm = input("¿Crear un respaldo por fecha ahora? (s/N): ")
                    if confirm.lower() == "s":
                        self.backup_current_config()
                    else:
                        print("❌ Operación cancelada")
                    input("\nPresione Enter para continuar...")
                elif opc == "5":
                    self.generate_assets_guide()
                    input("\nPresione Enter para continuar...")
                elif opc == "6":
                    print("\n¡Hasta luego!")
                    break
                else:
                    print("⚠️ Opción no válida.")
                    input("Presione Enter para continuar...")
            except KeyboardInterrupt:
                print("\nOperación cancelada por el usuario.")
                break

    def show_dry_run(self):
        """Muestra acciones disponibles sin modificar archivos."""
        print("\n=== DRY RUN (sin cambios) ===")
        print(f"Origen de configuración XFCE: {self.xfce_config_path}")
        print(f"Origen de gtk.css: {self.gtk_css_path}")
        print(f"Directorio de configuraciones guardadas: {self.current_config_dir}")
        print(f"Directorio de respaldos: {self.backup_dir}")
        print(f"Existe configuración XFCE: {'sí' if self.xfce_config_path.exists() else 'no'}")
        print(f"Existe gtk.css: {'sí' if self.gtk_css_path.exists() else 'no'}")
        print("Assets de usuario (se copian si existen):")
        for stored_name, system_path in self.user_asset_dirs:
            exists = system_path.exists() and system_path.is_dir()
            print(f"  - {stored_name}: {system_path} ({'sí' if exists else 'no'})")

        saved_count = (
            len(
                [
                    d
                    for d in self.current_config_dir.iterdir()
                    if d.is_dir() and (d / "xfce4").exists()
                ]
            )
            if self.current_config_dir.exists()
            else 0
        )
        b_count = (
            len([d for d in self.backup_dir.iterdir() if d.is_dir()])
            if self.backup_dir.exists()
            else 0
        )
        print(f"Configuraciones guardadas disponibles: {saved_count}")
        print(f"Respaldos disponibles: {b_count}")
        print("\nAcciones disponibles (interactivas):")
        print("  1. Guardar configuración actual (Crear xfce4, xfce4_1, ...)")
        print("  2. Restaurar una configuración guardada (current_config/)")
        print("  3. Restaurar un respaldo por fecha (backups/)")
        print("  4. Crear respaldo por fecha ahora")
        print("  5. Generar guía de instalación/configuración de assets (temas/iconos/fuentes)")
        print("  6. Salir")
        print(f"\nGuía de assets (salida): {self.base_dir / 'GUIA_ASSETS.md'}")
        print("No se realizaron cambios.")

    def run(self, dry_run=False):
        """Ejecuta el programa"""
        env_ok = self.detect_environment()
        config_ok = self.verify_xfce_config()

        if dry_run:
            self.show_dry_run()
            return

        if not env_ok:
            input("Presione Enter para salir...")
            return

        if not config_ok:
            input("Presione Enter para salir...")
            return

        self.show_menu()
