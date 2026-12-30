# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = ['vlc']
tmp_ret = collect_all('yt_dlp')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('mutagen')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# La app solo usa QtCore, QtGui y QtWidgets: se dejan fuera el resto de modulos
# de Qt (Quick, Qml, Pdf, OpenGL, VirtualKeyboard, Network, Svg...), el render
# por software de OpenGL (~20 MB) y las traducciones que no sean espanol/ingles.
DROP_BINARY_PREFIXES = (
    'PySide6\\Qt6Quick', 'PySide6\\Qt6Qml', 'PySide6\\Qt6Pdf', 'PySide6\\Qt6OpenGL',
    'PySide6\\Qt6VirtualKeyboard', 'PySide6\\Qt6Network', 'PySide6\\Qt6Svg',
    'PySide6\\Qt6Designer', 'PySide6\\Qt6Test', 'PySide6\\Qt6Sql', 'PySide6\\Qt6PrintSupport',
    'PySide6\\opengl32sw', 'PySide6\\Qt6DBus', 'PySide6\\Qt6Xml',
    'PySide6\\plugins\\imageformats\\qsvg', 'PySide6\\plugins\\imageformats\\qpdf',
    'PySide6\\plugins\\imageformats\\qicns', 'PySide6\\plugins\\imageformats\\qtga',
    'PySide6\\plugins\\imageformats\\qwbmp',
    'PySide6\\plugins\\styles\\qwindowsvistastyle',  # se usa el estilo Fusion
    'PySide6\\plugins\\platforminputcontexts',
    'PySide6\\plugins\\networkinformation',
    'PySide6\\plugins\\tls',
    'PySide6\\plugins\\generic',
)
KEEP_TRANSLATIONS = ('qtbase_es.qm', 'qtbase_en.qm', 'qt_es.qm', 'qt_en.qm')


def _keep(entry) -> bool:
    name = str(entry[0])
    if name.startswith('PySide6\\translations'):
        return any(name.endswith(t) for t in KEEP_TRANSLATIONS)
    if name.startswith('PySide6\\qml'):
        return False
    return not name.startswith(DROP_BINARY_PREFIXES)


a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['imageio_ffmpeg', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
              'PySide6.QtWebEngineQuick', 'PySide6.QtQuick', 'PySide6.QtQml',
              'PySide6.QtPdf', 'PySide6.QtOpenGL', 'PySide6.QtNetwork', 'PySide6.QtSvg',
              'PySide6.QtMultimedia', 'PySide6.QtSql', 'PySide6.QtTest',
              'PySide6.QtPrintSupport', 'PySide6.QtVirtualKeyboard', 'PySide6.QtXml'],
    noarchive=False,
    optimize=0,
)
a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='YMusicDesktop',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/ymusic.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='YMusicDesktop',
)
