"""Panel multimedia de Windows (SMTC) para YMusic Desktop.

Muestra título, artista, carátula y tiempo en el panel multimedia de Windows 10/11
(el que aparece con las teclas ⏯ ⏭ ⏮ o en la pantalla de bloqueo) y recibe sus
botones. Si los paquetes de WinRT no están instalados, todo queda inactivo sin
romper la aplicación.
"""

from __future__ import annotations

import sys
from typing import Callable

APP_USER_MODEL_ID = "YMusicDesktop.Player"


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Registra el nombre de la app en el panel de volumen (llamar antes de crear ventanas)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def smtc_available() -> bool:
    """True si los paquetes de WinRT para SMTC están instalados."""
    try:
        from winrt.windows.media import (  # noqa: F401
            MediaPlaybackStatus,
            MediaPlaybackType,
            SystemMediaTransportControlsButton,
        )
        from winrt.windows.media.interop import get_for_window  # noqa: F401
    except Exception:
        return False
    return True


class WindowsSmtc:
    """Envoltorio pequeño y tolerante a fallos de SystemMediaTransportControls."""

    def __init__(self, hwnd: int, on_button: Callable[[str], None]) -> None:
        self.available = False
        self._controls = None
        self._token = None
        self._on_button = on_button
        self._last: tuple | None = None
        if sys.platform != "win32" or not hwnd:
            return
        try:
            from winrt.windows.media import (
                MediaPlaybackStatus,
                MediaPlaybackType,
                SystemMediaTransportControlsButton,
            )
            from winrt.windows.media.interop import get_for_window
        except Exception:
            return
        self._Status = MediaPlaybackStatus
        self._Type = MediaPlaybackType
        self._Buttons = SystemMediaTransportControlsButton
        try:
            self._controls = get_for_window(int(hwnd))
            self._controls.is_play_enabled = True
            self._controls.is_pause_enabled = True
            self._controls.is_next_enabled = True
            self._controls.is_previous_enabled = True
            self._token = self._controls.add_button_pressed(self._on_pressed)
            self.available = True
        except Exception:
            self._controls = None
            self.available = False

    # ------------------------------------------------------------- eventos
    def _on_pressed(self, _sender, args) -> None:
        try:
            button = args.button
            name = {
                self._Buttons.PLAY: "play",
                self._Buttons.PAUSE: "pause",
                self._Buttons.NEXT: "next",
                self._Buttons.PREVIOUS: "previous",
                self._Buttons.STOP: "stop",
            }.get(button)
            if name:
                self._on_button(name)
        except Exception:
            pass

    # ------------------------------------------------------------- estado
    def set_track(
        self,
        title: str,
        artist: str = "",
        album: str = "",
        thumbnail_url: str = "",
    ) -> None:
        if not self.available:
            return
        try:
            updater = self._controls.display_updater
            updater.type = self._Type.MUSIC
            props = updater.music_properties
            props.title = title or ""
            props.artist = artist or ""
            props.album_title = album or ""
            if thumbnail_url:
                try:
                    from winrt.windows.foundation import Uri
                    from winrt.windows.storage.streams import RandomAccessStreamReference

                    updater.thumbnail = RandomAccessStreamReference.create_from_uri(
                        Uri(thumbnail_url)
                    )
                except Exception:
                    pass
            updater.update()
            self._last = None
        except Exception:
            pass

    def set_state(self, playing: bool, stopped: bool = False) -> None:
        if not self.available:
            return
        try:
            if stopped:
                self._controls.playback_status = self._Status.STOPPED
            elif playing:
                self._controls.playback_status = self._Status.PLAYING
            else:
                self._controls.playback_status = self._Status.PAUSED
        except Exception:
            pass

    def set_timeline(self, position_ms: int, duration_ms: int) -> None:
        if not self.available:
            return
        try:
            from datetime import timedelta

            from winrt.windows.media import SystemMediaTransportControlsTimelineProperties

            duration_ms = max(0, int(duration_ms))
            position_ms = max(0, min(int(position_ms), duration_ms or int(position_ms)))
            snap = (position_ms // 1000, duration_ms // 1000)
            if snap == self._last:
                return
            self._last = snap
            timeline = SystemMediaTransportControlsTimelineProperties()
            zero = timedelta(0)
            total = timedelta(milliseconds=duration_ms)
            timeline.start_time = zero
            timeline.min_seek_time = zero
            timeline.max_seek_time = total
            timeline.end_time = total
            timeline.position = timedelta(milliseconds=position_ms)
            self._controls.update_timeline_properties(timeline)
        except Exception:
            pass

    def close(self) -> None:
        if not self.available:
            return
        try:
            if self._token is not None:
                self._controls.remove_button_pressed(self._token)
            self._controls.is_enabled = False
        except Exception:
            pass
        self.available = False
