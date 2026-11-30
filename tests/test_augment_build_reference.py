import sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QLabel
import config,ui,advisor
from data_source import Data
q=QApplication([]);d=Data(config.CACHE_DIR);assert d.load_cached();hid=d.hero_by_alias('Yone');det=d.ensure_detail(hid,offline=True);assert det
ids=[str(x['augmentId']) for x in det['allAugmentsByRarity']['silver']];ev=advisor.evaluate_offer(d,hid,ids[:3],[])
for o in ev['options']:o['note']['build']=None;o['note']['nobuild']=False
settings=config.Settings();settings.v['aug_notes']=True;p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),settings))
def text():return chr(10).join(x.text() for x in p.frame.findChildren(QLabel))
p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();assert '常规出装参考' in text()
custom=copy.deepcopy(ev);custom['options'][0]['note']['build']={'label':'匹配路线','winRate':.55,'items':['路线装备甲','路线装备乙','路线装备丙']}
p.show_offer(hid,custom,(0,0,3840,2160));q.processEvents();assert '路线装备甲' in text()
with patch.object(d,'builds',return_value=[]):
 p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();assert '暂无完整出装数据' in text()
settings.v['aug_notes']=False;p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();assert '常规出装参考' not in text()
p.dismiss();print('PASS route build, general fallback, missing builds and display switch')
