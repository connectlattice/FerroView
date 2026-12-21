@echo off
rem Makes one FerroView.exe that runs on PCs without Python. Run run_windows.bat once before this.
cd /d "%~dp0"
if not exist .venv\installed.txt (
  echo Start run_windows.bat once first, then run this again.
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install pyinstaller || .venv\Scripts\python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller || goto failed
.venv\Scripts\python tools\third_party_notices.py || goto failed
.venv\Scripts\python -m PyInstaller --noconfirm --clean FerroView.spec || goto failed
start /wait dist\FerroView.exe --selftest
if errorlevel 1 (
  if exist ferroview_selftest.log type ferroview_selftest.log
  goto failed
)
echo.
echo Done and tested: dist\FerroView.exe
pause
exit /b
:failed
echo The build did not finish. See the messages above.
pause
exit /b 1
