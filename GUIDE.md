# FerroView user guide

Desktop program for PUND, dynamic hysteresis (DHM), endurance (FM, fatigue), capacitance (C–V) and switching kinetics. It reads files of aixACCT testers and of the Keithley 4200A.

## Use

1. **Open files…**, the **Import** menu (files, folder, recent files), or drop files or a folder on the window. All types can be mixed. A file with several tables (for example a frequency series) gives one row per table.
2. **Check area and thickness.** They are read from the file header when it has them. Otherwise type them in, edit single cells, or use *Apply to all*.
3. **Look at the tabs:** Loop, Compare (overlay), All, Transient (voltage train, current train, P vs U or N vs D).
   P–E and J–E are two separate plots. Use *Show* to put them in one plot with two axes, or to see only one of them.
4. **Export…** Only ticked rows are saved.

## Menus

- **File:** export, remove from the list, exit
- **Import:** files, a whole folder, recent files, demo data
- **Edit:** copy the results table or the plot, legend text, colors
- **View:** tabs (Ctrl+1 to Ctrl+7), axes, reset zoom
- **Tools:** calculator (pad area, field, permittivity, pulse frequency), file header of the selected measurement, palettes, reset settings
- **Help:** user manual (PDF), this guide, calculations, keyboard shortcuts, check for updates, report a problem, licenses, about

## DHM, PUND and endurance (Keithley 4200A)

Open these files like any other, as Excel (`.xlsx`, `.xls`) or text (`.txt`, `.csv`). Nothing has to be split first. The program sees the type from the data; you do not choose it. A workbook with several runs gives one row per sheet.

| Test | Needed columns | You enter |
|---|---|---|
| DHM, for example `doubleSweepSeg` | `Vforce`, `Imeas`, `Time` | area, thickness |
| PUND, for example `pundTest` | `V`, `I`, `t` | area, thickness |
| Endurance, for example `pundEndurance` | `iteration`, `P`, `U`, `N`, `D`, `Qsw` | area |

Other PMU tests with `VMeasCh1`, `IMeasCh2` and `TimeOutput` work too if the voltage is one loop (DHM) or + + − − pulses (PUND). Units in the names, such as `Time_us` or `Current (mA)`, are used. Endurance tables saved by the MATLAB script `Keithley4200_Universal` (`Cycles`, `P_C`, `Qsw_export_C` …) open as well, with their area.

- **The area is important here.** The Keithley saves current and charge, not polarization, so P and J both depend on the area you enter.
- **DHM:** P is the integral of the current divided by the area. The loop is centred between its highest and lowest point, because the starting charge is not known. A note appears if the loop does not close.
- **PUND:** U is subtracted from P, and D from N, point by point. 2Pr is the mean of both sides, the same definition as Qsw of the Keithley. If the file contains Qsw, it is shown below the plot for comparison.
- **Endurance:** Psw − Pnsw is Qsw / area, the mean switching polarization. Pr+ is (P − U) / 2A and Pr− is (N − D) / 2A.
- If the current was measured with the opposite sign, it is reversed and a note says so.

## Switching kinetics (Keithley 4200A)

Each run is a pre-pole, one write pulse and two reads. The switched charge is Read 1 − Read 2.

Everything is in the menu **Kinetics** and at the top of the tab *Kinetics*.

**1. Split Excel files.** Choose one or more Keithley Excel files. Every sheet becomes a text file in the folder of its Excel file: `HZO.xlsx` with sheet `Run101` gives `HZO_Run101.txt`. Nothing else has to be entered, and the Excel files are not changed.

**2. Process text files.** Select all text files of one sweep (Ctrl+A). FerroView shows which pulses were saved. Then choose:

- **Automatic:** choose the waveform, or create it with *Create or edit…*, type the write voltage, check the first width, the last width and the number of files, and click *Fill the table*. FerroView finds the write width of every file.
- **Manual:** type voltage and widths. Or copy the list of widths in Excel, click the first width cell and press Ctrl+V. All widths are flat-top widths, without rise and fall time.

*Process* saves voltage, width and waveform at the top of each text file and shows the result in the tab *Kinetics*. You can process the same files again to correct something. Splitting an Excel file again keeps what you saved.

**The waveform.** Enter the values you used in the 4200A: the delay before the first pulse, and for each pulse the voltage, rise, width, fall and the delay after it. The drawing shows the waveform while you type. Triangular reads have width 0. Tick the pulses that were saved. Then type the first and the last write width and the number of files. FerroView remembers the waveform.

**One waveform for many voltages.** Save the waveform once. For the files of the next voltage, choose the same waveform and type only the new write voltage, and other first and last widths if they changed. Make a new waveform only when the pre-pole, the reads, a rise or fall time or a delay changed. *Export…* and *Import…* move a waveform to another computer.

- The number of files, the first width and the last width must match. Otherwise FerroView shows an error and fills nothing.
- With the steps *From the files*, FerroView reads the widths in between from the time column. This works because the clock of the 4200A also counts the pulses that are not saved.
- With *Logarithmic*, *Linear* or *1, 2, 5, 10*, FerroView calculates the widths and compares them with the time column.
- Change only the write width within one sweep. If the pre-pole was saved, FerroView also measures the gap after it. Then it notices when a delay or the pre-pole was changed during the sweep, and still gets the right widths. With only two reads it cannot tell this apart from a longer write.

**The plots.** All files of a sweep are one row in the list. Processed files can also be opened with **Open files…**. Files with another waveform or write voltage become a second row, and both are compared in one plot.

