# Changelog

## 1.11, 25 December 2026

- **Open in Origin:** the visible plot is drawn in Origin as an editable graph, with its data in a workbook. Curves, colors, legend, axis titles, ranges, scales and the second y axis are taken over. Needs Origin 2021 or later on the same computer; Origin starts by itself if it is closed
- The PDF manual is typeset with LaTeX, with numbered equations and a bibliography
- **DC IV tab:** voltage and current from files of a Keithley 2636, 4200A and others; everything else in the file is ignored. J–E and I–V, linear and log, several files in one plot, export and Open in Origin
- **Files of the custom fatigue test FM-DHM** (Keithley 4200A, module `FE_FatigueDHM`): loops A, B, C of every cycle number, `summary.csv`, and the Excel file. Pr and Vc are calculated as in the test; 2Pr from loops C − B is given as well, because leakage largely cancels there
- **Fitting tab:** opens the Excel files saved after processing the switching kinetics, normalizes every curve to its own last point and fits KAI (n = 2 or free), NLS (Lorentzian) or SNNG (simultaneous non-linear nucleation and growth). Plots: normalized polarization, distribution function, rate of change df/dlog t and FWHM against voltage. The parameters are in the table and in the export
- **Start screen** with the version, while the program loads
- The desktop icon and the entry in the Start menu show the version, for example *FerroView 1.11*. The icons of older versions are removed
- `Origin_data.xlsx`: the sheet Kinetics also has the write voltage
- The demo files and their menu entry are gone. Made-up curves are shown only in the PDF manual

## 1.10, 23 December 2026

- **DHM, PUND and endurance files from the Keithley 4200A**, as Excel or text, also several runs in one workbook. The type is found from the data
- **Kinetics tab:** switched charge, polarization and fraction against the write width, the reads, the switching current and the charge during the read, from Keithley 4200A pulse files
- **Waveform as saved:** raw voltage and current of each Keithley run, or of all runs together
- **Kinetics → 1. Split Excel files:** every sheet of a Keithley file becomes a text file in the same folder
- **Kinetics → 2. Process text files:** the write widths are found from the waveform and the time column, or entered by hand
- **Kinetics → Waveform:** describe the pulses of a Keithley test, which of them were saved, and the sweep of the write width. One saved waveform serves all write voltages; waveforms can be exported and imported
- The installer removes every older installed version, also in another folder or installed for all users, so only one FerroView stays on the PC
- **Help → User manual (PDF):** step by step, with pictures
- Developer, affiliation and email address in the About window
- Tables with many columns that are not PUND data are no longer opened as PUND

## 1.9, 22 December 2026

- Windows installer with Start menu entry, optional desktop icon and uninstaller
- The installed program starts faster than the portable one
- Green title strip with the name and folder of the selected file
- **Help → Check for updates**
- Website link in the About window

## 1.8, 22 December 2026

First public version.

- PUND, DHM, endurance (FM) and C–V files from aixACCT testers
- P–E and J–E plots, pulse trains, comparison of many files
- Results table with Pr, 2Pr, Ec, peak currents, permittivity and tan δ
- Color palettes, axis ranges, increments and log scales
- Export to TIFF, JPG, PNG, PDF, SVG, PowerPoint, Excel and text for Origin
- Calculator, file header viewer and built-in user guide
