# FerroView user guide

FerroView analyzes and plots DHM (hysteresis), PUND, FM-Endurance, C–V, DC IV, R–V (tunnel junctions) and switching kinetics. It reads files of aixACCT testers, such as the TF3000, and of the Keithley 4200A and 2636. The PDF manual (Help → User manual) explains the same with pictures.

## Use

1. **Open files…**, the menu **Import** (files, folder, recent files), or drop files or a folder on the window. All types can be mixed. FerroView opens the tab that fits.
2. **Check area and thickness.** They are read from the file when it has them. Otherwise type them and click *Apply to all*.
3. **Click a file** to see its plot. Choose under *Show* what is plotted.
4. **Export…** saves figures and data of the ticked rows. **Open in Origin** draws the visible plot in Origin.

## Tabs

| Tab | Sub-tabs |
|---|---|
| All | none: one small plot for every ticked file |
| DHM | TF3000, Keithley 4200-SCS, Compare |
| PUND | TF3000, Keithley 4200-SCS, Compare, Transient |
| FM-Endurance | TF3000, Keithley 4200-SCS, Compare |
| C–V | TF3000, Keithley 4200-SCS, Compare |
| DC IV | Keithley 2636, Keithley 4200-SCS, Compare |
| R–V | Loops, Endurance, Compare |
| Kinetics | Data, Fitting, Compare |

- The selected tab and sub-tab have a green border. FerroView stays there until you click another one. It changes the tab only when you open a new file.
- The file list shows the files of the selected tab. The tab *All* lists every file. *Apply to all* and *Export…* use the files in the list. When long file names would look the same in the narrow column, only the parts that differ are shown.
- The sub-tabs of the instruments, and Loops and Endurance, show the selected file. *Compare* plots all ticked files together, also from different instruments.
- The drop-down lists offer only what the files in the plot have.

## Area and thickness

The values in a file can be wrong. **Your values replace them**: P, J, E, Ec, capacitance per area and permittivity are calculated again, in every plot and in the table. A note shows both numbers. *Use file values* goes back.

- Twice the area: P, J and εr become half as large.
- Twice the thickness: E and Ec become half as large, εr twice as large.
- For a round pad, type its diameter.
- **Two top pads in series** through a floating bottom electrode: enter twice the film thickness.

## DHM

The TF3000 and the FM-DHM test of the Keithley measure three loops, A, B and C, with a pause before each. The list *Loop* shows what the file has:

- **A and C joined:** the second half of loop C and the second half of loop A make one closed loop, as on the TF3000. Use it for Pr+, Pr− and Ec. It still contains leakage.
- **Loop A, B, C:** the single loops. They do not close, because the film loses some polarization in the pause.
- **C − B** (Keithley FM-DHM): only the switching part, for 2Pr. Leakage that is the same in both loops is removed.

All loops are centred as on the TF3000: P at +Vmax and P at −Vmax have the same size. 2Pr does not depend on this.

*against E / against V* above the plot draws P–E and J–E, or P–V and J–V. This also works for PUND.

*Show → V, I and P against time* shows the voltage, the current and the polarization of the loop.

## PUND

U is subtracted from P, and D from N, point by point. The sub-tab *Transient* shows the pulses of the selected file, and P against U or N against D. *Pulse order* and the way Pr and Ec are read are below the file list.

## Files of the Keithley 4200A

Open them like any other, as Excel (`.xlsx`, `.xls`) or text (`.txt`, `.csv`). FerroView sees the type from the data. A workbook with several runs gives one row per sheet.

| Test | Needed columns | You enter |
|---|---|---|
| DHM, for example `doubleSweepSeg` | `Vforce`, `Imeas`, `Time` | area, thickness |
| PUND, for example `pundTest` | `V`, `I`, `t` | area, thickness |
| Endurance, for example `pundEndurance` | `iteration`, `P`, `U`, `N`, `D`, `Qsw` | area |
| C–V, capacitance unit | `DCV_GB`, `Cp_GB`, `Gp_GB`, `F_GB` | area, thickness |

Other PMU tests with `VMeasCh1`, `IMeasCh2` and `TimeOutput` work too if the voltage is one loop (DHM) or + + − − pulses (PUND). Units in the names, such as `Time_us` or `Current (mA)`, are used. Endurance tables saved by the MATLAB script `Keithley4200_Universal` open as well.

