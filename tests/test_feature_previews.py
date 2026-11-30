import os,sys,time
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtTest import QTest
import app,config
q=QApplication([])
with patch.object(app.Helper,'fetch_detail_async'),patch.object(config.Settings,'save'),patch('itemsets.import_item_set') as import_write,patch('ui.ReportWindow.save') as save_report:
 h=app.Helper(q,SimpleNamespace(demo=False,minimized=False));assert h.data.load_cached()
 state=(h.phase,h.live,list(h.cards),list(h.chosen),h.hero_id)
 for kind in ('champ','shop','offer3','offer4','overview','report','itemset'):
  h.preview_feature(kind)
  end=time.monotonic()+4
  while h.previews.loading and time.monotonic()<end:QTest.qWait(20)
  assert h.previews.kind==kind and not h.previews.loading,(kind,h.previews.error)
  assert h.previews.error is None,(kind,h.previews.error)
  assert h.previews.toolbar.isVisible()
  assert (h.phase,h.live,h.cards,h.chosen,h.hero_id)==state
 assert not import_write.called and not save_report.called
 h.preview_feature('champ');end=time.monotonic()+4
 while h.previews.loading and time.monotonic()<end:QTest.qWait(20)
 h.previews.champ.dismiss();h.change_setting('include_teammates',True);QTest.qWait(180)
 assert h.previews.kind is None and not h.previews.champ.isVisible()
 h.preview_feature('shop');end=time.monotonic()+4
 while h.previews.loading and time.monotonic()<end:QTest.qWait(20)
 panel=h.previews.panel;assert panel is not h.side and panel.isVisible()
 h.change_setting('shop_display_mode','original');assert panel.isVisible()
 h.change_setting('shop_trigger_mode','hold')
 h.previews.test_button.setChecked(True)
 with patch('winfx.hotkey_down',return_value=False):h.previews._poll();assert not panel.isVisible()
 with patch('winfx.hotkey_down',return_value=True):h.previews._poll();assert panel.isVisible()
 with patch('winfx.hotkey_down',return_value=False):h.previews._poll();assert not panel.isVisible()
 h.change_setting('shop_trigger_mode','press')
 with patch('winfx.hotkey_down',return_value=True):h.previews._poll();assert panel.isVisible()
 with patch('winfx.hotkey_down',return_value=False):
  h.previews._poll();assert panel.isVisible()
  panel.toggle_equipment_lock();h.previews.deadline=0;h.previews._poll();assert panel.isVisible()
  panel.toggle_equipment_lock();h.previews.deadline=0;h.previews._poll();assert not panel.isVisible()
 assert not h.shop_state
 h.previews.test_button.setChecked(False);assert panel.isVisible()
 h.previews.stop();assert not panel.isVisible()
 h.preview_feature('offer4');h.previews.stop();QTest.qWait(150);assert not panel.isVisible()
 h.preview_feature('shop');h.on_phase('ChampSelect');QTest.qWait(150);assert h.previews.kind is None
 h.preview_feature('report');assert h.previews.kind is None
 h.quit()
print('PASS seven persistent isolated previews, settings refresh, cancellation and real-game guards')
