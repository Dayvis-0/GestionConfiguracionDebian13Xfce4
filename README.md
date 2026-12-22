# XFCE Configuration Manager

Script en Python para guardar y restaurar configuraciones de XFCE en Linux.

## Características

- Detecta automáticamente si el sistema es Linux y si la sesión usa XFCE.
- Guarda la configuración actual de `~/.config/xfce4` en carpetas numeradas dentro de `current_config/`.
- Crea respaldos fechados en `backups/`.
- Restaura configuraciones guardadas o respaldos fechados.
- Incluye confirmaciones antes de acciones que modifican archivos.
- Al restaurar, intenta aplicar la configuración de forma segura (respaldo temporal y rollback si falla la copia).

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

5. **Salir**

## Qué guarda y qué restaura

- Siempre copia la carpeta `~/.config/xfce4`.
- Si existe `~/.config/gtk-3.0/gtk.css`, también lo copia.
- Al restaurar:
  - valida que la carpeta seleccionada contenga `xfce4/`;
  - muestra en la confirmación las rutas exactas de origen y destino;
  - detiene `xfconfd` de forma controlada (SIGTERM y, si no responde, SIGKILL) antes de aplicar cambios;
  - hace un respaldo temporal de la configuración actual para intentar rollback si algo falla;
  - copia `xfce4` y, si está presente en el respaldo seleccionado, también `gtk.css`;
  - reinicia el panel con `xfce4-panel -r`.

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

- El script modifica archivos dentro de `~/.config/`.
- Después de restaurar, puede ser necesario cerrar sesión o reiniciar XFCE para que todos los cambios se vean por completo.
- Los respaldos y configuraciones guardadas contienen preferencias de XFCE, no archivos personales.
