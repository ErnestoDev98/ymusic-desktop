"""Inicio automático con Windows (entrada en HKCU\\...\\Run)."""

from __future__ import annotations

import os
import sys

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "YMusicDesktop"


def startup_command() -> str:
    """Comando que Windows ejecutará al iniciar sesión (minimizado en la bandeja)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    # Ejecutando desde Python: usar pythonw si existe junto al intérprete
    python_exe = sys.executable
    pythonw = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
    if os.path.isfile(pythonw):
        python_exe = pythonw
    run_py = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py"
    )
    return f'"{python_exe}" "{run_py}" --minimized'


def is_startup_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
        return bool(value)
    except OSError:
        return False
    except Exception:
        return False


def set_startup_enabled(enabled: bool) -> bool:
    """Activa o desactiva el inicio con Windows. Devuelve True si tuvo éxito."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
    except Exception:
        return False
