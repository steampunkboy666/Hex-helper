"""Opt-in native Windows rendering verification; screenshots only this test window."""
import os,sys,json
from pathlib import Path
from unittest.mock import patch
os.environ['QT_QPA_PLATFORM']='windows'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtGui import QFont
import config,ui,winfx
from data_source import Data
q=QApplication([]);q.setFont(QFont(ui.FONT,10));s=config.Settings();d=Data(config.CACHE_DIR);assert d.load_cached()
hid=d.hero_by_alias('Yone');assert d.ensure_detail(hid,offline=True)
out=Path(config.DATA_DIR)/'previews'/'review-local';out.mkdir(parents=True,exist_ok=True)
results=[]
background=QWidget();background.setWindowFlags(Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
background.setStyleSheet('background:#273d55;');background.setGeometry(q.primaryScreen().geometry());background.show();QTest.qWait(200)
original=winfx.overlay_style
# Only these test windows opt into screenshots; production exclusion is unchanged.
def capturable(hwnd,click_through=True,exclude_capture=False):
 original(hwnd,click_through,False)
 winfx.user32.SetWindowDisplayAffinity(int(hwnd),0)
with patch.object(config.Settings,'save'),patch.object(winfx,'overlay_style',side_effect=capturable):
 for safe in (True,False):
  s.v['overlay_safe']=safe;s.v['equipment_position']=None;s.v['shop_display_mode']='simple'
  p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s));p.show_shop(hid,[],2200,winfx.screen_rect());QTest.qWait(500)
  for index,state in enumerate(('locked','unlocked','relocked')):
   if index:p.toggle_equipment_lock()
   if state=='unlocked':p.move_equipment(QPoint(p.x()-30,p.y()+20))
   QTest.qWait(350)
   assert p.lock_button.text()==('锁定' if state=='unlocked' else '解锁')
   hwnd=int(p.winId());style=winfx.user32.GetWindowLongW(hwnd,winfx.GWL_EXSTYLE)
   assert p.isVisible() and winfx.user32.IsWindowVisible(hwnd)
   assert bool(style & winfx.WS_EX_TRANSPARENT)==(state!='unlocked')
   pm=p.screen().grabWindow(0,p.x(),p.y(),p.width(),p.height());assert not pm.isNull()
   im=pm.toImage();colors={im.pixelColor(x,y).rgba() for x in range(10,im.width()-10,7) for y in range(10,im.height()-10,7)}
   assert len(colors)>20,(safe,state,len(colors))
   name=('opaque' if safe else 'translucent')+'-'+state+'.png';assert pm.save(str(out/name))
   results.append(dict(mode='opaque' if safe else 'translucent',state=state,visible=True,button=p.lock_button.text(),layered=bool(style&winfx.WS_EX_LAYERED),colors=len(colors),image=str(out/name)))
  p.dismiss()
background.hide()
(out/'native-results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
