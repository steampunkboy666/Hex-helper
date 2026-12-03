"""商店状态与出装快捷键分离：P 跟随、手动覆盖、Ctrl+Alt+H、窗口切换、OCR 门控。"""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import app
import config

q = QApplication.instance() or QApplication([])


class ShopStateTests(unittest.TestCase):
    def setUp(self):
        self.save = patch.object(config.Settings, "save")
        self.save.start()
        self.h = app.Helper(q, SimpleNamespace(demo=True, minimized=False))
        self.h.refresh = lambda: None
        self.h.live = {"items": [], "gold": 0}
        self.h.phase = "InProgress"
        self.h._fg = True
        self.h.settings.v["shop_trigger_mode"] = "hold"

    def tearDown(self):
        self.h.quit()
        self.save.stop()

    def test_p_intent_shows_immediately_and_visual_baseline_is_required(self):
        self.h._request_shop("P 键")
        self.assertTrue(self.h.shop_state)
        self.assertTrue(self.h._shop_intent)
        self.assertFalse(self.h.shop_open)
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面确认打开", True)
        self.assertTrue(self.h.shop_open)
        self.assertTrue(self.h.shop_state)
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面确认关闭", False)
        self.assertFalse(self.h.shop_open)
        self.assertFalse(self.h.shop_state)

    def test_plain_dark_scene_cannot_open_shop_without_intent(self):
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "普通画面误判", True)
        self.assertFalse(self.h.shop_open)
        self.assertFalse(self.h.shop_state)

    def test_p_open_is_not_expired_by_an_unconfirmed_scan(self):
        self.h._request_shop("P 键", from_key=True)
        revision = self.h.shop_revision
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(revision, "画面未确认商店打开", False)
            self.assertTrue(self.h.shop_state)
            self.h.on_shop_scan(revision, "画面确认打开", True)
            self.h.on_shop_scan(self.h.shop_revision, "画面确认关闭", False)
        self.assertFalse(self.h.shop_state)

    def test_unconfirmed_gold_click_expires(self):
        self.h._request_shop("金币按钮")
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面未确认商店打开", False)
        self.assertFalse(self.h.shop_state)

    def test_hidden_all_only_changes_visibility_and_state_survives(self):
        self.h.shop_manual = True
        app.Helper._sync_shop_visibility(self.h)
        self.assertTrue(self.h.shop_state)
        self.h.hidden_all = True
        app.Helper._sync_shop_visibility(self.h)
        self.assertFalse(self.h.shop_state)
        self.assertTrue(self.h.shop_manual)
        self.h.hidden_all = False
        app.Helper._sync_shop_visibility(self.h)
        self.assertTrue(self.h.shop_state)
        # P 触发的商店跟随同样不该被 Ctrl+Alt+H 清掉
        self.h.shop_manual = False
        self.h._request_shop("P 键")
        self.h.hidden_all = True
        app.Helper._sync_shop_visibility(self.h)
        self.assertFalse(self.h.shop_state)
        self.assertTrue(self.h._shop_intent)
        self.h.hidden_all = False
        app.Helper._sync_shop_visibility(self.h)
        self.assertTrue(self.h.shop_state)

    def test_repeated_poll_does_not_spam_display_hide_logs(self):
        logs = Mock()
        self.h.log = logs
        self.h.shop_manual = True
        for _ in range(5):
            app.Helper._sync_shop_visibility(self.h)
        shown = logs.call_count
        for _ in range(5):
            app.Helper._sync_shop_visibility(self.h)
        self.assertEqual(logs.call_count, shown)

    def test_manual_panel_reaches_actual_show_shop_path(self):
        self.h.side.show_shop = Mock()
        self.h.refresh = lambda: app.Helper.refresh(self.h)
        with patch.object(app.winfx, "game_rect", return_value=(0, 0, 1920, 1080)), \
                patch.object(app.winfx, "screen_rect", return_value=(0, 0, 1920, 1080)):
            self.h.shop_manual = True
            app.Helper._sync_shop_visibility(self.h)
        self.h.side.show_shop.assert_called()

    def test_p_shop_survives_window_switch_and_restores_on_return(self):
        self.h.args.demo = False
        self.h._request_shop("P 键")
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面确认打开", True)
        self.h._fg = False
        app.Helper._sync_shop_visibility(self.h)
        self.assertFalse(self.h.shop_state)
        self.assertTrue(self.h.shop_open)
        self.h._fg = True
        app.Helper._sync_shop_visibility(self.h)
        self.assertTrue(self.h.shop_state)

    def test_actual_shop_close_does_not_revive_from_held_p(self):
        def poll(p_down, t):
            with patch("app.time.monotonic", return_value=t), \
                    patch.object(app.winfx, "key_down", side_effect=lambda code: p_down and code == self.h.vk_shop), \
                    patch.object(app.winfx, "hotkey_down", return_value=False), \
                    patch.object(app.winfx, "key_hit", return_value=False), \
                    patch.object(app.winfx, "foreground_is_game", return_value=True):
                self.h.poll_keys()
        poll(True, 100.0)
        self.assertTrue(self.h.shop_state)
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面确认打开", True)
        self.assertTrue(self.h.shop_open)
        poll(True, 101.0)          # P 仍按着，但没有新的按下沿
        self.assertTrue(self.h.shop_open)
        poll(False, 102.0)
        poll(True, 103.0)          # 再次按下 P = 关闭商店
        self.assertFalse(self.h.shop_state)
        self.assertFalse(self.h.shop_open)
        poll(True, 104.0)          # 键仍按着：不能靠停留的击键状态复活
        self.assertFalse(self.h.shop_state)

    def test_manual_ctrl_alt_s_is_independent_from_shop_and_hide(self):
        def poll(manual_down):
            with patch.object(app.winfx, "hotkey_down",
                              side_effect=lambda codes: manual_down and codes == self.h.hk["manual"]), \
                    patch.object(app.winfx, "key_down", return_value=False), \
                    patch.object(app.winfx, "key_hit", return_value=False), \
                    patch.object(app.winfx, "foreground_is_game", return_value=True):
                self.h.poll_keys()
        poll(True)
        self.assertTrue(self.h.shop_manual)
        self.assertTrue(self.h.shop_state)
        poll(False)
        poll(True)                 # 再按一次才关闭手动覆盖
        self.assertFalse(self.h.shop_manual)
        self.assertFalse(self.h.shop_state)
        poll(False)
        # 真实商店关闭不应清掉手动覆盖
        self.h.shop_manual = True
        app.Helper._sync_shop_visibility(self.h)
        self.h._request_shop("P 键")
        with patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.on_shop_scan(self.h.shop_revision, "画面确认打开", True)
            self.h.on_shop_scan(self.h.shop_revision, "画面确认关闭", False)
        self.assertTrue(self.h.shop_manual)
        self.assertTrue(self.h.shop_state)

    def test_augment_ocr_resumes_after_shop_closes(self):
        state = SimpleNamespace(ocr=SimpleNamespace(ready=True), settings={"augment_ocr": True},
                                shop_open=True, _shop_intent=False)
        self.assertFalse(app.Helper._augment_ocr_allowed(state))
        state.shop_open = False
        self.assertTrue(app.Helper._augment_ocr_allowed(state))
        state._shop_intent = True
        self.assertFalse(app.Helper._augment_ocr_allowed(state))
        state._shop_intent = False
        self.assertTrue(app.Helper._augment_ocr_allowed(state))


if __name__ == "__main__":
    unittest.main(verbosity=2)
