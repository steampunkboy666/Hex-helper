import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from PySide6.QtCore import QPoint,Qt
from PySide6.QtWidgets import QApplication
import ui,config
from data_source import Data
q=QApplication([]);s=config.Settings();d=Data(config.CACHE_DIR);assert d.load_cached();hid=d.hero_by_alias("Yone");d.ensure_detail(hid,offline=True)
with patch.object(config.Settings,"save"):
 p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s));p.show_shop(hid,[],0,(0,0,3840,2160));q.processEvents()
 assert p.equipment_locked and p.lock_button.isVisible()
 p.lock_button.click();q.processEvents();assert not p.equipment_locked
 assert not p.windowFlags() & Qt.WindowTransparentForInput
 p.move_equipment(QPoint(500,300));p.save_equipment_position();saved=s['equipment_position'];assert saved is not None
 p.lock_button.click();q.processEvents();assert p.equipment_locked
 p.dismiss();p.show_shop(hid,[],0,(0,0,3840,2160));q.processEvents();assert abs(p.x()-500)<=2 and abs(p.y()-300)<=2
 l,t,w,h=p._lg
 p.move_equipment(QPoint(-10000,10000));assert abs(p.x()-l)<=1 and abs(p.y()+p.height()-(t+h))<=1
 p.show_overview(hid,(0,0,3840,2160));q.processEvents();assert not p.lock_button.isVisible();assert p.windowFlags() & Qt.WindowTransparentForInput
 p.dismiss()
print('PASS lock, drag save/restore, bounds and overview passthrough')
