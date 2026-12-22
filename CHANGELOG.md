# Changelog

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