- The Keithley saves current and charge, not polarization. So P and J both need the right area.
- If the current was measured with the opposite sign, it is reversed and a note says so.
- If a DHM loop does not close, a note says how much is left at its end.

### Custom test FM-DHM (module `FE_FatigueDHM`)

Open the whole export folder, or drop its files together.

| File | What you get |
|---|---|
| `dhm_NNN_Mcyc.csv` | tab *DHM*: the loops at M cycles |
| `summary.csv` | tab *FM-Endurance*: Pr, 2Pr and Ec against the cycles, calculated from the files `dhm_….csv` in the same folder |
| Excel file of Clarius | only loop A, with 200 points and without the measured current |

- The area is read from `summary.csv`. You enter the film thickness.
- The values that the test itself wrote come from loop A only. They are under *Pr+ and Pr− (from summary.csv)*.
- **Subtracting an offset does not remove leakage.** It closes every loop, also that of a leaky film, and Pr is then too high. A note gives the size of the offset.
- Psw and Pnsw in `summary.csv` belong to different polarities, so their difference still has leakage in it.

## FM-Endurance

Choose a quantity under *Show*. Filled points are the positive value (or Psw), open points the negative one (or Pnsw). The table lists every cycle number of the selected file.

- **Pr+ and Pr− against log cycles** for the FM-DHM test: open `summary.csv` and choose *Pr+ and Pr− (A and C joined)*.
- **2Pr without leakage:** choose *2Pr (C − B)*.
- The state before cycling, 0 cycles, is drawn at 0.1, as on the TF3000.
- *Compare* offers only Pr, 2Pr and Ec when the files come from different tests, because these mean the same in every test.

## C–V

Capacitance, relative permittivity, tan δ and capacitance per area, against V or E. Permittivity and tan δ can share one plot with two axes.

- εr = C · thickness / (ε0 · area). C itself does not change with the area or thickness that you type.
- The file list shows the small signal. A note appears when it is more than 10 % of the largest bias, because C is then averaged over a wide range of voltage.
- A note appears where tan δ is above 1: leakage dominates there, and C and εr are not reliable.
- *C peak* is the maximum while |V| rises, for each polarity. Values at 0 V are the mean of the passes through 0 V.
- Keithley: tan δ is calculated from Gp/(2πf·Cp) or 2πf·Cs·Rs, or read from the column D.

## DC IV

Click **Open DC IV files…**, or drop the files. FerroView looks for columns with voltage and current, such as `AnodeV` and `AnodeI`, `Voltage (V)` and `Current (A)` or `SMUA_V` and `SMUA_I`, and ignores everything else. The text files of our LabVIEW program for the Keithley 2636 have no column names. Their first line ends with a remark that names the columns, with or without the time, and FerroView reads it. Other files without names need the voltage in the first column and the current in the second.

When a file holds several loops, every loop has its own color. Choose under *Loop* all loops, the last one or a single one. The table has one row for every loop.

J needs the area and E the thickness. Without them the plot shows I–V; with the area alone it shows J–V. The table lists the values at the highest and lowest voltage, and |J| at a field that you choose. A note appears if the current stays at one value (compliance) or jumps (switching or breakdown).

## R–V

For ferroelectric tunnel junctions (FTJ). After every write pulse, the current is read at a small voltage, for example −0.1 V. R is the read voltage divided by this current.

**Loops** shows R against the write voltage; every loop of the selected file has its own color. Choose under *Loop* all loops, the last one or a single one. *Show* also has a log scale, the read current, and RA (resistance × area) when the area is known. The table has one row for every loop:

- **R after +V, R after −V:** median of the reads on the way back from the highest and from the lowest write voltage to 0 V.
- **HRS / LRS:** the higher one of these two resistances divided by the lower one. **TER** = (HRS − LRS) / LRS.
- **V switch +, V switch −:** the write voltage where R passes the middle between both states on a log scale. A dash means that there is no clear step. This is usual for *V switch +* in the first loop, because its state at the start is not known.

**Endurance** shows R of both states against the cycles, HRS / LRS against the cycles, and R from state to state. For a linear axis of the cycles, open Graph properties → Axes. A note says after how many cycles HRS / LRS is less than half of its first value.

