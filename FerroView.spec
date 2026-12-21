# PyInstaller recipe. Use: python -m PyInstaller --noconfirm --clean FerroView.spec
from PyInstaller.utils.hooks import collect_data_files

data = [(f, ".") for f in ("ferroview.ico", "GUIDE.md", "LICENSE", "THIRD_PARTY_NOTICES.txt")]
a = Analysis(["app.py"], datas=data + [("demo", "demo")] + collect_data_files("pptx"),
             hiddenimports=["matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg"],   # loaded by name
             excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="FerroView", icon="ferroview.ico", console=False, upx=False)
