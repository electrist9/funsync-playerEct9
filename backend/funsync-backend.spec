# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for FunSync backend

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# yt-dlp loads its hundreds of site extractors LAZILY via importlib, so they're
# invisible to PyInstaller's static analysis. collect_submodules pulls the whole
# package (incl. yt_dlp.extractor.*) into the frozen build — without this the
# remote-video resolve would ImportError in production. See SCOPE-remote-video-url.
_ytdlp_submodules = collect_submodules('yt_dlp')

# mediapipe (life-size slideshow face/pose detection) loads its native core
# via ctypes: mediapipe/tasks/python/core/mediapipe_c_bindings.py resolves
# importlib.resources.files('mediapipe.tasks.c') / 'libmediapipe.dll'.
# That DLL is package DATA, so PyInstaller's static analysis (which only
# traced mediapipe's pure-Python side into the PYZ, plus its cv2/matplotlib
# deps) would leave the frozen build without it — FaceLandmarker would
# degrade to available:false in the packaged app. Collect it explicitly.
_mp_data = collect_data_files('mediapipe', includes=['tasks/c/*.dll'])

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # Bundle the web remote SPA alongside the backend exe so the StaticFiles
    # mount at /remote/ works in the packaged app. `sys._MEIPASS` resolution
    # in main.py picks this up automatically at runtime.
    #
    # Also bundle renderer/locales/ as <_MEIPASS>/locales/ so the web-remote
    # i18n module can fetch /locales/<lang>.json. Source is two dirs up
    # from this spec (../renderer/locales) since we run PyInstaller from
    # backend/.
    datas=[
        ('web-remote', 'web-remote'),
        ('vr-remote', 'vr-remote'),
        ('../renderer/js/slideshow-timing.js', 'shared-js'),
        ('../renderer/js/slideshow-color.js', 'shared-js'),
        ('../renderer/locales', 'locales'),
    ] + _mp_data,
    hiddenimports=[
        'uvicorn.logging',
        'uvicorn.loops',
        'uvicorn.loops.auto',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.protocols.websockets.websockets_impl',  # loaded only when a WS connects
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
        'websockets',
        'websockets.legacy',
        'websockets.legacy.server',
    ] + _ytdlp_submodules,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # numpy (funscript generation engines) ships its own PyInstaller hook, so
    # nothing extra is needed to bundle it — the engines import it lazily
    # inside their worker thread, which keeps it out of backend startup and
    # /health. These two subpackages are build-time tooling that numpy never
    # imports at runtime; dropping them claws back a few MB of the ~30-40 MB
    # numpy adds to the bundle. numpy.testing is deliberately NOT excluded:
    # parts of numpy import it lazily, and a missing-module crash at runtime
    # is worse than the size.
    excludes=[
        'numpy.distutils',
        'numpy.f2py',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

# onedir (folder) build, NOT onefile. Reasons:
# - onefile self-extracts the whole bundle to a fresh %TEMP%\_MEIxxxx on
#   EVERY launch — slow start, and that extract-and-run shape is exactly
#   what Defender's ML model flags (the Program:Win32/Wacapew.A!ml false
#   positives we already fight via UPX-off);
# - the Windows portable distribution is a plain zip of this folder, so
#   the onedir layout IS the portable layout — one packaging mode, no
#   self-extracting `portable` target unpacking to a per-build UUID temp
#   dir (two instances sharing a pinned unpackDirName corrupt each other
#   — SCOPE-portable-install.md §7);
# - PyInstaller 6.x onedir puts everything except the exe in `_internal/`
#   next to it, and `sys._MEIPASS` points there — main.py's datas lookups
#   (web-remote, locales) work unchanged.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='funsync-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX compression OFF. Windows Defender's ML model
    # (Program:Win32/Wacapew.A!ml) treats UPX-compressed PyInstaller
    # binaries as suspicious — UPX is a hallmark of obfuscated malware
    # in the training data. Turning it off costs ~30MB of binary size
    # but eliminates the most common false-positive vector. Reported
    # via community board 2026-05-21. Code-signing is the actual fix;
    # this is the no-cost mitigation while we wait on that.
    upx=False,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# The binaries/datas onefile used to embed in the exe now collect into the
# folder beside it: backend-dist/funsync-backend/{funsync-backend.exe,_internal/}.
# electron-builder copies this folder's CONTENTS to resources/backend/, so
# python-bridge's `resources/backend/funsync-backend.exe` path is unchanged,
# and ffmpeg.exe/ffprobe.exe land in the same folder via extraResources —
# which is what services/ffmpeg.py's `_find_binary` frozen branch
# (dirname(sys.executable)) resolves against.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='funsync-backend',
)
