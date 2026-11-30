# -*- mode: python ; coding: utf-8 -*-
# Сборка: build.bat (или: pyinstaller --noconfirm --clean DnD.spec)
a = Analysis(
    ['app.py'],
    pathex=[],
    datas=[('web', 'web'), ('tools', 'tools'), ('СТИЛЬ_МАСТЕРА.md', '.')],
    hiddenimports=['pystray._win32', 'PIL.Image', 'PIL.ImageDraw', 'pypdf'],
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'tkinter', 'gi', 'matplotlib', 'numpy'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='DnD', console=False,
          upx=False, icon=None)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name='DnD')
