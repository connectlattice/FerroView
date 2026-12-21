# FerroView

Desktop program for aixACCT PUND, dynamic hysteresis (DHM), endurance (FM, fatigue) and capacitance (C–V) files. It replaces five MATLAB scripts.

## Start

**Windows:** install Python 3.10 or newer, unzip the folder, double-click `run_windows.bat`. The first start installs what it needs; later starts are direct.

**macOS / Linux:** `pip install -r requirements.txt`, then `python app.py`.

**For PCs without Python:** run `build_windows_exe.bat` once. It makes `dist\FerroView.exe`, which you can copy to other PCs.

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
- **View:** tabs (Ctrl+1 to Ctrl+6), axes, reset zoom
- **Tools:** calculator (pad area, field, permittivity, pulse frequency), file header of the selected measurement, palettes, reset settings
- **Help:** this guide, calculations, keyboard shortcuts, about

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

## Which script became what

| MATLAB script | In this program |
|---|---|
| `pund_same_thickness_electrode_area` | Loop and All tabs; *Apply to all* |
| `plot_pund_transient_current` | Transient tab; full record sheets `Voltage_Train`, `Current_Train`, `P_vs_U_Compare` |
| `read_dhm_readsmulti_same_sample` | Loop tab; *Apply to all*; sheets `Measurement Data`, `Header Info` |
| `read_dhm_..._P_I_separate` | Compare tab, two plots |
| `read_dhm_..._P_I_together` | Compare tab, one plot |

MATLAB `.fig` files cannot be written from Python. Use PDF or SVG for figures you want to edit later.

## Calculations

- E = V / thickness, J = I / area.
- PUND: P = P1 − (P2 − P2 at start) and J from I1 − I2; the same with N and D for the negative side.
- DHM: loop 1 (V+, I1, P1) unless you choose loop 2 or 3.
- **Pr** is P when the field first returns to zero after the peak. **2Pr** = Pr+ − Pr−.
- **Ec** is E where P crosses zero while switching.
- **Time of U, N and D:** aixACCT files round it to about 1 µs. Where several points share one time, the time steps of the first pulse are used. The MATLAB script dropped those points.
- **E at J peak** is the field of the largest switching current. It stays empty when the largest current is at the maximum field.
- *Same as MATLAB script* takes PUND Pr and Ec from the first zero crossing in the data, as the old script did. The curves are identical in both settings.
- For DHM the tester reads Pr− from the first point of the loop. This program reads it after the negative peak, so Pr− can differ slightly from the header value. The summary table lists both.

**Area matters twice.** The tester already divided by the area typed into the tester to get P. An area entered here changes J only. If the tester's area was wrong, tick *Correct P for my electrode area*. The program shows a note when the two areas differ.

**Two top pads in series** through a floating bottom electrode: enter twice the film thickness.

## Code

`fe_core.py` reading and calculations, `fe_plots.py` figures, `fe_colors.py` palettes, `fe_export.py` files for Origin and PowerPoint, `app.py` window. `fe_core.py` can be used alone in your own scripts.