**Compare** plots the ticked files together. *Show* decides whether you see R–V loops or the endurance. The legend shows only the parts of the file names that differ.

**Files:** FerroView reads the text files (`.txt`) that our LabVIEW program for the Keithley 2636 writes, and other tables as text or Excel. It finds by itself which column holds the cycles, R, the current and the voltages:

1. from names above the columns, such as `Cycles`, `HRS (Ohm)`, `Write voltage (V)`, `Resistance (MOhm)`, or in Chinese, such as `循环次数` and `电阻(Ω)`;
2. from the remark at the end of the first line, such as `RV测试数据，时间(s)，输出电压(V)…`;
3. from the numbers: the column that counts up holds the cycles, large positive numbers are R.

If a file holds the current and not R, the read voltage is needed too. FerroView takes it from the waveform, from a column, or from the file name: the smallest voltage in it, for example `_-0.1V_`.

## Switching kinetics

Each run is a pre-pole, one write pulse and two reads. The switched charge is Read 1 − Read 2.

### Data

**1. Split Excel files.** Every sheet of a Keithley Excel file becomes a text file in the same folder: `HZO.xlsx` with sheet `Run101` gives `HZO_Run101.txt`. The Excel files are not changed.

**2. Process text files.** Select all text files of one sweep (Ctrl+A). Then choose:

- **Automatic:** choose the waveform, or create it with *Create or edit…*, type the write voltage, check the first width, the last width and the number of files, and click *Fill the table*.
- **Manual:** type voltage and widths, or copy the list of widths in Excel, click the first width cell and press Ctrl+V.

All widths are flat-top widths, without rise and fall time. The number of files, the first width and the last width must match; otherwise FerroView shows an error and fills nothing. You can process the same files again to correct something.

**The waveform.** Enter the values of your test: the delay before the first pulse, and for each pulse the voltage, rise, width, fall and the delay after it. Tick the pulses that were saved. One saved waveform serves all write voltages.

**The plots**

- **Psw = ΔQ/A** needs the electrode area. When everything switches, it equals 2Pr. ΔQ/2A is half of it and can be compared with Pr.
- **Charge during the read** should end flat. If it keeps rising, leakage is counted as switching. Then use only the first part of the read (*Use first*).
- **Switched fraction:** 100 % is the longest write, unless you type another value.
- **Waveform as saved** shows voltage and current of one run exactly as in the file, also without processing.
- If the current was clipped because its range was too small, FerroView uses the other channel and says so. If both were clipped, the point is open.

### Fitting

The curves of processed runs are here by themselves. *Open processed files…* adds older ones (`Origin_data.xlsx`). Every curve is divided by its own last value.

Click **KAI, n = 2**, **KAI, free n**, **NLS** or **SNNG**. Symbols are the data, solid lines the fits. The table lists the parameters. If the voltage of a curve is missing, click it in the table.

*Not saturated at the last point* means that the curve is probably still rising. The last value counts as 100 % anyway, so w and the FWHM are too small.

**Save fitted curves…** saves every ticked curve with its fit as a text file of its own.

### Compare

**Open fitted files…** plots saved curves together, also from different samples and with different models. Nothing is fitted again.

## Graph properties

The icon behind the magnifier opens this window, in every tab (also Ctrl+G). It has three tabs. Changes show at once. They also apply to exported figures and to Origin.

### Lines and symbols

- **Type:** *Line*, *Scatter* or *Line + Symbol*.
- **Symbol:** the table is the one of Origin, with a row for every shape and a column for what is inside. *Another symbol for every curve* gives the next curves the next symbols of the table.
- **Size** and **Edge thickness** are in points.
- **Symbols at:** *Automatic* shows all points in a scatter plot. On a line it draws only so many symbols that they do not touch. *1 of 5 points* draws a symbol at every fifth point.
- **Curve:** *All curves*, or the curve of one file alone.
- Every kind of plot keeps its own settings, also for the next start. *Reset* brings the usual look back.
- When two quantities have the same color, the second one has open symbols, for example Pr− beside Pr+.
- In *Fitting*, your data are always symbols and the fits always solid lines.

### Colors

