"""Pruebas sin red de YMusic Desktop."""

from __future__ import annotations

import math
import os
import struct
import tempfile
import time
import unittest
import wave

from ymusic_app import backend, store
from ymusic_app.backend import (
    DownloadCancelled,
    YtMusicError,
    VlcPlayer,
    _cleanup_partial,
    _parse_lrc,
    apply_cookies,
    check_app_update,
    clean_track_title,
    discard_partial,
    download_audio,
    download_update,
    ensure_ffmpeg,
    fetch_lyrics,
    fetch_lyrics_data,
    ffmpeg_location,
    friendly_error,
    is_newer_version,
    parse_version,
    parse_youtube_url,
    partial_file_for,
    partial_size_mb,
    prune_partial_files,
    ytdlp_version,
)
from ymusic_app.models import Song, format_duration
from ymusic_app.theme import build_qss, palette


class ModelTests(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual(format_duration(0), "—")
        self.assertEqual(format_duration(None), "—")
        self.assertEqual(format_duration(65), "1:05")
        self.assertEqual(format_duration(291), "4:51")
        self.assertEqual(format_duration(3661), "1:01:01")

    def test_song_defaults_and_roundtrip(self):
        song = Song(id="Cr8K88UcO0s", title="Tema", channel="Canal", duration=214)
        self.assertEqual(song.url, "https://www.youtube.com/watch?v=Cr8K88UcO0s")
        self.assertIn("Cr8K88UcO0s", song.thumbnail)
        self.assertFalse(song.is_local)
        again = Song.from_dict(song.to_dict())
        self.assertEqual(again, song)
        local = Song(id="x", title="Local", local_path="C:/music/a.m4a")
        self.assertTrue(local.is_local)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = (
            store.APP_DIR,
            store.CONFIG_PATH,
            store.PLAYLISTS_PATH,
            store.DOWNLOADS_PATH,
        )
        store.APP_DIR = self._tmp.name
        store.CONFIG_PATH = os.path.join(self._tmp.name, "config.json")
        store.PLAYLISTS_PATH = os.path.join(self._tmp.name, "playlists.json")
        store.DOWNLOADS_PATH = os.path.join(self._tmp.name, "downloads.json")

    def tearDown(self):
        (
            store.APP_DIR,
            store.CONFIG_PATH,
            store.PLAYLISTS_PATH,
            store.DOWNLOADS_PATH,
        ) = self._old
        self._tmp.cleanup()

    def test_config_defaults_and_save(self):
        cfg = store.load_config()
        self.assertEqual(cfg["theme"], "dark")
        self.assertEqual(cfg["volume"], 80)
        self.assertEqual(cfg["cookies_mode"], "none")
        cfg["theme"] = "light"
        cfg["volume"] = 55
        cfg["cookies_mode"] = "file"
        cfg["cookies_file"] = "C:/tmp/cookies.txt"
        store.save_config(cfg)
        again = store.load_config()
        self.assertEqual(again["theme"], "light")
        self.assertEqual(again["volume"], 55)
        self.assertEqual(again["cookies_mode"], "file")
        self.assertEqual(again["cookies_file"], "C:/tmp/cookies.txt")

    def test_video_config_defaults_and_roundtrip(self):
        cfg = store.load_config()
        self.assertIs(cfg["video_mode"], False)
        self.assertEqual(cfg["video_quality"], "auto")
        cfg["video_mode"] = True
        cfg["video_quality"] = "720"
        store.save_config(cfg)
        again = store.load_config()
        self.assertIs(again["video_mode"], True)
        self.assertEqual(again["video_quality"], "720")
        # Una calidad desconocida vuelve a «auto».
        again["video_quality"] = "9999"
        store.save_config(again)
        self.assertEqual(store.load_config()["video_quality"], "auto")

    def test_playlists_crud_and_no_duplicates(self):
        playlists: list[dict] = []
        self.assertTrue(store.create_playlist(playlists, "Favoritas"))
        self.assertFalse(store.create_playlist(playlists, "favoritas"))
        song = {"id": "abc", "title": "Tema", "channel": "Canal", "duration": 10}
        self.assertTrue(store.add_song_to_playlist(playlists, "Favoritas", song))
        self.assertFalse(store.add_song_to_playlist(playlists, "Favoritas", song))
        self.assertEqual(len(playlists[0]["songs"]), 1)
        store.save_playlists(playlists)
        loaded = store.load_playlists()
        self.assertEqual(loaded[0]["name"], "Favoritas")
        self.assertEqual(loaded[0]["songs"][0]["id"], "abc")
        self.assertTrue(store.delete_playlist(loaded, "Favoritas"))
        self.assertEqual(loaded, [])

    def test_downloads_upsert(self):
        downloads: list[dict] = []
        self.assertTrue(store.upsert_download(downloads, {"id": "a", "title": "Uno"}))
        self.assertFalse(store.upsert_download(downloads, {"id": "a", "title": "Uno", "local_path": "x"}))
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]["local_path"], "x")
        store.save_downloads(downloads)
        self.assertEqual(store.load_downloads()[0]["id"], "a")


class BackendTests(unittest.TestCase):
    def test_friendly_error_messages(self):
        self.assertIn("anti-bot", friendly_error("ERROR: Sign in to confirm you're not a bot"))
        self.assertIn("cookies", friendly_error("Could not copy Chrome cookie database"))
        self.assertIn("cookies.txt", friendly_error("Failed to decrypt with DPAPI"))
        self.assertIn("disponible", friendly_error("ERROR: Video unavailable"))
        self.assertIn("privado", friendly_error("Private video"))
        self.assertIn("Tiempo de espera", friendly_error("Read timed out"))
        self.assertEqual(friendly_error("ERROR: algo raro"), "algo raro")

    def test_apply_cookies(self):
        opts = {}
        apply_cookies(opts, {"cookies_mode": "none"})
        self.assertEqual(opts, {})
        opts = {}
        apply_cookies(opts, {"cookies_mode": "edge"})
        self.assertEqual(opts["cookiesfrombrowser"], ("edge",))
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as fp:
            cookies_path = fp.name
            fp.write(b"# Netscape HTTP Cookie File\n")
        try:
            opts = {}
            apply_cookies(opts, {"cookies_mode": "file", "cookies_file": cookies_path})
            self.assertEqual(opts["cookiefile"], cookies_path)
        finally:
            os.remove(cookies_path)
        opts = {}
        apply_cookies(opts, {"cookies_mode": "file", "cookies_file": "no_existe.txt"})
        self.assertNotIn("cookiefile", opts)


