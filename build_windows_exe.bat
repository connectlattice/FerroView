@echo off
rem Makes one FerroView.exe that runs on PCs without Python. Run run_windows.bat once before this.
cd /d "%~dp0"
if not exist .venv\installed.txt (
  echo Start run_windows.bat once first, then run this again.
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install pyinstaller || .venv\Scripts\python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller || goto failed
.venv\Scripts\python -m PyInstaller --noconfirm --onefile --windowed --name FerroView --exclude-module tkinter --collect-data pptx --icon ferroview.ico --add-data "ferroview.ico;." --add-data "README.md;." --add-data "demo;demo" app.py || goto failed
echo.
echo Done: dist\FerroView.exe
pause
exit /b
:failed
echo The build did not finish. See the messages above.
pause
exit /b 1
