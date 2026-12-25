# SPDX-License-Identifier: GPL-3.0-only
"""Makes ../FerroView_Manual.pdf from manual.tex, with fresh screenshots of the made-up data in tests/made_up.py.
Needs XeLaTeX (TeX Live). Run it on Linux:  python manual/make_manual.py"""
from pathlib import Path
import sys,os,shutil,tempfile; os.environ.update(QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR='2'); HERE=Path(__file__).resolve().parent; ROOT=HERE.parent; sys.path.insert(0,str(ROOT)); os.chdir(HERE); os.makedirs('img',exist_ok=True)
import app as A, fe_split as ks; from pathlib import Path; from PySide6.QtCore import QSettings,QRect,QPoint
q=A.QApplication([]); q.setStyle('Fusion'); q.setPalette(A.light_palette()); q.setStyleSheet(A.QSS)
D=Path(tempfile.gettempdir())/'ferroview_manual'; shutil.rmtree(D,ignore_errors=True); D=D/'Data'; sys.path.insert(0,str(ROOT/'tests')); import made_up; made_up.write_all(D)
K=D/'kinetics'
for n in('warning','information'): setattr(A.QMessageBox,n,lambda *a:print('MSG',a[-1]))
A.QMessageBox.question=lambda *a:A.QMessageBox.Yes
def new(w_=1400,h=820):
    w=A.Main(QSettings(tempfile.mktemp('.ini'),QSettings.IniFormat)); w.resize(w_,h); w.show()
    old=w.show_title
    def title():
        old(); t=w.windowTitle().replace(str(K),r'C:\Data\kinetics').replace(str(D),r'C:\Data'); w.strip.set_text(t)
    w.show_title=title; return w
def go():
    for _ in range(8): q.processEvents()
def shot(n,x,rect=None):
    go()
    if isinstance(x,A.Main): x.show_title(); go()
    (x.grab(rect) if rect else x.grab()).save(f'img/{n}.png')
def plot(n,w):              # only the right side: tabs, plot, table
    go(); r=w.tabs.parentWidget(); s=r.grab(); s.save(f'img/{n}.png')
def top(n,w):              # tabs and plot only
    go(); w.tabs.grab().save(f'img/{n}.png')
def rel(w,x): return QRect(x.mapTo(w,QPoint(0,0)),x.size())
w=new(); shot('empty',w)
w.add_files([D/n for n in('PUND_A.dat','PUND_B.dat','DHM.dat','FM.dat','CV.dat')])
w.files.selectRow(0); w.tabs.setCurrentIndex(0); shot('main',w)
shot('area',w,rel(w,w.area.parentWidget()))
plot('loop',w); w.tabs.setCurrentIndex(3); top('transient',w); w.tabs.setCurrentIndex(1); top('compare',w)
w.tabs.setCurrentIndex(0); w.open_axes(); w.axes_dialog.adjustSize(); shot('axes',w.axes_dialog); w.axes_dialog.close()
i=[k for k,e in enumerate(w.entries) if e.table.kind=='FM'][0]; w.files.selectRow(i); plot('fm',w)
i=[k for k,e in enumerate(w.entries) if e.table.kind=='CV'][0]; w.files.selectRow(i); top('cv',w)
w.files.selectRow(0); w.tabs.setCurrentIndex(1); go(); d=A.ExportDialog(w,w.active(),w.current()); d.folder.setText(r'C:\Data\Results'); d.show(); shot('export',d); d.close()
c=A.Calculator(w,w.current()); c.show(); shot('calc',c); c.close()
w.close()
w=new(); w.add_files([D/n for n in('Keithley_DHM.xlsx','Keithley_PUND.xlsx','Keithley_Endurance.txt')]); print([(e.label,e.table.kind,e.table.conditions,e.error) for e in w.entries])
w.files.selectRow(1); w.tabs.setCurrentIndex(0); shot('keithley',w); w.files.selectRow(2); plot('keithley_fm',w); w.close()
w=new(); w.add_files(sorted(K.glob('*.txt'))); w.tabs.setCurrentIndex(7); shot('kinetics',w); print([w.kin_show.itemText(k) for k in range(w.kin_show.count())]); w.kin_show.setCurrentIndex(w.kin_show.findData('wave_V|wave_I')); w.kin_show.activated.emit(w.kin_show.currentIndex()); top('wave',w)
w.close(); w=new(); w.add_files(sorted(K.glob('*.txt'))); w.entries[0].area=1256.64; w.recalculate(); w.tabs.setCurrentIndex(7); shot('kinetics',w)
wave={'name':'HZO','before':250e-6,'pulses':{'Pre-pole':dict(saved=False,V=-4,rise=250e-6,width=250e-6,fall=250e-6,delay=250e-6),'Write':dict(saved=False,V=2.5,rise=1e-7,width=None,fall=1e-7,delay=250e-6),
 'Read 1':dict(saved=True,V=-4,rise=250e-6,width=0,fall=250e-6,delay=250e-6),'Read 2':dict(saved=True,V=-4,rise=250e-6,width=0,fall=250e-6,delay=250e-6)},'first':1e-7,'last':1e-2,'n':11,'spacing':'From the files'}
