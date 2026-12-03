import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
import app,config,winfx
q=QApplication([])
with patch.object(config.Settings,'save'):
 h=app.Helper(q,SimpleNamespace(demo=True,minimized=False));h.refresh=lambda:None;h.live={'items':[],'gold':0};h.phase='InProgress'
 h.settings.v['shop_trigger_mode']='press';h.settings.v['shop_auto_hide_secs']=8
 def poll(down,t,fg=True):
  with patch('app.time.monotonic',return_value=t),patch('winfx.hotkey_down',side_effect=lambda codes:down and codes==h.hk['shop']),patch('winfx.key_down',return_value=False),patch('winfx.key_hit',return_value=False),patch('winfx.foreground_is_game',return_value=fg):h.poll_keys()
 poll(True,100);assert h.shop_state
 poll(False,101);assert h.shop_state
 poll(False,109);assert not h.shop_state
 poll(True,110);poll(False,111);poll(True,115);poll(False,120);assert h.shop_state
 h.side.equipment_locked=False;poll(False,140);assert h.shop_state
 h.side.equipment_locked=True
 with patch('app.time.monotonic',return_value=140):h.on_equipment_lock_changed()
 poll(False,141);assert h.shop_state
 poll(False,149);assert not h.shop_state
 poll(True,150);h.args.demo=False;poll(False,151,False);assert not h.shop_state
 h.args.demo=True;poll(False,152);assert not h.shop_state
 h.control.shop_press_button.click();assert h.control.shop_timeout_spin.isEnabled()
 h.control.shop_hold_button.click();assert not h.control.shop_timeout_spin.isEnabled()
 assert h.control.shop_hold_button.isChecked() and not h.control.shop_press_button.isChecked()
 h.quit()
print('PASS press timeout, repeated press, unlocked pin, refocus and exclusive trigger controls')
