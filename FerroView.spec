# PyInstaller recipe. Use: python -m PyInstaller --noconfirm --clean FerroView.spec
# Makes dist/FerroView.exe (one portable file) and dist/FerroView_app (a folder for the installer; starts faster).
import sys

from PyInstaller.utils.hooks import collect_data_files

data = [(f, ".") for f in ("ferroview.ico", "GUIDE.md", "GUIDE_zh.md", "languages.csv", "FerroView_Manual.pdf", "LICENSE", "THIRD_PARTY_NOTICES.txt")]
a = Analysis(["app.py"], datas=data + collect_data_files("pptx"),
             hiddenimports=["matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg", *(["originpro", "OriginExt"] if sys.platform == "win32" else [])],   # loaded by name
             excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick"])
pyz = PYZ(a.pure)
look = dict(name="FerroView", icon="ferroview.ico", console=False, upx=False)
portable = EXE(pyz, a.scripts, a.binaries, a.datas, **look)
app = EXE(pyz, a.scripts, exclude_binaries=True, **look)
folder = COLLECT(app, a.binaries, a.datas, name="FerroView_app", upx=False)
