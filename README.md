# XFCE Configuration Manager

Script en Python para guardar y restaurar configuraciones de XFCE en Linux.

## Características

- Detecta automáticamente si el sistema es Linux y si la sesión usa XFCE.
- Guarda la configuración actual de `~/.config/xfce4` en carpetas numeradas dentro de `current_config/`.
- Crea respaldos fechados en `backups/`.
- Restaura configuraciones guardadas o respaldos fechados.
- Incluye confirmaciones antes de acciones que modifican archivos.
- Al restaurar, intenta aplicar la configuración de forma segura (respaldo temporal y rollback si falla la copia).
- También guarda/restaura assets de apariencia del usuario (temas, iconos y fuentes) cuando existen.
- Genera una guía Markdown (`GUIA_ASSETS.md`) con assets detectados, fuentes de instalación (best-effort) y pasos para aplicar la configuración, sin copiar binarios pesados al repositorio.

## Requisitos

- Linux con entorno de escritorio XFCE
- Python 3

## Uso

Comando recomendado (como módulo):

```bash
python3 -m xfce_config_manager
```

También funciona el wrapper de compatibilidad:

```bash
python3 xfce_config_manager.py
```

O, si tiene permisos de ejecución:

```bash
./xfce_config_manager.py
```

Modo de simulación (no modifica archivos de configuración del sistema):

```bash
python3 -m xfce_config_manager --dry-run
```

## Opciones del menú

1. **Guardar configuración actual**  
   Crea una copia numerada en `current_config/` (`xfce4`, `xfce4_1`, `xfce4_2`, etc.). No sobrescribe una carpeta única.

2. **Restaurar una configuración guardada**  
   Muestra las carpetas disponibles en `current_config/` y restaura la seleccionada.

3. **Restaurar un respaldo por fecha**  
   Muestra los respaldos disponibles en `backups/` y restaura el seleccionado.

4. **Crear respaldo por fecha ahora**  
   Crea un respaldo inmediato en `backups/` con nombre `backup_YYYY-MM-DD_HH-MM-SS/`.

5. **Generar guía de instalación/configuración de assets (temas/iconos/fuentes)**  
   Escanea la configuración/activos actuales del usuario y genera `GUIA_ASSETS.md` en la raíz del proyecto. La guía incluye selecciones de xfconf (tema GTK/iconos/cursor/fuentes/xfwm4), estado de `gtk.css`, temas/iconos/fuentes detectados y pasos de instalación/aplicación (best-effort). No copia binarios pesados.

6. **Salir**

## Qué guarda y qué restaura

- Siempre copia la carpeta `~/.config/xfce4`.
- Si existe `~/.config/gtk-3.0/gtk.css`, también lo copia.
- Si existen, también copia estos directorios de assets del usuario:
  - `~/.themes` → `themes/`
  - `~/.icons` → `icons/`
  - `~/.local/share/icons` → `local_share_icons/`
  - `~/.local/share/fonts` → `local_share_fonts/`
- Al restaurar:
  - valida que la carpeta seleccionada contenga `xfce4/`;
  - muestra en la confirmación las rutas exactas de origen y destino;
  - detiene `xfconfd` de forma controlada (SIGTERM y, si no responde, SIGKILL) antes de aplicar cambios;
  - hace un respaldo temporal de la configuración actual para intentar rollback si algo falla;
  - copia `xfce4` y, si está presente en el respaldo seleccionado, también `gtk.css` (comportamiento existente);
  - restaura los assets de usuario presentes en el respaldo haciendo **merge/copy-over** (`copytree(..., dirs_exist_ok=True)`), creando directorios padre si hace falta y **sin borrar** archivos existentes no relacionados en el destino;
  - reinicia el panel con `xfce4-panel -r`.

## Guía de assets (sin binarios pesados)

La opción 5 genera `GUIA_ASSETS.md` en la raíz del proyecto (`GestionConfiguracionDebian13Xfce4/GUIA_ASSETS.md`) con:

- selecciones actuales de xfconf (tema GTK, iconos, cursor/tamaño, fuente UI, fuente monoespaciada, tema XFWM4);
- estado/ruta de `gtk.css`;
- temas en `~/.themes`, iconos en `~/.icons` y resumen de `~/.local/share/icons`;
- resumen de fuentes en `~/.local/share/fonts` (por familia/prefijo y conteo, sin listar cada archivo);
- para cada item detectado: qué es, cómo instalar (best-effort), fuente/URL cuando se detecta y qué configurar en XFCE.

Detecciones automáticas incluidas (best-effort):
- **MoreWaita**: por nombre de carpeta o README/index.theme que contenga `somepaulo/MoreWaita`.
- **Iosevka / Nerd Fonts**: por README o nombres de archivos que contengan `ryanoasis/nerd-fonts` o `Iosevka`.

Esta guía es de solo lectura para el sistema (solo escribe el archivo Markdown de salida). No descarga ni copia binarios de temas/iconos/fuentes al repositorio.

## Estructura del proyecto

```text
.
├── xfce_config_manager/      # Paquete principal
│   ├── __init__.py
│   ├── __main__.py           # Entrada para `python3 -m xfce_config_manager`
│   ├── cli.py                # CLI (argparse/menú)
│   └── manager.py            # Lógica principal (XFCEConfigManager)
├── xfce_config_manager.py    # Wrapper de compatibilidad
├── tests/                    # Pruebas unitarias
├── README.md                 # Este archivo
├── GUIA_ASSETS.md            # Guía generada (opción 5; no contiene binarios)
├── current_config/           # Configuraciones guardadas (puede contener xfce4, xfce4_1, ...)
└── backups/                  # Respaldos fechados (backup_YYYY-MM-DD_HH-MM-SS/)
```

Notas:
- `current_config/` y `backups/` se crean automáticamente si no existen.
- El script no mantiene una carpeta local `xfce4/` como "copia maestra" obligatoria.
- Los respaldos fechados **no** se rotan automáticamente a un máximo de 2; se acumulan hasta que los borres manualmente.

## Pruebas

```bash
python3 -m unittest discover -s tests -v
```

## Notas importantes

- El script modifica archivos dentro de `~/.config/` y, al restaurar assets, también puede escribir en `~/.themes`, `~/.icons` y `~/.local/share/` (iconos/fuentes).
- Después de restaurar, puede ser necesario cerrar sesión o reiniciar XFCE para que todos los cambios se vean por completo.
- Los respaldos y configuraciones guardadas contienen preferencias de XFCE y assets de apariencia del usuario (temas/iconos/fuentes) cuando existen.