import json; print(ks.TIMES); w.settings.setValue('waveforms',json.dumps({'HZO':wave}))
g=A.WaveformDialog(w,w.settings,'HZO'); g.show(); go(); shot('waveform',g); g.close()
p=A.ProcessDialog(w,sorted(K.glob('*.txt'))); p.wave.setCurrentIndex(p.wave.findText('HZO')); p.s_volts.setText('2.5'); p.resize(720,560)
for l in p.findChildren(A.QLabel):
    if str(K) in l.text(): l.setText('Folder: <b>C:\\Data\\kinetics</b>')
p.show(); go(); p.b_fill.click(); shot('process',p); print(p.note.text())
w.close(); w=new(); w.add_files([D/'Processed_kinetics.xlsx']); w.fit_buttons['NLS'].click(); shot('fitting',w)
w.close(); w=new(); w.add_files([D/'IV_4200A.xlsx',D/'IV_2636.txt']); w.area.setText('1256.64'); w.thick.setText('60'); w.apply_geometry(True); w.iv_show.setCurrentIndex(w.iv_show.findData('J|logJ')); shot('iv',w)
w.close(); w=new(); w.add_files([D/'Processed_abrupt.xlsx']); w.fit_buttons['SNNG'].click(); shot('snng',w)
w.close(); w=new(); w.diam.setText('40'); w.from_diameter('40'); w.thick.setText('10'); shot('area',w,rel(w,w.area.parentWidget()).adjusted(-2,-4,2,0))
w.add_files([D/n for n in('PUND_A.dat','DHM.dat')]); w.files.selectRow(1); w.tabs.setCurrentIndex(3); top('dhm_time',w)

import datetime, subprocess
d = datetime.date.today()
for _ in range(3):                      # contents and references need several runs
    out = subprocess.run(['xelatex', '-interaction=nonstopmode', '-halt-on-error', '-jobname=FerroView_Manual', rf'\def\ver{{{A.VERSION}}}\def\when{{{d:%B %Y}}}\input{{manual.tex}}'],
                         capture_output=True, text=True, errors='replace')
    if out.returncode:
        sys.exit(out.stdout[-3000:])
print([x for x in out.stdout.splitlines() if 'Overfull' in x or 'undefined' in x or 'Missing character' in x], out.stdout.split('Output written')[-1][:60])
shutil.move('FerroView_Manual.pdf', ROOT/'FerroView_Manual.pdf')
for x in ('aux', 'log', 'out', 'toc'):
    Path(f'FerroView_Manual.{x}').unlink(missing_ok=True)