- **Palette:** for all curves, for example *Nature (NPG)* or the lists of Origin. **Spread** uses the whole palette, good for a series. *My palettes…* at the end of the list makes your own.
- **One curve:** click its color in the file list. *From palette* undoes it.

### Axes

*From*, *To*, *Increment* and *Minor ticks* for every axis, and log scales. Empty fields are automatic. *Use zoomed view* takes the ranges from the plot after zooming. An orange dot on the icon means that an axis of this plot has a fixed range. The ranges last until you close the program.

## Legends

Legends sit inside the plot where there is room. For your own text, right-click a row and choose *Legend text…*.

## Export

The window offers only what the ticked files have. **Plotted data for Origin** holds the numbers of the plots under three header rows: name, unit and legend text. After import, set the columns to *XY XY* before plotting (FM-Endurance and C-V: one X column, then all Y columns of that file).

**Figures:** TIFF, JPG, PNG, PDF and SVG, up to 1000 dpi. *Size of the symbols* makes all symbols smaller or larger than on the screen. **PowerPoint** puts all figures in one file.

## Open in Origin

**Open in Origin** (Ctrl+Shift+G) draws the visible plot in Origin 2021 or later on the same computer. Origin starts by itself if it is closed; that can take half a minute. In an open Origin, a new workbook and a new graph are added to your project. Every graph has the same format: frame of the axes 80 × 60 mm, Fixed Factor 1, axis names 18 pt, numbers 12 pt. If something looks wrong, Help → Details of the last plot in Origin shows what FerroView asked for.

## Updates

When a new version is on GitHub and the computer is online, a message appears after the start. FerroView asks GitHub once a day for the newest version number and sends nothing about you or your measurements. To switch it off, untick Help → Check for updates at the start.

The program contains no measurement data.

## Calculations

- E = V / thickness, J = I / area.
- **Pr** is P when the field first returns to zero after the peak. **2Pr** = Pr+ − Pr−.
- **Ec** is E where P crosses zero while the film switches.
- **E at J peak** is the field of the largest switching current. It stays empty when the largest current is at the maximum field, because that is leakage.
- **PUND:** P = P1 − (P2 − P2 at start) and J from I1 − I2; the same with N and D for the negative side. aixACCT files round the time of U, N and D; the time steps of the first pulse are used there.
- **Keithley PUND:** 2Pr is the mean of both sides, the same definition as Qsw. Endurance: Psw − Pnsw = Qsw / A, Pr+ = (P − U) / 2A, Pr− = (N − D) / 2A.
- **Keithley DHM:** P is the integral of the current divided by the area.
- **FM-DHM, A and C joined:** second half of C (0 → +V → 0), then second half of A (0 → −V → 0). The mean current of this loop is subtracted. **C − B:** the integral of the current difference in the first halves (0 → −V → 0), where C switches and B does not.
- **Centre:** P(+Vmax) = −P(−Vmax), as on the TF3000.
- **Area:** if you type another area than the tester used, P of an aixACCT file is multiplied by the area of the tester and divided by yours.
- **R–V:** R = V(read) / I(read). TER = (HRS − LRS) / LRS, in %. RA = R × area. The switching voltages are where R passes √(HRS × LRS).
- *First zero crossing* takes PUND Pr and Ec from the first zero crossing anywhere in the data, as older MATLAB scripts did.

**KAI, NLS and SNNG:** KAI is f(t) = 1 − exp[−(t/t₀)ⁿ]. NLS is f(t) = ∫ {1 − exp[−(t/t₀)²]} F(log t₀) d(log t₀) with the Lorentzian F = (1/π) · w / [(log t₀ − log t₁)² + w²]. SNNG is f(t) = 1 − exp[−2πd v² N(∞) α m ∫ τ^(m−1) (t − τ)² exp(−ατ^m) dτ], τpeak = [(m − 1)/(mα)]^(1/m), t̄imp = 1/(2v √(d N(∞))). FWHM is the full width at half maximum of df/dlog t: 0.53 decades for KAI with n = 2. Equations: J. Y. Jo et al., Phys. Rev. Lett. 99, 267602 (2007); K. Yazawa et al., Mater. Horiz. 10, 2936 (2023); R. Guido et al., Adv. Sci. 11, 2308797 (2024); Y. Yang et al., Adv. Funct. Mater., 10.1002/adfm.202511380.