- **Only the waveform:** open one or more split text files with **Open files…**. Without processing, FerroView shows the voltage and current as saved.
- **Waveform as saved** shows voltage and current of one run exactly as the Keithley saved them, on its own clock. It shows the voltage of Ch1 and the current of Ch2; you can also choose the current of Ch1, or both channels. Gray parts were not saved. Choose the run in the list or click its row in the table. *All runs* draws them together in averaged curves. *Export* saves the shown waveform, and the data of the chosen run for Origin.
- **Charge during the read** should end flat. If it keeps rising, leakage is counted as switching. Then use only the first part of the read (*Use first*).
- **Switched polarization** needs the electrode area. Psw = ΔQ/A is the change from −Pr to +Pr: 2Pr when everything switches. It corresponds to Psw − Pnsw of an aixACCT table. ΔQ/2A is half of it and can be compared with Pr.
- **Switched fraction:** 100 % is the longest write, unless you type another value, normally 2Pr of the same capacitor.
- The current of the channel held at 0 V is used. If it was clipped because its range was too small, FerroView uses the other channel and says so. If both were clipped, the point is open.
- Curves of the reads are averages of neighbouring samples. The charge is calculated from all samples.

## Endurance (FM)

The **Endurance** tab plots any quantity of the fatigue table against cycles: Pr, 2Pr, Ec, imprint shift, Psw and Pnsw, peak current, permittivity, resistance and others. Several ticked runs are drawn together. Filled points are the positive value (or Psw), open points the negative one (or Pnsw). The table below lists every cycle of the selected run.

Ec, current density and permittivity use the area and thickness in the file list. The tester writes the state before cycling as 0.1 cycles.

A complete fatigue file also holds the DHM loop of every stage. They open as normal loops with their cycle number, so the Compare tab can overlay them.

## C–V

The **C–V** tab plots capacitance, relative permittivity, tan δ, capacitance per area and d33, against V or E. Permittivity and tan δ can share one plot with two axes. *Log tan δ* is switched on by itself when the values cover a wide range.

- εr = C · thickness / (ε0 · area), with the area and thickness in the file list.
- *C peak* is the maximum while |V| rises, separately for each polarity. Values at 0 V are the mean of the passes through 0 V.
- A note appears where tan δ exceeds 1: leakage dominates there, and C and εr are not reliable. Another one appears when the AC amplitude is more than 10 % of the largest bias.

## Axes

**Axes…** above the plot sets *From*, *To*, *Increment* and *Minor ticks* for every axis, a log scale for |J|, and a linear one for cycles. Empty fields are automatic. *Use zoomed view* takes the ranges from the plot after zooming. The settings apply to all measurements and to exported figures, and last until you close the program.

## Colors

- **Compare tab, Colors:** pick a palette for all curves. The lists are the standard ones from Origin (Classic, Color4Line, Candy, Viridis, Maple and so on).
- **Spread** spaces the colors over the whole palette, good for a series. Without it, colors are taken in order; when they run out they repeat with a dashed line. **Reverse** turns the order around.
- **One curve:** click its color in the file list. *From palette* undoes it. To color several rows at once, select them and right-click.
- **P, J and pulse colors:** use the small color buttons in the Loop, All and Transient tabs.
- **My palettes…** at the end of the list makes your own palettes from hex codes or the color picker.

White and nearly white shades are skipped for automatic colors, because they would not show on paper. Exported figures use the same colors as the screen.

## Export

**Plotted data for Origin** holds exactly what the plots show: only numbers under three header rows.

| Row | Content | In Origin |
|---|---|---|
| 1 | E, P, J, Time … | Long Name |
| 2 | MV/cm, µC/cm² … | Units |
| 3 | legend text of the curve | Comments |

`Origin_data.xlsx` has one sheet per plot (P-E, J-E, Voltage_Train, Current_Train, P_vs_U, N_vs_D, DHM_vs_Time, Endurance, C-V), with the files side by side as X Y X Y. The text version has one tab-separated file per plot. After import, set the columns to *XY XY* before plotting (Endurance and C-V: one X column, then all Y columns of that run). An empty row separates curve parts that should not be joined.

**Figures:** TIFF, JPG, PNG, PDF, SVG, any number at once, up to 1000 dpi. **PowerPoint** puts all figures in one `Figures.pptx`, P–E and J–E side by side; they are pictures at the chosen resolution, not editable charts. The combined figure starts a new page after 12 measurements.

## Legends

Legends sit inside the plot, in a free place. If there is none, the y range grows to make room above the curves. Parts that all file names share are left out to keep them short. For your own text, right-click a row and choose *Legend text…*.

The files in `demo` are synthetic, not measured data.

## Calculations

- E = V / thickness, J = I / area.
- PUND: P = P1 − (P2 − P2 at start) and J from I1 − I2; the same with N and D for the negative side.
- DHM: loop 1 (V+, I1, P1) unless you choose loop 2 or 3.
- **Pr** is P when the field first returns to zero after the peak. **2Pr** = Pr+ − Pr−.
- **Ec** is E where P crosses zero while switching.
- **Time of U, N and D:** aixACCT files round it to about 1 µs. Where several points share one time, the time steps of the first pulse are used.
- **E at J peak** is the field of the largest switching current. It stays empty when the largest current is at the maximum field.
- *First zero crossing* takes PUND Pr and Ec from the first zero crossing anywhere in the data, as older MATLAB scripts did. The curves are identical in both settings.
- For DHM the tester reads Pr− from the first point of the loop. This program reads it after the negative peak, so Pr− can differ slightly from the header value. The summary table lists both.

**Area matters twice.** The tester already divided by the area typed into the tester to get P. An area entered here changes J only. If the tester's area was wrong, tick *Correct P for my electrode area*. The program shows a note when the two areas differ.

**Two top pads in series** through a floating bottom electrode: enter twice the film thickness.
