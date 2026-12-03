import os,sys
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
import app,config,ui
q=QApplication([])
with patch.object(config.Settings,'save'):
 h=app.Helper(q,SimpleNamespace(demo=False,minimized=False));assert h.data.load_cached()
 assert 'overlay_safe' in h.control.option_checks
 check=h.control.option_checks['overlay_safe']
 for enabled in (False,True,False,True):
  check.setChecked(not enabled);check.setChecked(enabled)
  assert h.settings['overlay_safe']==enabled
  assert h.side.safe==enabled and h.previews.panel.safe==enabled
  assert h.side.testAttribute(Qt.WA_TranslucentBackground)==(not enabled)
 hid=h.data.hero_by_alias('Yone');assert h.data.ensure_detail(hid,offline=True)
 p=ui.SidePanel(ui.Ctx(h.data,h.loader,h.settings));p.show_shop(hid,[],0,(0,0,1920,1080));p.toggle_equipment_lock()
 for enabled in (False,True,False,True):
  h.settings.v['overlay_safe']=enabled;p.set_safe_mode(enabled);q.processEvents()
  assert p.isVisible() and not p.equipment_locked
  assert p.frame.opaque==enabled
  assert p._pm.toImage().pixelColor(0,0).alpha()==(255 if enabled else 0)
  assert p.lock_button.text()=='锁定'
 p.dismiss();h.quit()
print('PASS safe-mode setting, live window recreation, preview sync, alpha and lock preservation')
