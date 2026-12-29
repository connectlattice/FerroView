<p align="center"><img src="assets/ferroview_logo.png" width="112" alt="FerroView logo"></p>
<h1 align="center">FerroView</h1>
<p align="center"><b>From tester file to finished figure.</b><br>
Analyze and plot ferroelectric measurements: PUND, hysteresis, endurance, C–V, DC I–V and switching kinetics.</p>
<p align="center"><a href="https://github.com/connectlattice/FerroView/releases">Download</a> · <a href="FerroView_Manual.pdf">User manual (PDF)</a> · <a href="GUIDE.md">User guide</a> · <a href="GUIDE_zh.md">中文指南</a> · <a href="https://connectlattice.net/">Website</a> · <a href="https://github.com/connectlattice/FerroView/issues">Report a problem</a></p>
<p align="center"><a href="https://github.com/connectlattice/FerroView/actions/workflows/windows.yml"><img src="https://github.com/connectlattice/FerroView/actions/workflows/windows.yml/badge.svg?branch=main" alt="Windows build status"></a></p>

![Comparing P–E and J–E curves in FerroView](assets/compare.png)

> **Early version.** Check important results independently before you publish them.

## What you can do

- **Open** text exports from aixACCT TF Analyzer testers (`.dat`), and the same tables as CSV, TXT or Excel. Electrode area and film thickness are read from the file header.
- **Open** hysteresis, PUND, endurance and C–V files of a Keithley 4200A directly, as Excel or text, also those of the custom fatigue test FM-DHM
- **One tab for every kind of measurement**, with sub-tabs for the instruments and for comparing them
- **English and Chinese (中文):** choose in the installer, or change it with one click
- **Open in Origin:** the visible plot as an editable graph in Origin 2021 or later, always in the same format (80 × 60 mm, Arial 18 and 12 pt), with its data in a workbook
- **PUND:** switched P–E and J–E, voltage and current trains, P vs U and N vs D
- **DHM:** P–E and J–E loops, also as frequency, voltage or fatigue series, joined and centred as on the TF3000; C − B gives 2Pr without the leakage that both loops share
- **FM-Endurance:** remanent polarization, coercive field, imprint, switched and non-switched polarization and more against cycles
- **DC IV (for example Keithley 2636 and 4200A):** J–E and I–V, linear and log, several files in one plot
- **C–V:** capacitance, relative permittivity and tan δ against voltage or field
- **Fits of the switching kinetics:** KAI (n = 2 or free), NLS with a Lorentzian distribution, and SNNG, with FWHM against voltage. Fitted curves can be saved and plotted together
- **Switching kinetics (Keithley 4200A):** splits the Excel files, reads the write widths from the time column, and plots switched charge, polarization and fraction against the write width
- **Read off** Pr, 2Pr, Ec, peak currents, permittivity and tan δ in a table you can paste into Origin or Excel
- **Get warned** when leakage dominates, the small signal is not small, or a loop does not close
- **Set every graph as you like:** line, scatter or line + symbol with the symbols of Origin, 23 color palettes, among them Nature (NPG), your own colors, and exact axis ranges and increments, all in one window
- **Export** figures as TIFF, JPG or PNG up to 1000 dpi, PDF, SVG or PowerPoint, and clean data for Origin

| Transient | FM-Endurance | C–V |
|---|---|---|
| ![PUND transients](assets/transient.png) | ![Endurance](assets/endurance.png) | ![C–V](assets/cv.png) |

![Switching kinetics in FerroView](assets/kinetics.png)

All pictures show made-up data. The program contains no measurement data.

## Install

1. Open the [releases page](https://github.com/connectlattice/FerroView/releases).
2. Download the file ending in `_Setup.exe`, start it, choose English or Chinese (中文), and follow the wizard. You need neither Python nor an administrator password.
3. If you cannot install software, download the file ending in `_Portable.exe` instead and start it directly. It opens more slowly.

You need 64-bit Windows 10 or 11. The program is not signed, so Windows may show a warning: choose **More info**, then **Run anyway**. To check your download, compare this result with `SHA256SUMS.txt`:

```cmd
certutil -hashfile FerroView_1.13_Setup.exe SHA256
```

**Updates:** from version 1.12 on, a message appears when a new version is available and the computer is online. In older versions, choose **Help → Check for updates**. The new installer replaces the old version, so only one stays on the PC. FerroView asks GitHub once a day for the newest version number and sends nothing about you or your measurements; you can switch this off in the menu Help. To remove FerroView, use **Settings → Apps** in Windows.

## Run from source

You need Python 3.10 or newer. On Windows, download the source and double-click `run_windows.bat`. Or, on any system:

```
git clone https://github.com/connectlattice/FerroView.git
cd FerroView
python -m pip install -r requirements.txt
python app.py
```

Run the tests with `python -m unittest discover -s tests`. `build_windows_exe.bat` makes the Windows program, and the installer if [Inno Setup](https://jrsoftware.org/isinfo.php) is installed. GitHub also builds and tests both on Windows after every change.

`fe_core.py` holds all calculations and has no interface code, so you can use it in your own scripts:

```python
from fe_core import load_file, process

m = load_file("sample.dat")[0]
r = process(m, area_um2=1256.64, thickness_nm=60)
print(m.kind, r.params["Pr_pos_uC_cm2"])
```

How each value is calculated is described in the [user guide](GUIDE.md#calculations).

## Contribute

Bug reports are welcome in [Issues](https://github.com/connectlattice/FerroView/issues). Please include the FerroView version, the steps you took and, if you are allowed to share it, a file that shows the problem. For code changes, open a pull request and run the tests first.

To correct a translation or to add a language, edit `languages.csv`: one row for every text, one column for every language. `{0}`, `{1}` stand for numbers and names.

## License

FerroView is free software under the [GNU General Public License, version 3](LICENSE). You may use, study, share and change it. If you distribute a changed version, you must share its source code under the same license.

Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors

FerroView includes other open source software under its own licenses. See [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). It is independent software and not a product of aixACCT Systems or OriginLab.

Developed by Team [connectlattice.net](https://connectlattice.net/)
