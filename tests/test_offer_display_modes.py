import sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QLabel
import config,ui,advisor
from data_source import Data
q=QApplication([]);s=config.Settings();w=ui.ControlWindow(s,s['hotkeys']);changes=[];w.setting_changed.connect(lambda k,v:changes.append((k,v)))
w.offer_mode_combo.setCurrentIndex(1);assert changes[-1]==('offer_display_mode','detailed');w.hide()
d=Data(config.CACHE_DIR);assert d.load_cached();hid=d.hero_by_alias('Yone');det=d.ensure_detail(hid,offline=True);assert det
ids=[str(x['augmentId']) for x in det['allAugmentsByRarity']['silver']];p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s))
for n in (3,4):
 ev=advisor.evaluate_offer(d,hid,ids[:n],[ids[-1]]);before=copy.deepcopy(ev)
 for mode in ('simple','detailed'):
  s.v.update(offer_display_mode=mode,preset='lite',aug_notes=True)
  p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();text=chr(10).join(x.text() for x in p.frame.findChildren(QLabel))
  assert ('推荐顺序' in text)==(mode=='detailed')
  assert ('单项' in text)==(mode=='detailed')
  assert len([x for x in p.frame.findChildren(QLabel) if '首选' in x.text()])==1
  assert ev==before
 ev['options'][-1].update(source='none',tier=None,wr=None,final=None);ev['options'][-1].pop('order',None);ev['options'][-1].pop('best',None)
 p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();text=chr(10).join(x.text() for x in p.frame.findChildren(QLabel));assert 'TNone' not in text
p.dismiss();print('PASS client mode selector, 3/4 choices, missing statistics and unchanged scoring')
