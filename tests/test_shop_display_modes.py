import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QLabel
import ui,config,advisor
from data_source import Data
q=QApplication([]);s=config.Settings();s.v.update({k:v for k,v in config.DEFAULTS.items() if k.startswith('shop_')});w=ui.ControlWindow(s,s['hotkeys']);changes=[];w.setting_changed.connect(lambda k,v:changes.append((k,v)))
w.shop_zoom.setValue(140)
assert changes[-1] == ("shop_scale", 1.4)
w.shop_zoom.setValue(60)
assert changes[-1] == ("shop_scale", 0.6)
w.shop_count_combo.setCurrentIndex(w.shop_count_combo.findData(1));w.shop_purchase_check.setChecked(True)
w.shop_mode_combo.setCurrentIndex(1);assert w.shop_count_combo.currentData()==3
w.shop_count_combo.setCurrentIndex(w.shop_count_combo.findData(1));w.shop_purchase_check.setChecked(False)
w.shop_mode_combo.setCurrentIndex(0);assert w.shop_count_combo.currentData()==1 and w.shop_purchase_check.isChecked()
assert ('shop_simple_build_count',1) in changes and ('shop_original_purchase_status',False) in changes
w.hide();d=Data(config.CACHE_DIR);assert d.load_cached();hid=d.hero_by_alias('Yone');d.ensure_detail(hid,offline=True);p=ui.SidePanel(ui.Ctx(d,ui.ImageLoader(config.CACHE_DIR),s))
for mode in ('simple','original'):
 for count in (1,3):
  for purchase in (False,True):
   s.v.update(shop_display_mode=mode);s.v['shop_'+mode+'_build_count']=count;s.v['shop_'+mode+'_purchase_status']=purchase
   with patch('advisor.shop_model',wraps=advisor.shop_model) as builds:
    p.show_shop(hid,[],500,(0,0,3840,2160));q.processEvents();assert builds.call_args.args[-1]==count
   text=chr(10).join(x.text() for x in p.frame.findChildren(QLabel))
   assert ('金币' in text)==purchase,(mode,count,purchase,text)
   assert ('还差' in text)==purchase
   assert ('三件套 1' in text)==(mode=='original')
   assert p.equipment_locked and p.lock_button.isVisible()
p.dismiss();print('PASS per-mode preference memory and eight live rendering combinations')
