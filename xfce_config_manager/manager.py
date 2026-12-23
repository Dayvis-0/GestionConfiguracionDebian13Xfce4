"""
Core logic for XFCE Configuration Manager.
"""

import getpass
import os
import platform
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path


class XFCEConfigManager:
    def __init__(self):
        self.xfce_config_path = Path.home() / ".config" / "xfce4"
        self.gtk_css_path = Path.home() / ".config" / "gtk-3.0" / "gtk.css"
        self.user_asset_dirs = [
            ("themes", Path.home() / ".themes"),
            ("icons", Path.home() / ".icons"),
            ("local_share_icons", Path.home() / ".local" / "share" / "icons"),
            ("local_share_fonts", Path.home() / ".local" / "share" / "fonts"),
        ]

        base_dir = Path(__file__).resolve().parent.parent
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
            shutil.rmtree(temp_path, ignore_errors=True)

    def _copy_user_assets_to_target(self, target_path):
        """Copia directorios de assets del usuario al destino si existen."""
        for stored_name, system_path in self.user_asset_dirs:
            if system_path.exists() and system_path.is_dir():
                shutil.copytree(system_path, target_path / stored_name)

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
            shutil.copytree(asset_source, system_path, dirs_exist_ok=True)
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

            # Eliminar configuración actual en disco
            if self.xfce_config_path.exists():
                shutil.rmtree(self.xfce_config_path)

            # Copiar nueva configuración xfce4
            shutil.copytree(source_xfce, self.xfce_config_path)

            # Restablecer archivo gtk.css si está presente en la configuración seleccionada
            if source_gtk.exists():
                self.gtk_css_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_gtk, self.gtk_css_path)
                print("🎨 Estilos GTK (gtk.css) aplicados correctamente.")

            # Restaurar assets de usuario (merge/copy-over, sin borrar extras)
            self._restore_user_assets_from_source(source_path, temp_backup_dir, backed_up_assets)

            print("✅ Configuración restaurada a tu usuario.")

            # Reiniciar panel para aplicar al instante
            subprocess.run(["xfce4-panel", "-r"], stderr=subprocess.DEVNULL, check=False)
            print("🔄 Panel de XFCE reiniciado.")
            return True

        except Exception as e:
            print(f"❌ Error al aplicar configuración: {e}")
            rollback_errors = []

            # Intentar rollback de xfce4
            try:
                if backed_up_xfce and backed_up_xfce.exists():
                    if self.xfce_config_path.exists():
                        shutil.rmtree(self.xfce_config_path)
                    shutil.copytree(backed_up_xfce, self.xfce_config_path)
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

    def show_menu(self):
        """Muestra el menú principal"""
        self.create_directories()
        while True:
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
            print("  5. Salir")
            print("=" * 50)

            try:
                opc = input("Selecciona opción (1-5): ").strip()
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
                    print("\n¡Hasta luego!")
                    break
                else:
                    print("⚠️ Opción no válida.")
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
        print("  5. Salir")
        print("\nNo se realizaron cambios.")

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