class VlcTests(unittest.TestCase):
    def test_vlc_plays_local_wav(self):
        tmp = tempfile.mkdtemp()
        wav_path = os.path.join(tmp, "tone.wav")
        with wave.open(wav_path, "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            frames = b"".join(
                struct.pack("<h", int(600 * math.sin(2 * math.pi * 440 * i / 22050)))
                for i in range(22050)
            )
            w.writeframes(frames)
        try:
            player = VlcPlayer()
        except YtMusicError as exc:
            self.skipTest(f"VLC no disponible: {exc}")
        try:
            player.set_volume(0)
            player.play_file(wav_path)
            started = False
            t0 = time.time()
            while time.time() - t0 < 6:
                time.sleep(0.2)
                if player.is_playing() or player.get_length() > 0:
                    started = True
                    break
            self.assertTrue(started, "VLC no inició la reproducción del WAV")
        finally:
            player.release()
            try:
                os.remove(wav_path)
            except OSError:
                pass


class NewFeatureTests(unittest.TestCase):
    def test_config_new_keys(self):
        cfg = store.default_config()
        self.assertIn("shuffle", cfg)
        self.assertEqual(cfg["repeat"], "off")
        self.assertTrue(cfg["close_to_tray"])
        cfg2 = store.load_config()
        self.assertIn(cfg2["repeat"], ("off", "all", "one"))

    def test_queue_persistence(self):
        old = (store.APP_DIR, store.CONFIG_PATH, store.PLAYLISTS_PATH,
               store.DOWNLOADS_PATH, store.QUEUE_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.APP_DIR = tmp
            store.CONFIG_PATH = os.path.join(tmp, "config.json")
            store.PLAYLISTS_PATH = os.path.join(tmp, "playlists.json")
            store.DOWNLOADS_PATH = os.path.join(tmp, "downloads.json")
            store.QUEUE_PATH = os.path.join(tmp, "queue.json")
            try:
                songs = [{"id": "a", "title": "Uno"}, {"id": "b", "title": "Dos"}]
                store.save_queue(songs, 1)
                loaded, idx = store.load_queue()
                self.assertEqual([x["id"] for x in loaded], ["a", "b"])
                self.assertEqual(idx, 1)
                store.save_queue(songs, 99)
                self.assertEqual(store.load_queue()[1], 1)
                store.save_queue([], 0)
                self.assertEqual(store.load_queue(), ([], -1))
            finally:
                (store.APP_DIR, store.CONFIG_PATH, store.PLAYLISTS_PATH,
                 store.DOWNLOADS_PATH, store.QUEUE_PATH) = old

    def test_parse_youtube_url(self):
        casos = [
            ("https://www.youtube.com/watch?v=Cr8K88UcO0s", "Cr8K88UcO0s"),
            ("https://youtu.be/Cr8K88UcO0s?t=10", "Cr8K88UcO0s"),
            ("https://music.youtube.com/watch?v=Cr8K88UcO0s&list=RD1", "Cr8K88UcO0s"),
            ("https://www.youtube.com/shorts/Cr8K88UcO0s", "Cr8K88UcO0s"),
            ("https://www.youtube.com/watch?list=RD1&v=Cr8K88UcO0s", "Cr8K88UcO0s"),
        ]
        for url, vid in casos:
            self.assertEqual(parse_youtube_url(url), f"https://www.youtube.com/watch?v={vid}")
        self.assertEqual(parse_youtube_url("bad bunny"), "")
        self.assertEqual(parse_youtube_url("https://example.com/watch?v=Cr8K88UcO0s"), "")

    def test_ytdlp_version(self):
        self.assertNotEqual(ytdlp_version(), "no instalado")

    def test_shuffle_and_repeat_logic(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        def stub(repeat="off", shuffle=False, index=0, n=3):
            return SimpleNamespace(
                queue=[Song(id=str(i), title=f"T{i}") for i in range(n)],
                queue_index=index,
                repeat=repeat,
                shuffle=shuffle,
                _shuffle_used=set(),
            )

        # Normal: siguiente y fin de cola
        st = stub()
        self.assertEqual(MainWindow._next_index(st, auto=True), 1)
        st.queue_index = 2
        self.assertEqual(MainWindow._next_index(st, auto=True), -1)
        # Repetir toda la cola: vuelve al inicio
        st.repeat = "all"
        self.assertEqual(MainWindow._next_index(st, auto=True), 0)
        # Repetir una: al terminar repite la misma; manual pasa a la siguiente
        st = stub(repeat="one", index=1)
        self.assertEqual(MainWindow._next_index(st, auto=True), 1)
        self.assertEqual(MainWindow._next_index(st, auto=False), 2)
        # Aleatorio: nunca repite la actual y agota la cola
        st = stub(shuffle=True, repeat="off", index=0)
        seen = {0}
        for _ in range(2):
            nxt = MainWindow._next_index(st, auto=True)
            self.assertNotEqual(nxt, st.queue_index)
            self.assertNotIn(nxt, seen)
            seen.add(nxt)
            st.queue_index = nxt
        self.assertEqual(MainWindow._next_index(st, auto=True), -1)
        # Aleatorio + repetir todo: vuelve a elegir cuando se agota
        st.repeat = "all"
        self.assertIn(MainWindow._next_index(st, auto=True), (0, 1, 2))


class LyricsAndMp3Tests(unittest.TestCase):
    def test_clean_track_title(self):
        self.assertEqual(
            clean_track_title("Bad Bunny - Tití Me Pregunto (Official Video) | Un Verano Sin Ti"),
            "Bad Bunny - Tití Me Pregunto",
        )
        self.assertEqual(clean_track_title("Tema [Official Audio]"), "Tema")
        self.assertEqual(clean_track_title("Artista - Canción (Lyric Video)"), "Artista - Canción")

    def test_fetch_lyrics_plain_and_synced(self):
        from unittest import mock

        class Resp:
            def __init__(self, data):
                self._data = data
                self.status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return self._data

        data = [
            {"trackName": "Tema", "plainLyrics": "", "syncedLyrics": "[00:01.00] Hola\n[00:03.00] Mundo"},
        ]
        with mock.patch("ymusic_app.backend.requests.get", return_value=Resp(data)):
            self.assertEqual(fetch_lyrics("Artista - Tema", "Artista"), "Hola\nMundo")

        data = [{"trackName": "Tema", "plainLyrics": "Línea 1\nLínea 2", "syncedLyrics": None}]
        with mock.patch("ymusic_app.backend.requests.get", return_value=Resp(data)):
            self.assertEqual(fetch_lyrics("Tema", ""), "Línea 1\nLínea 2")

        with mock.patch("ymusic_app.backend.requests.get", return_value=Resp([])):
            with self.assertRaises(YtMusicError):
                fetch_lyrics("Tema", "")

    def test_ffmpeg_available(self):
        self.assertTrue(ffmpeg_location(), "ffmpeg no disponible")

    def test_download_format_default(self):
        cfg = store.default_config()
        self.assertIn(cfg["download_format"], ("mp3", "original"))
        self.assertEqual(store.load_config()["download_format"], cfg["download_format"])


class NewBatchTests(unittest.TestCase):
    def test_stream_quality_formats(self):
        from ymusic_app.backend import STREAM_FORMATS, stream_format_for

        self.assertEqual(stream_format_for({}), STREAM_FORMATS["normal"])
        self.assertIn("worstaudio", stream_format_for({"stream_quality": "low"}))
        self.assertIn("abr>=160", stream_format_for({"stream_quality": "high"}))
        self.assertEqual(stream_format_for({"stream_quality": "raro"}), STREAM_FORMATS["normal"])

    def test_media_command_handler(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        calls = []
        stub = SimpleNamespace(
            player=None,
            on_play_pause=lambda: calls.append("play"),
            on_next_track=lambda: calls.append("next"),
            on_prev_track=lambda: calls.append("prev"),
        )
        self.assertTrue(MainWindow._handle_media_command(stub, 14))
        self.assertTrue(MainWindow._handle_media_command(stub, 11))
        self.assertTrue(MainWindow._handle_media_command(stub, 12))
        self.assertTrue(MainWindow._handle_media_command(stub, 46))
        self.assertTrue(MainWindow._handle_media_command(stub, 47))
        self.assertFalse(MainWindow._handle_media_command(stub, 99))
        self.assertEqual(calls, ["play", "next", "prev"])

    def test_download_task_events(self):
        from ymusic_app.ui import DownloadTask

        task = DownloadTask(task_id=1, song=Song(id="a", title="A"))
        self.assertTrue(task.pause_event.is_set())
        self.assertFalse(task.cancel_event.is_set())
        task.pause_event.clear()
        task.cancel_event.set()
        self.assertFalse(task.pause_event.is_set())
        self.assertTrue(task.cancel_event.is_set())

    def test_startup_registry_toggle(self):
        from ymusic_app import startup

        if os.name != "nt":
            self.skipTest("solo Windows")
        before = startup.is_startup_enabled()
        try:
            self.assertTrue(startup.set_startup_enabled(True))
            self.assertTrue(startup.is_startup_enabled())
            self.assertIn("--minimized", startup.startup_command())
            self.assertTrue(startup.set_startup_enabled(False))
            self.assertFalse(startup.is_startup_enabled())
        finally:
            startup.set_startup_enabled(before)


class NewBatch2Tests(unittest.TestCase):
    def test_parse_lrc(self):
        lines = _parse_lrc("[00:01.50] Primera\n[00:03.00][00:05.00] Repetida\n[01:00.25] Final")
        self.assertEqual(lines[0], (1.5, "Primera"))
        self.assertEqual(lines[1], (3.0, "Repetida"))
        self.assertEqual(lines[2], (5.0, "Repetida"))
        self.assertEqual(lines[3], (60.25, "Final"))

    def test_fetch_lyrics_data_synced(self):
        from unittest import mock

        class Resp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return [
                    {
                        "plainLyrics": None,
                        "syncedLyrics": "[00:00.00] Uno\n[00:02.50] Dos",
                    }
                ]

        with mock.patch("ymusic_app.backend.requests.get", return_value=Resp()):
            data = fetch_lyrics_data("Artista - Tema", "Artista")
        self.assertEqual(len(data["synced"]), 2)
        self.assertEqual(data["synced"][1], (2.5, "Dos"))
        self.assertIn("Uno", data["plain"])

    def test_history_and_favorites_store(self):
        old = (store.APP_DIR, store.CONFIG_PATH, store.PLAYLISTS_PATH,
               store.DOWNLOADS_PATH, store.QUEUE_PATH, store.HISTORY_PATH,
               store.FAVORITES_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.APP_DIR = tmp
            store.CONFIG_PATH = os.path.join(tmp, "config.json")
            store.PLAYLISTS_PATH = os.path.join(tmp, "playlists.json")
            store.DOWNLOADS_PATH = os.path.join(tmp, "downloads.json")
            store.QUEUE_PATH = os.path.join(tmp, "queue.json")
            store.HISTORY_PATH = os.path.join(tmp, "history.json")
            store.FAVORITES_PATH = os.path.join(tmp, "favorites.json")
            try:
                history = []
                store.add_history(history, {"id": "a", "title": "A", "local_path": "x"})
                store.add_history(history, {"id": "b", "title": "B"})
                store.add_history(history, {"id": "a", "title": "A"})
                self.assertEqual([h["id"] for h in history], ["a", "b"])
                self.assertNotIn("local_path", history[0])
                store.save_history(history)
                self.assertEqual(len(store.load_history()), 2)

                favs = []
                self.assertTrue(store.toggle_favorite(favs, {"id": "x", "title": "X"}))
                self.assertFalse(store.toggle_favorite(favs, {"id": "x", "title": "X"}))
                self.assertTrue(store.toggle_favorite(favs, {"id": "y", "title": "Y"}))
                store.save_favorites(favs)
                self.assertEqual(store.load_favorites()[0]["id"], "y")
            finally:
                (store.APP_DIR, store.CONFIG_PATH, store.PLAYLISTS_PATH,
                 store.DOWNLOADS_PATH, store.QUEUE_PATH, store.HISTORY_PATH,
                 store.FAVORITES_PATH) = old

    def test_mp3_bitrate_config(self):
        cfg = store.default_config()
        self.assertEqual(cfg["mp3_bitrate"], "192")
        self.assertIn(store.load_config()["mp3_bitrate"], ("128", "192", "320"))

    def test_ensure_ffmpeg_uses_existing(self):
        existing = ffmpeg_location()
        if not existing:
            self.skipTest("ffmpeg no disponible en este entorno")
        self.assertEqual(ensure_ffmpeg(), existing)


class P1Tests(unittest.TestCase):
    def test_parse_playlist_url(self):
        from ymusic_app.backend import parse_youtube_playlist_url

        url = "https://www.youtube.com/playlist?list=PL1234567890abcdef"
        self.assertEqual(parse_youtube_playlist_url(url), url)
        self.assertIn(
            "list=RD1234567890abc",
            parse_youtube_playlist_url("https://www.youtube.com/watch?v=Cr8K88UcO0s&list=RD1234567890abc"),
        )
        self.assertEqual(parse_youtube_playlist_url("https://www.youtube.com/watch?v=Cr8K88UcO0s"), "")
        self.assertEqual(parse_youtube_playlist_url("bad bunny"), "")

    def test_sort_songs(self):
        from ymusic_app.backend import sort_songs

        songs = [
            Song(id="a", title="A", duration=200),
            Song(id="b", title="B", duration=0),
            Song(id="c", title="C", duration=50),
        ]
        self.assertEqual([s.id for s in sort_songs(songs, "duration")], ["c", "a", "b"])
        self.assertEqual([s.id for s in sort_songs(songs, "duration_desc")], ["a", "c", "b"])
        self.assertEqual([s.id for s in sort_songs(songs, "relevance")], ["a", "b", "c"])

    def test_cookie_configs_and_antibot(self):
        from unittest import mock
        from ymusic_app import backend

        with mock.patch.object(
            backend, "_browser_has_profile", side_effect=lambda b: b in ("edge", "chrome")
        ):
            cfgs = backend._cookie_configs(
                {"cookies_mode": "none", "cookies_autofallback": True}
            )
        self.assertEqual([c.get("cookies_mode", "none") for c in cfgs], ["none", "edge", "chrome"])
        self.assertEqual(
            len(backend._cookie_configs({"cookies_mode": "none", "cookies_autofallback": False})),
            1,
        )
        self.assertEqual(
            len(backend._cookie_configs({"cookies_mode": "file", "cookies_autofallback": True})),
            1,
        )
        self.assertTrue(backend._is_antibot_error(Exception("Sign in to confirm you're not a bot")))
        self.assertFalse(backend._is_antibot_error(Exception("Video unavailable")))

    def test_resolve_stream_cookie_fallback(self):
        from unittest import mock
        from ymusic_app import backend

        calls = []

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                calls.append(self.opts.get("cookiesfrombrowser"))
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                if len(calls) == 1:
                    raise Exception("Sign in to confirm you're not a bot")
                return {"url": "https://example/video", "http_headers": {}}

        song = Song(id="Cr8K88UcO0s", title="T")
        with mock.patch.object(backend, "_browser_has_profile", return_value=True), mock.patch.object(
            backend.yt_dlp, "YoutubeDL", FakeYDL
        ):
            url, headers = backend.resolve_stream(
                song, {"cookies_mode": "none", "cookies_autofallback": True}
            )
        self.assertEqual(url, "https://example/video")
        self.assertEqual(len(calls), 2)
        self.assertIsNone(calls[0])
        self.assertEqual(calls[1], ("edge",))

    def test_cache_index_and_prune(self):
        old = (store.APP_DIR, store.CACHE_INDEX_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.CACHE_INDEX_PATH = os.path.join(tmp, "cache.json")
            try:
                f1 = os.path.join(tmp, "a.m4a")
                f2 = os.path.join(tmp, "b.m4a")
                with open(f1, "wb") as fp:
                    fp.write(b"x" * 100)
                with open(f2, "wb") as fp:
                    fp.write(b"y" * 100)
                entries = []
                store.upsert_cache_entry(entries, {"id": "a", "file": f1, "size": 100, "ts": 1})
                store.upsert_cache_entry(entries, {"id": "b", "file": f2, "size": 100, "ts": 2})
                store.save_cache_index(entries)
                loaded = store.load_cache_index()
                self.assertEqual(len(loaded), 2)
                kept = store.prune_cache_index(loaded, 0)
                self.assertEqual(kept, [])
                self.assertFalse(os.path.isfile(f1) or os.path.isfile(f2))
            finally:
                store.APP_DIR, store.CACHE_INDEX_PATH = old

    def test_new_config_defaults(self):
        cfg = store.default_config()
        self.assertEqual(cfg["cache_limit_mb"], "500")
        self.assertFalse(cfg["cookies_autofallback"])

    def test_can_retry_stream(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        stub = SimpleNamespace(
            _stream_attempts=0, current=Song(id="x", title="X"), player=object()
        )
        self.assertTrue(MainWindow._can_retry_stream(stub, "Tiempo de espera agotado"))
        self.assertFalse(MainWindow._can_retry_stream(stub, "YouTube pide verificación anti-bot"))
        stub._stream_attempts = 1
        self.assertFalse(MainWindow._can_retry_stream(stub, ""))
        stub._stream_attempts = 0
        stub.current = Song(id="x", title="X", local_path="a.wav")
        self.assertFalse(MainWindow._can_retry_stream(stub, ""))


class P2Tests(unittest.TestCase):
    def test_filter_songs_hidden_and_duration(self):
        from ymusic_app.backend import filter_songs

        songs = [
            Song(id="a", title="A", duration=30),
            Song(id="b", title="B", duration=180),
            Song(id="c", title="C", duration=600),
            Song(id="d", title="D", duration=0),
        ]
        # Sin filtros: todo pasa
        self.assertEqual([s.id for s in filter_songs(songs)], ["a", "b", "c", "d"])
        # Ocultar ids
        self.assertEqual(
            [s.id for s in filter_songs(songs, hidden_ids={"b", "z"})], ["a", "c", "d"]
        )
        # Duración mínima: descarta también las de duración desconocida
        self.assertEqual([s.id for s in filter_songs(songs, min_duration=120)], ["b", "c"])
        # Rango min-max en segundos
        self.assertEqual(
            [s.id for s in filter_songs(songs, min_duration=60, max_duration=300)], ["b"]
        )
        # Combinado con ocultar
        self.assertEqual(
            [s.id for s in filter_songs(songs, hidden_ids=["b"], min_duration=60)], ["c"]
        )
        self.assertEqual(filter_songs([]), [])

    def test_config_filter_and_autoupdate_keys(self):
        old = (store.APP_DIR, store.CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.APP_DIR = tmp
            store.CONFIG_PATH = os.path.join(tmp, "config.json")
            try:
                cfg = store.load_config()
                self.assertFalse(cfg["search_hide_downloaded"])
                self.assertFalse(cfg["search_hide_favorites"])
                self.assertEqual(cfg["filter_min_duration"], 0)
                self.assertEqual(cfg["filter_max_duration"], 0)
                self.assertTrue(cfg["auto_update_ytdlp"])
                self.assertEqual(cfg["last_ytdlp_update"], 0.0)
                cfg["search_hide_downloaded"] = True
                cfg["filter_min_duration"] = 2
                cfg["filter_max_duration"] = 6
                cfg["auto_update_ytdlp"] = False
                cfg["last_ytdlp_update"] = 1700000000.0
                store.save_config(cfg)
                again = store.load_config()
                self.assertTrue(again["search_hide_downloaded"])
                self.assertEqual(again["filter_min_duration"], 2)
                self.assertEqual(again["filter_max_duration"], 6)
                self.assertFalse(again["auto_update_ytdlp"])
                self.assertEqual(again["last_ytdlp_update"], 1700000000.0)
                # Valores inválidos se normalizan
                raw = dict(cfg, filter_min_duration="abc", filter_max_duration=-5,
                           last_ytdlp_update="nope")
                store.save_config(raw)
                fixed = store.load_config()
                self.assertEqual(fixed["filter_min_duration"], 0)
                self.assertEqual(fixed["filter_max_duration"], 0)
                self.assertEqual(fixed["last_ytdlp_update"], 0.0)
            finally:
                store.APP_DIR, store.CONFIG_PATH = old

    def test_check_cookies_file(self):
        from ymusic_app.backend import check_cookies_file

        self.assertFalse(check_cookies_file("")[0])
        self.assertFalse(check_cookies_file("C:/no/existe/cookies.txt")[0])
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "vacio.txt")
            with open(bad, "w", encoding="utf-8") as fp:
                fp.write("esto no es una cookie\n")
            self.assertFalse(check_cookies_file(bad)[0])

            other = os.path.join(tmp, "otro.txt")
            with open(other, "w", encoding="utf-8") as fp:
                fp.write("# Netscape HTTP Cookie File\n")
                fp.write(".example.com\tTRUE\t/\tFALSE\t9999999999\tSID\tabc\n")
            ok, msg = check_cookies_file(other)
            self.assertFalse(ok)
            self.assertIn("youtube", msg)

            good = os.path.join(tmp, "cookies.txt")
            with open(good, "w", encoding="utf-8") as fp:
                fp.write("# Netscape HTTP Cookie File\n")
                fp.write(".youtube.com\tTRUE\t/\tTRUE\t9999999999\tSID\tabc\n")
                fp.write(".google.com\tTRUE\t/\tTRUE\t1\tOLD\txyz\n")
                fp.write(".youtube.com\tTRUE\t/\tFALSE\t9999999999\tPREF\tdef\n")
            ok, msg = check_cookies_file(good)
            self.assertTrue(ok, msg)
            self.assertIn("3 cookie(s)", msg)
            self.assertIn("3 de YouTube", msg)
            self.assertIn("1 caducadas", msg)

            no_header = os.path.join(tmp, "sin_cabecera.txt")
            with open(no_header, "w", encoding="utf-8") as fp:
                fp.write(".youtube.com\tTRUE\t/\tTRUE\t9999999999\tSID\tabc\n")
            ok, msg = check_cookies_file(no_header)
            self.assertTrue(ok)
            self.assertIn("cabecera", msg)

    def test_needs_ytdlp_update(self):
        from ymusic_app.backend import YTDLP_UPDATE_INTERVAL_DAYS, needs_ytdlp_update

        now = 1_700_000_000.0
        self.assertFalse(needs_ytdlp_update({"auto_update_ytdlp": False}, now))
        self.assertTrue(needs_ytdlp_update({}, now))
        self.assertTrue(needs_ytdlp_update({"auto_update_ytdlp": True, "last_ytdlp_update": 0}, now))
        recent = now - 3600
        self.assertFalse(
            needs_ytdlp_update({"last_ytdlp_update": recent}, now)
        )
        old_ts = now - (YTDLP_UPDATE_INTERVAL_DAYS * 86400 + 1)
        self.assertTrue(needs_ytdlp_update({"last_ytdlp_update": old_ts}, now))
        self.assertFalse(needs_ytdlp_update({"last_ytdlp_update": "raro"}, now + 1) is False)

    def test_sleep_timer_helpers(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow, sleep_remaining

        self.assertEqual(sleep_remaining(0), 0)
        self.assertEqual(sleep_remaining(1000, now=900), 100)
        self.assertEqual(sleep_remaining(900, now=1000), 0)

        statuses = []
        stub = SimpleNamespace(
            _sleep_mode="off",
            _sleep_deadline=0.0,
            btn_timer=SimpleNamespace(setText=lambda *a: None, setToolTip=lambda *a: None),
            _status=lambda msg: statuses.append(msg),
            _clear_sleep_timer=lambda msg="": statuses.append(msg),
            _stop_and_reset_player=lambda: statuses.append("reset"),
            _notify=lambda *a: None,
            _sleep_mode_after=None,
        )
        stub._update_sleep_tooltip = lambda remaining=None: None
        MainWindow._set_sleep_timer(stub, "time", 60)
        self.assertEqual(stub._sleep_mode, "time")
        self.assertGreater(stub._sleep_deadline, time.time())
        MainWindow._set_sleep_timer(stub, "track")
        self.assertEqual(stub._sleep_mode, "track")
        self.assertEqual(stub._sleep_deadline, 0.0)
        MainWindow._set_sleep_timer(stub, "queue")
        self.assertEqual(stub._sleep_mode, "queue")

    def test_lyrics_offset_shift(self):
        from types import SimpleNamespace
        from ymusic_app.dialogs import LyricsDialog

        calls = []
        stub = SimpleNamespace(
            _offset=0.0,
            _last_index=4,
            _sync_tool_state=lambda: calls.append("ui"),
            _sync_tick=lambda: calls.append("tick"),
        )
        LyricsDialog._shift_offset(stub, 0.5)
        self.assertEqual(stub._offset, 0.5)
        self.assertEqual(stub._last_index, -1)
        LyricsDialog._shift_offset(stub, -1.0)
        self.assertEqual(stub._offset, -0.5)
        LyricsDialog._reset_offset(stub)
        self.assertEqual(stub._offset, 0.0)
        self.assertEqual(calls, ["ui", "tick", "ui", "tick", "ui", "tick"])

    def test_lyrics_copy_and_manual_search_state(self):
        from types import SimpleNamespace
        from ymusic_app.dialogs import LyricsDialog

        statuses = []
        copied = []
        stub = SimpleNamespace(
            _plain="Linea 1\nLinea 2",
            _synced=[],
            lbl_status=SimpleNamespace(setText=lambda t: statuses.append(t)),
        )
        from unittest import mock

        with mock.patch("ymusic_app.dialogs.QApplication.clipboard") as clip:
            clip.return_value.setText = lambda t: copied.append(t)
            LyricsDialog._copy_lyrics(stub)
        self.assertEqual(copied, ["Linea 1\nLinea 2"])
        self.assertIn("portapapeles", statuses[-1])
        # No hay letra: avisa
        stub._plain = ""
        statuses.clear()
        LyricsDialog._copy_lyrics(stub)
        self.assertIn("No hay letra", statuses[-1])


class M3Tests(unittest.TestCase):
    def test_total_duration_text(self):
        from ymusic_app.models import total_duration_text

        self.assertEqual(total_duration_text([]), "—")
        self.assertEqual(total_duration_text([0, None, "x"]), "—")
        self.assertEqual(total_duration_text([60, 125]), "3:05")
        self.assertEqual(total_duration_text([3600, 62]), "1:01:02")

    def test_backup_export_and_restore(self):
        from ymusic_app import store as st

        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            dst = os.path.join(tmp, "dst")
            os.makedirs(src)
            with open(os.path.join(src, "playlists.json"), "w", encoding="utf-8") as fp:
                fp.write('[{"name": "Favoritas", "songs": []}]')
            with open(os.path.join(src, "favorites.json"), "w", encoding="utf-8") as fp:
                fp.write('[{"id": "a", "title": "A"}]')
            zip_path = os.path.join(tmp, "backup.zip")
            count = st.export_backup(zip_path, app_dir=src)
            self.assertEqual(count, 2)
            self.assertTrue(os.path.isfile(zip_path))

            restored = st.restore_backup(zip_path, app_dir=dst)
            self.assertEqual(restored, ["favorites.json", "playlists.json"])
            with open(os.path.join(dst, "playlists.json"), encoding="utf-8") as fp:
                self.assertIn("Favoritas", fp.read())

            # ZIP sin datos de la app
            bad = os.path.join(tmp, "bad.zip")
            import zipfile

            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("otro.txt", "hola")
            with self.assertRaises(ValueError):
                st.restore_backup(bad, app_dir=dst)

            # JSON corrupto dentro del ZIP
            corrupt = os.path.join(tmp, "corrupt.zip")
            with zipfile.ZipFile(corrupt, "w") as zf:
                zf.writestr("playlists.json", "{no es json")
            with self.assertRaises(ValueError):
                st.restore_backup(corrupt, app_dir=dst)

    def test_download_summary_text(self):
        from ymusic_app.ui import download_summary_text

        self.assertEqual(download_summary_text(0), "Sin descargas")
        self.assertEqual(download_summary_text(2), "2 descargada(s)")
        self.assertEqual(
            download_summary_text(3, errors=1, cancelled=2),
            "3 descargada(s), 1 con error, 2 cancelada(s)",
        )

    def test_volume_step_clamps(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        stub = SimpleNamespace()
        self.assertEqual(MainWindow.volume_step(stub, 80, 5), 85)
        self.assertEqual(MainWindow.volume_step(stub, 98, 5), 100)
        self.assertEqual(MainWindow.volume_step(stub, 3, -5), 0)
        self.assertEqual(MainWindow.volume_step(stub, 50, 0), 50)

    def test_highlight_current_in(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        class FakeFont:
            def __init__(self):
                self._bold = False

            def bold(self):
                return self._bold

            def setBold(self, value):
                self._bold = bool(value)

        class FakeItem:
            def __init__(self, song):
                self._song = song
                self._font = FakeFont()
                self.fg = "sin-cambios"

            def data(self, _role):
                return self._song

            def font(self):
                return self._font

            def setFont(self, font):
                self._font = font

            def setForeground(self, brush):
                self.fg = brush

        class FakeList:
            def __init__(self, items):
                self._items = items

            def count(self):
                return len(self._items)

            def item(self, i):
                return self._items[i]

        songs = [Song(id="a", title="A"), Song(id="b", title="B")]
        items = [FakeItem(s) for s in songs]
        stub = SimpleNamespace(
            current=songs[1], pal={"accent": "#22c55e"}, _highlight_current_in=None
        )
        widget = FakeList(items)
        MainWindow._highlight_current_in(stub, widget)
        self.assertFalse(items[0].font().bold())
        self.assertTrue(items[1].font().bold())
        self.assertNotEqual(items[0].fg, items[1].fg)
        # Sin canción actual, todo vuelve al estilo normal
        stub.current = None
        MainWindow._highlight_current_in(stub, widget)
        self.assertFalse(items[1].font().bold())

    def test_downloads_finished_notifies_once(self):
        from types import SimpleNamespace
        from ymusic_app.ui import DownloadTask, MainWindow

        notes = []
        statuses = []
        tasks = [
            DownloadTask(task_id=1, song=Song(id="a", title="A")),
            DownloadTask(task_id=2, song=Song(id="b", title="B")),
        ]
        tasks[0].status = "done"
        tasks[1].status = "error"
        stub = SimpleNamespace(
            _dl_active={},
            dl_tasks=tasks,
            _dl_summary_reported=None,
            _status=lambda m: statuses.append(m),
            _notify=lambda t, m: notes.append((t, m)),
        )
        MainWindow._check_downloads_finished(stub)
        self.assertEqual(len(notes), 1)
        self.assertIn("error", notes[0][1])
        MainWindow._check_downloads_finished(stub)
        self.assertEqual(len(notes), 1)  # no repite el aviso
        # Si queda algo en cola, no avisa
        notes.clear()
        stub._dl_summary_reported = None
        tasks.append(DownloadTask(task_id=3, song=Song(id="c", title="C")))
        MainWindow._check_downloads_finished(stub)
        self.assertEqual(notes, [])


class M4Tests(unittest.TestCase):
    def test_push_search_history(self):
        from ymusic_app.store import push_search_history

        self.assertEqual(push_search_history([], "bad bunny"), ["bad bunny"])
        h = push_search_history(["bad bunny"], "queen")
        self.assertEqual(h, ["queen", "bad bunny"])
        # repetir una búsqueda la sube al principio sin duplicarla (sin distinguir mayúsculas)
        h = push_search_history(["queen", "bad bunny"], "BAD BUNNY")
        self.assertEqual(h, ["BAD BUNNY", "queen"])
        # vacío no cambia nada
        self.assertEqual(push_search_history(["a"], "  "), ["a"])
        # límite
        many = push_search_history([f"q{i}" for i in range(30)], "nueva")
        self.assertEqual(len(many), 20)
        self.assertEqual(many[0], "nueva")

    def test_config_eq_and_concurrency_keys(self):
        old = (store.APP_DIR, store.CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.APP_DIR = tmp
            store.CONFIG_PATH = os.path.join(tmp, "config.json")
            try:
                cfg = store.load_config()
                self.assertEqual(cfg["equalizer_preset"], "off")
                self.assertEqual(cfg["equalizer_bands"], [])
                self.assertEqual(cfg["max_concurrent_downloads"], 1)
                self.assertEqual(cfg["search_history"], [])
                cfg["equalizer_preset"] = "custom"
                cfg["equalizer_bands"] = [3, 99, -99]
                cfg["max_concurrent_downloads"] = 9
                cfg["search_history"] = ["a", "b", " "]
                store.save_config(cfg)
                again = store.load_config()
                self.assertEqual(again["equalizer_preset"], "custom")
                self.assertEqual(again["equalizer_bands"], [3.0, 20.0, -20.0])
                self.assertEqual(again["max_concurrent_downloads"], 3)
                self.assertEqual(again["search_history"], ["a", "b"])
                store.save_config(dict(cfg, max_concurrent_downloads="x", search_history="nada"))
                fixed = store.load_config()
                self.assertEqual(fixed["max_concurrent_downloads"], 1)
                self.assertEqual(fixed["search_history"], [])
            finally:
                store.APP_DIR, store.CONFIG_PATH = old

    def test_equalizer_presets_and_bands(self):
        from ymusic_app.backend import eq_preset_bands, eq_preset_index, eq_preset_names

        names = eq_preset_names()
        if not names:
            self.skipTest("VLC no disponible para el ecualizador")
        self.assertIn("Flat", names)
        self.assertGreaterEqual(eq_preset_index("rock"), 0)
        self.assertEqual(eq_preset_index("no existe"), -1)
        self.assertEqual(eq_preset_index(""), -1)
        bands = eq_preset_bands("Rock")
        self.assertEqual(len(bands), 10)
        self.assertTrue(any(abs(b) > 0.1 for b in bands))
        self.assertEqual(eq_preset_bands("no existe"), [])

    def test_vlc_set_equalizer(self):
        try:
            player = VlcPlayer()
        except YtMusicError as exc:
            self.skipTest(f"VLC no disponible: {exc}")
        try:
            self.assertTrue(player.set_equalizer("off"))
            if not player.set_equalizer("Rock"):
                self.skipTest("el VLC instalado no acepta ecualizador")
            self.assertTrue(player.set_equalizer("custom", [2, 2, 1, 0, 0, 0, 1, 2, 3, 4]))
            self.assertTrue(player.set_equalizer("off"))
            self.assertTrue(player.set_equalizer("custom", [0] * 10))
            self.assertFalse(player.set_equalizer("preset inexistente"))
        finally:
            player.release()

    def test_read_local_audio_and_scan(self):
        from ymusic_app.backend import read_local_audio, scan_audio_files

        with tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "Mi Cancion.wav")
            with wave.open(wav, "w") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(b"\x00\x00" * 8000)
            entry = read_local_audio(wav)
            self.assertIsNotNone(entry)
            self.assertEqual(entry["title"], "Mi Cancion")
            self.assertEqual(entry["local_path"], wav)
            self.assertTrue(entry["id"].startswith("local:"))
            self.assertEqual(entry["duration"], 1)
            texto = os.path.join(tmp, "notas.txt")
            with open(texto, "w", encoding="utf-8") as fp:
                fp.write("hola")
            self.assertIsNone(read_local_audio(texto))
            self.assertIsNone(read_local_audio(os.path.join(tmp, "no_existe.mp3")))
            found = scan_audio_files(tmp)
            self.assertEqual(found, [wav])
            self.assertEqual(scan_audio_files(os.path.join(tmp, "nada")), [])

    def test_local_library_store(self):
        old = (store.APP_DIR, store.LOCAL_LIBRARY_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            store.APP_DIR = tmp
            store.LOCAL_LIBRARY_PATH = os.path.join(tmp, "local.json")
            try:
                tracks: list[dict] = []
                t1 = {"id": "local:a", "title": "A", "local_path": os.path.join(tmp, "a.mp3")}
                self.assertTrue(store.add_local_track(tracks, t1))
                self.assertFalse(store.add_local_track(tracks, t1))
                # misma ruta con otro id: sigue siendo duplicada
                self.assertFalse(store.add_local_track(tracks, {**t1, "id": "local:b"}))
                self.assertTrue(
                    store.add_local_track(
                        tracks,
                        {"id": "local:b", "title": "B", "local_path": os.path.join(tmp, "b.mp3")},
                    )
                )
                store.save_local_library(tracks)
                loaded = store.load_local_library()
                self.assertEqual(len(loaded), 2)
                self.assertFalse(store.add_local_track(tracks, {"title": "sin ruta"}))
            finally:
                store.APP_DIR, store.LOCAL_LIBRARY_PATH = old

    def test_songs_mime_roundtrip(self):
        from ymusic_app.ui import songs_from_mime, songs_to_mime

        songs = [
            Song(id="a", title="A", channel="C", duration=10),
            Song(id="b", title="B"),
            Song(id="a", title="A repetida"),
        ]
        mime = songs_to_mime(songs)
        back = songs_from_mime(mime)
        self.assertEqual([s.id for s in back], ["a", "b"])
        self.assertEqual(back[0].title, "A")
        self.assertEqual(songs_from_mime(None), [])
        from PySide6.QtCore import QMimeData

        self.assertEqual(songs_from_mime(QMimeData()), [])

    def test_max_concurrent_downloads_clamped(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        for value, expected in ((0, 1), (1, 1), (2, 2), (3, 3), (7, 3), ("x", 1), (None, 1)):
            stub = SimpleNamespace(cfg={"max_concurrent_downloads": value})
            self.assertEqual(MainWindow._max_concurrent_downloads(stub), expected)

    def test_selected_songs_in(self):
        from types import SimpleNamespace
        from ymusic_app.ui import MainWindow

        class Item:
            def __init__(self, song):
                self._song = song

            def data(self, _role):
                return self._song

        class List:
            def __init__(self, items):
                self._items = items

            def selectedItems(self):
                return [self._items[1], self._items[0]]

            def row(self, item):
                return self._items.index(item)

        items = [Item(Song(id="a", title="A")), Item(Song(id="b", title="B")), Item(None)]
        stub = SimpleNamespace()
        got = MainWindow._selected_songs_in(stub, List(items))
        self.assertEqual([s.id for s in got], ["a", "b"])


class PartialDownloadTests(unittest.TestCase):
    """M17: conservar el .part para reanudar descargas canceladas."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _touch(self, name, size=0):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fp:
            fp.write(b"0" * size)
        return path

    def test_partial_file_and_size(self):
        self.assertFalse(partial_file_for("abc", self.dir))
        self._touch("Tema [abc].mp3.part", 2 * 1024 * 1024)
        path = partial_file_for("abc", self.dir)
        self.assertTrue(path.endswith(".part"))
        self.assertAlmostEqual(partial_size_mb("abc", self.dir), 2.0, places=1)

    def test_keep_partial_preserves_part_but_removes_thumb(self):
        self._touch("Tema [abc].mp3.part", 10)
        self._touch("Tema [abc].jpg", 10)
        _cleanup_partial("abc", self.dir, keep_partial=True)
        names = os.listdir(self.dir)
        self.assertIn("Tema [abc].mp3.part", names)
        self.assertNotIn("Tema [abc].jpg", names)

    def test_discard_partial_removes_everything(self):
        self._touch("Tema [xyz].mp3.part", 10)
        self.assertTrue(discard_partial("xyz", self.dir))
        self.assertEqual(os.listdir(self.dir), [])
        self.assertFalse(discard_partial("xyz", self.dir))

    def test_prune_partial_files_by_age(self):
        old = self._touch("Viejo [aaa].mp3.part", 5)
        new = self._touch("Nuevo [bbb].mp3.part", 5)
        os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))
        removed = prune_partial_files(self.dir, 7)
        self.assertEqual(removed, 1)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))

    def test_download_audio_keeps_partial_by_default(self):
        import inspect

        sig = inspect.signature(download_audio)
        self.assertIn("keep_partial", sig.parameters)
        self.assertTrue(sig.parameters["keep_partial"].default)


class AppUpdateTests(unittest.TestCase):
    """M22: comparación de versiones y consulta de la última release."""

    def test_parse_version(self):
        self.assertEqual(parse_version("v0.8.0"), (0, 8, 0))
        self.assertEqual(parse_version("1.2"), (1, 2, 0))
        self.assertEqual(parse_version(""), (0, 0, 0))

    def test_is_newer_version(self):
        self.assertTrue(is_newer_version("0.8.0", "0.7.0"))
        self.assertTrue(is_newer_version("0.10.0", "0.9.9"))
        self.assertFalse(is_newer_version("0.7.0", "0.7.0"))
        self.assertFalse(is_newer_version("0.6.9", "0.7.0"))

    def test_check_app_update_reads_release(self):
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "tag_name": "v9.9.9",
                    "html_url": "https://github.com/x/y/releases/tag/v9.9.9",
                    "body": "notas",
                    "assets": [
                        {"name": "leeme.txt", "browser_download_url": "http://a/txt"},
                        {"name": "YMusicDesktop-Setup-9.9.9.exe",
                         "browser_download_url": "http://a/setup.exe"},
                    ],
                }

        original = backend.requests.get
        backend.requests.get = lambda *a, **k: Resp()
        try:
            info = check_app_update()
        finally:
            backend.requests.get = original
        self.assertTrue(info["ok"])
        self.assertEqual(info["version"], "9.9.9")
        self.assertTrue(info["available"])
        self.assertEqual(info["url"], "http://a/setup.exe")

    def test_check_app_update_handles_404(self):
        class Resp:
            status_code = 404

        original = backend.requests.get
        backend.requests.get = lambda *a, **k: Resp()
        try:
            info = check_app_update()
        finally:
            backend.requests.get = original
        self.assertFalse(info["ok"])
        self.assertIn("versión publicada", info["error"])

    @staticmethod
    def _fake_download(missing_cancel=False):
        class Resp:
            headers = {"Content-Length": "10"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size=65536):
                return iter([b"aaaaa", b"bbbbb"])

        return lambda *a, **k: Resp()

    def test_download_update_reports_progress(self):
        original = backend.requests.get
        backend.requests.get = self._fake_download()
        seen = []
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dest = os.path.join(tmp, "setup.exe")
                path = download_update("http://a/setup.exe", dest, lambda p: seen.append(p))
                self.assertEqual(path, dest)
                with open(dest, "rb") as fp:
                    self.assertEqual(fp.read(), b"aaaaabbbbb")
        finally:
            backend.requests.get = original
        self.assertEqual(seen, [50, 99, 100])

    def test_download_update_cancel_removes_partial_file(self):
        original = backend.requests.get
        backend.requests.get = self._fake_download()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dest = os.path.join(tmp, "setup.exe")
                checks = []

                def cancel_cb():
                    checks.append(1)
                    return len(checks) >= 2

                with self.assertRaises(DownloadCancelled):
                    download_update("http://a/setup.exe", dest, cancel_cb=cancel_cb)
                self.assertFalse(os.path.exists(dest))
                self.assertGreaterEqual(len(checks), 2)
        finally:
            backend.requests.get = original

    def test_download_update_cancel_before_first_chunk(self):
        original = backend.requests.get
        backend.requests.get = self._fake_download()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dest = os.path.join(tmp, "setup.exe")
                with self.assertRaises(DownloadCancelled):
                    download_update("http://a/setup.exe", dest, cancel_cb=lambda: True)
                self.assertFalse(os.path.exists(dest))
        finally:
            backend.requests.get = original


class ThemeCustomizationTests(unittest.TestCase):
    """M24: color de acento y tamaño de fuente configurables."""

    def test_default_palette_unchanged(self):
        self.assertEqual(palette("dark")["accent"], "#ff3b30")

    def test_custom_accent_derives_tokens(self):
        tokens = palette("dark", "#00aaff")
        self.assertEqual(tokens["accent"], "#00aaff")
        self.assertNotEqual(tokens["accent_hover"], "#00aaff")
        self.assertEqual(tokens["accent_text"], "#ffffff")
        self.assertTrue(tokens["selection"].startswith("#"))

    def test_invalid_accent_falls_back_to_theme(self):
        self.assertEqual(palette("dark", "no-es-color")["accent"], "#ff3b30")

    def test_light_accent_gets_dark_text(self):
        self.assertEqual(palette("dark", "#ffff00")["accent_text"], "#101010")

    def test_qss_scales_font(self):
        self.assertIn("font-size: 10pt", build_qss("dark"))
        big = build_qss("dark", "", 20)
        self.assertIn("font-size: 20pt", big)
        self.assertIn("font-size: 28pt", big)  # 14pt del titulo * 2

    def test_qss_includes_custom_accent(self):
        self.assertIn("#00aaff", build_qss("dark", "#00aaff", 10))

    def test_qss_styles_video_host(self):
        self.assertIn("QFrame#videoHost", build_qss("dark"))


class VideoModeTests(unittest.TestCase):
    """Modo vídeo: formato progresivo y utilidades del reproductor."""

    def test_video_format_prefers_progressive(self):
        from ymusic_app.backend import video_format_for

        fmt = video_format_for({}, 0)
        self.assertIn("vcodec!=none", fmt)
        self.assertIn("acodec!=none", fmt)
        self.assertNotIn("+", fmt)  # nada de mezclar vídeo+audio con ffmpeg

    def test_video_format_respects_height(self):
        from ymusic_app.backend import video_format_for

        self.assertIn("height<=?480", video_format_for({}, 480))
        self.assertIn("height<=?720", video_format_for({}, "720"))
        self.assertEqual(video_format_for({}, -5)[:4], "best")

    def test_video_qualities_list(self):
        from ymusic_app.backend import VIDEO_QUALITIES

        keys = [k for k, _ in VIDEO_QUALITIES]
        self.assertEqual(keys, ["auto", "360", "480", "720"])

    def test_vlc_video_flag_and_output(self):
        player = VlcPlayer()
        try:
            player.set_video(True)
            self.assertTrue(player.video)
            player.set_video_output(0)
            player.set_video(False)
            self.assertFalse(player.video)
        finally:
            player.release()

    def test_stream_input_options_audio_and_video(self):
        from ymusic_app.backend import stream_input_options

        self.assertEqual(stream_input_options(False), [":no-video"])
        self.assertEqual(stream_input_options(True), [])
        self.assertEqual(stream_input_options(False, 45000), [":no-video", ":start-time=45.000"])
        self.assertEqual(stream_input_options(True, 1500), [":start-time=1.500"])
        self.assertEqual(stream_input_options(True, "no-es-numero"), [])

    def test_vlc_applies_input_options_to_media(self):
        class FakeMedia:
            def __init__(self):
                self.options = []

            def add_option(self, option):
                self.options.append(option)

        player = VlcPlayer()
        try:
            audio = FakeMedia()
            player._add_input_options(audio, False, 0)
            self.assertEqual(audio.options, [":no-video"])
            video = FakeMedia()
            player._add_input_options(video, True, 4200)
            self.assertEqual(video.options, [":start-time=4.200"])
        finally:
            player.release()

    def test_resolve_stream_video_asks_for_progressive_format(self):
        from unittest import mock
        from ymusic_app import backend

        seen = []

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                seen.append(self.opts)
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                return {"url": "https://example/video", "http_headers": {"User-Agent": "UA"}}

        song = Song(id="Cr8K88UcO0s", title="T")
        with mock.patch.object(backend, "_browser_has_profile", return_value=True), mock.patch.object(
            backend.yt_dlp, "YoutubeDL", FakeYDL
        ):
            url, headers = backend.resolve_stream(
                song, {"cookies_mode": "none"}, video=True, video_height=480
            )
        self.assertEqual(url, "https://example/video")
        self.assertEqual(headers.get("User-Agent"), "UA")
        self.assertIn("height<=?480", seen[0]["format"])
        self.assertIn("vcodec!=none", seen[0]["format"])
        self.assertIn("acodec!=none", seen[0]["format"])


if __name__ == "__main__":
    unittest.main()
