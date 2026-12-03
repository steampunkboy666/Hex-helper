import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtCore import QPoint
import ui,config,advisor
from data_source import Data
q=QApplication([]);d=Data(config.CACHE_DIR);assert d.load_cached();hid=d.hero_by_alias('Yone');det=d.ensure_detail(hid,offline=True);assert det
ids=[str(x['augmentId']) for x in det['allAugmentsByRarity']['silver']];ev=advisor.evaluate_offer(d,hid,ids[:3],[])
o=ev['options'][-1];o.update(tier=None,wr=None,final=None,source='none');o.pop('order',None);o.pop('best',None)
p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),config.Settings()));p.show_offer(hid,ev,(0,0,3840,2160));q.processEvents();text=chr(10).join(x.text() for x in p.frame.findChildren(QLabel))
assert 'TNone' not in text and '暂无评级' in text
assert '暂无该英雄统计' in text
p.show_shop(hid,[],0,(0,0,3840,2160));q.processEvents()
infos=[x for x in p.frame.findChildren(QLabel) if x.objectName()=='buildInfo'];assert infos
for label in infos:
 assert label.wordWrap()
 assert label.mapTo(p.frame,QPoint(0,0)).x()+label.width()<=p.frame.width()
p.grab().save('data/previews/equipment-info-fixed.png');p.dismiss();print('PASS missing-data wording and equipment info bounds')
