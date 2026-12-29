# Changelog

## 1.14, 29 December 2026

- **New tab R–V** for ferroelectric tunnel junctions, with the sub-tabs *Loops*, *Endurance* and *Compare*
- **R–V loops:** the resistance after every write pulse against the write voltage; every loop has its own color. Linear and log scale, read current, and RA (resistance × area) when the area is known. The table lists for every loop R after the positive and after the negative pulses, HRS / LRS, TER and both switching voltages
- **Endurance of tunnel junctions:** R of both states against the cycles, HRS / LRS against the cycles, and R from state to state. Tested only with made-up files
- **FerroView finds the columns of these files by itself:** from names in English or Chinese, from the remark that the LabVIEW program for the Keithley 2636 writes in the first line, or from the numbers
- **Loops against the voltage:** a list above the plots of DHM and PUND draws P–V and J–V instead of P–E and J–E, also in exported figures and in Origin
- **DC IV, corrected:** the time was taken for the voltage in files of the Keithley 2636 that hold time, voltage and current. FerroView now reads the remark that names the columns
- **DC IV, loops:** when a file holds several loops, every loop has its own color. The list *Loop* shows all loops, the last one or a single one, and the table has one row for every loop
- DC IV: J–V, linear and log. Tables that also have a column for the resistance are recognized. The legend shows only the parts of the file names that differ
- Graph properties: long names on the page *Axes* are no longer cut off
- Results table: a long file name is shortened in the middle, so that the values have room. The whole name is shown when the mouse is on it
- File list: when long names look the same in the narrow column, only the parts that differ are shown
- Exported figures leave room for long numbers at a log axis, such as 2 × 10⁸
- **English only:** the Chinese texts, the Chinese guide and the choice of the language are no longer part of FerroView. Versions 1.12 and 1.13 have them. Files with Chinese column names are still read

## 1.13, 29 December 2026

- **Graph properties:** a new icon behind the magnifier, in every tab (Ctrl+G). One window with three tabs: *Lines and symbols*, *Colors* and *Axes*. The button *Axes…* and the row with the colors above the plot are gone, so the plots are larger
- **Line, scatter or line + symbol** for every plot. The table of symbols is the one of Origin: ten shapes with eleven kinds of inside, and + × * − |. Size, edge thickness, number of symbols and line width can be set for all curves or for the curve of one file; *Another symbol for every curve* helps in black-and-white prints. The settings also apply to exported figures and to Origin
- **Open in Origin: always the same format.** The frame of the axes is 80 × 60 mm with Fixed Factor 1, the axis titles have 18 pt and the numbers 12 pt, on a page of 4.092 × 3.252 inch (wider for long numbers and for a second y axis)
- **Repaired in Origin 2024:** the ticks were ten times too long, the numbers stood far from the axes, filled symbols were open, and lines stopped short of their symbols
- **No line over the texts in Origin 2024:** Origin 10.1.0 draws a line over every text when another program starts it. This is an error of Origin, corrected in Origin 2024b. FerroView now opens Origin as a double-click does, and the line stays away
- Log axes with small ticks have a tick at every decade, also where the number is left out. Origin gets the same ticks
- The Export window has *Size of the symbols*
- The buttons for the language have more room and no longer touch the green line
- The last page of the installer shows the FerroView logo and who developed the program
- Some texts that stayed English in the Chinese version are now Chinese, for example the menu of a right-click in the file list

## 1.12, 28 December 2026

- **New tabs:** All, DHM, PUND, FM-Endurance, C–V, DC IV and Kinetics, with sub-tabs for TF3000, Keithley and Compare. The selected tab has a green border and stays until you click another one. The file list shows the files of the selected tab, and the drop-down lists offer only what these files have
- **English and Chinese:** choose the language in a drop-down list when you install FerroView, or change it with one click at the right end of the menu bar. All texts are in one table, `languages.csv`; a new language is a new column. Axis labels and exported files stay in English
- **Message about new versions:** when a new version is on GitHub and the computer is online, FerroView shows it after the start, with a download button. It can be switched off in the menu Help
- **FM-DHM test of the Keithley:** the loops A and C are joined to one closed loop, as on the TF3000, for Pr+, Pr− and Ec, also against the cycles. C − B gives 2Pr without the leakage that both loops share. The values of the test itself are still there
- **All hysteresis loops are centred as on the TF3000:** P at +Vmax and P at −Vmax have the same size. The box *Centre loop vertically* is gone
- **Area and thickness that you type replace those of the file** in every value and plot. The box *Correct P for my electrode area* is gone
- **FM-Endurance** (before: Endurance): 0 cycles are drawn at 0.1, as on the TF3000. Files of different tests can be compared
- **C–V files of the Keithley 4200A** (capacitance unit), tested only with made-up files. The small signal is shown in the file list
- **Kinetics:** the sub-tabs Data, Fitting and Compare. Processed curves go to Fitting by themselves; every fitted curve can be saved as its own file, and saved files are plotted together: symbols for the data, solid lines for the fits
- **Nature (NPG)** color palette: ten colors as in figures of Nature journals
- The Export window offers only what the ticked files have
- aixACCT hysteresis files: loop 2 is paired with V+ or V−, whichever fits its current
- FM-DHM files: tables with unused rows (zeros), and tests with `BaseCorr` 2, are read correctly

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
