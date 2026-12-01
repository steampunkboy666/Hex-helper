import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
import app,config,winfx
q=QApplication([])
save_patch=patch.object(config.Settings,"save"); save_patch.start()
h=app.Helper(q,SimpleNamespace(demo=True,minimized=False))
h.refresh=lambda:None
h.live={"items":[],"gold":0}; h.phase="InProgress"
assert config.DEFAULTS["hotkeys"]["shop"]=="TAB"
def poll(held,fg=True):
    with patch("winfx.hotkey_down",side_effect=lambda codes: held and codes==h.hk["shop"]), patch("winfx.key_down",return_value=False), patch("winfx.key_hit",return_value=False), patch("winfx.foreground_is_game",return_value=fg):
        h.poll_keys()
poll(True); assert h.shop_state
h.on_shop_scan(h.shop_revision,"old scan",False); assert h.shop_state
h.on_shop_verdict("demo",False); assert not h.shop_state
h.on_shop_verdict("演示",True)
with patch.object(h.control,"isActiveWindow",return_value=True):poll(False); assert h.shop_state
h.on_shop_verdict("演示",False); poll(False); assert not h.shop_state
poll(False); assert not h.shop_state
h.settings.v['shop_trigger_mode']='press'
poll(True);assert h.shop_state
with patch('winfx.hotkey_down',return_value=False),patch('winfx.key_down',side_effect=lambda code:code==h.vk_esc),patch('winfx.key_hit',return_value=False):h.poll_keys()
assert not h.shop_state
poll(False);assert not h.shop_state
h.settings.v['shop_trigger_mode']='hold'
poll(True);assert h.shop_state
with patch('winfx.hotkey_down',side_effect=lambda codes:codes==h.hk['shop']),patch('winfx.key_down',side_effect=lambda code:code==h.vk_esc),patch('winfx.key_hit',return_value=False):h.poll_keys()
assert not h.shop_state
poll(True);assert not h.shop_state
poll(False);poll(True);assert h.shop_state
poll(False)
h.side.equipment_locked=False; poll(False); assert h.shop_state
h.side.equipment_locked=True; poll(False); assert not h.shop_state
poll(True); assert h.shop_state
h.hidden_all=True; poll(True); assert not h.shop_state
h.hidden_all=False
h.args.demo=False
poll(True,False); assert not h.shop_state
h.args.demo=True
h.change_setting("hotkeys",dict(h.settings["hotkeys"],shop="F8"))
assert h.hk["shop"]==winfx.parse_hotkey("F8")
h.control.shortcut_editors["shop"].setKeySequence("F9")
changes=[]; h.control.setting_changed.connect(lambda k,v:changes.append((k,v)))
h.control.save_shortcuts()
assert changes[-1][0]=="hotkeys" and changes[-1][1]["shop"]=="F9"
h.control.shortcut_editors["shop"].setKeySequence("Ctrl+Alt+A")
n=len(changes); h.control.save_shortcuts(); assert len(changes)==n
print("PASS hold, release, stale scan, hidden, rebinding and shortcut conflict")
h.quit()
