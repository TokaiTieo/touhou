# -*- mode: python ; coding: utf-8 -*-
"""Fast-boot PyInstaller onedir specification (E-P1-1).

Produces dist/touhou/touhou.exe alongside unpacked assets for 2-3s cold start
without temporary %TEMP%/_MEI* extraction overhead.
"""
import runpy
from pathlib import Path

build_info = runpy.run_path(str(Path(SPECPATH) / 'build_identity.py'))['write_build_identity'](SPECPATH)


a = Analysis(
    [str(Path(SPECPATH) / 'backend' / 'api.py')],
    pathex=[],
    binaries=[],
    datas=[
        (build_info, '.'),
        ('version.json', '.'),
        ('index.html', '.'),
        ('js', 'js'),
        ('css', 'css'),
        ('static', 'static'),
        ('avatars', 'avatars'),
        (str(Path(SPECPATH) / 'release' / 'build_worlds_clean'), 'worlds'),
        ('prompts', 'prompts'),
        ('content_schemas', 'content_schemas'),
    ],
    hiddenimports=[
        'webview',
        'aiosqlite',
        'langgraph.func',
        'langgraph.types',
        'langgraph.checkpoint.sqlite',
        'langgraph.checkpoint.sqlite.aio',
        'sqlite_vec',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'Flask', 'PIL', 'fitz', 'matplotlib', 'numpy', 'pandas',
        'pypdf', 'scipy', 'sklearn', 'tkinter',
        'pytest', '_pytest', 'IPython', 'jupyter', 'notebook',
        'mypy', 'ruff'
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='touhou',
    icon=str(Path(SPECPATH) / 'static' / 'touhou.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='touhou',
)
