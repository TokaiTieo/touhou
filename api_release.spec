# -*- mode: python ; coding: utf-8 -*-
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
    a.binaries,
    a.datas,
    [],
    name='touhou',
    icon=str(Path(SPECPATH) / 'static' / 'touhou.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
