"""
CLI entrypoints for XFCE Configuration Manager.
"""

import argparse

from .manager import XFCEConfigManager


def main():
    parser = argparse.ArgumentParser(description="XFCE Configuration Manager")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Muestra lo que haría el script sin modificar archivos.",
    )
    args = parser.parse_args()

    manager = XFCEConfigManager()
    manager.run(dry_run=args.dry_run)
