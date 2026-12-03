import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
import config,ui
from data_source import Data
q=QApplication([]);s=config.Settings();d=Data(config.CACHE_DIR);assert d.load_cached();ids=list(d.meta['summary'])[:3]
w=ui.ChampSelectWindow(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s));w.set_cards([(ids[0],'mine',True),(ids[1],'bench',False),(ids[2],'bench',False)]);w.show();q.processEvents();initial=w.height()
for hid in ids:
 w.toggle_recommendations(hid);q.processEvents();assert w.height()>initial
 w.toggle_recommendations(hid);q.processEvents();assert abs(w.height()-initial)<=2,(initial,w.height(),w.sizeHint())
s.v['equipment_position']=None
p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s))
for side in ('right','left'):
 s.v['dock_side']=side
 p.extent['shop']=(0.1,0.98) if side=='right' else (0.02,0.9)
 p.show_shop(ids[0],[],0,(0,0,3840,2160));q.processEvents()
 assert p._side==side,(side,p._side)
 x=p.x();_,(l,t,width,height)=ui.logical_game((0,0,3840,2160))
 assert x>l+width/2 if side=='right' else x<l+width/2
p.dismiss();w.hide();print('PASS collapse restores height and equipment follows selected side')
