# -*- coding: utf-8 -*-
"""国服「罪恶快感」(1322) / 「罪恶快感！」(3004) 名称碰撞的离线回归测试。

覆盖：
- 有中文/英文叹号（含 OCR 把叹号分成单独词）时识别为 3004；
- 无叹号时保留原槽位为待确认占位，不挤掉其他卡、不弄错位置；
- 同排同时出现无叹号与有叹号两张时可区分；
- 台服「狂躁！」「大鬧一場」和法师短标题识别不受影响；
- 主匹配与标题补识别都保留叹号；
- 展示用轻量 Data 代理给出占位名称、黄金稀有度、无图标，不污染缓存；
- 待确认槽位点击、降级点击和补记均不自动记录；
- 18 级五杀乐队额外快速 OCR 只在首次实际升到 18 级时触发一次。
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import vision
from data_source import norm


class FakeData:
    """最小强化名录，供 vision 与 advisor 的离线路径使用。"""

    def __init__(self, pairs, region="CN", rarity=None):
        self.region = region
        self._by_id = {}
        self._names = {}
        for aid, name in pairs:
            self._by_id[str(aid)] = name
            self._names.setdefault(norm(name), str(aid))
        self._rarity = dict(rarity or {})

    def augment_names(self):
        return self._names

    def augment(self, aid):
        aid = str(aid)
        if aid not in self._by_id:
            return None
        return {"name": self._by_id[aid], "rarity": self._rarity.get(aid, 1),
                "desc": "", "icon": None, "enabled": True}

    def augment_name(self, aid):
        return self._by_id.get(str(aid), "#%s" % aid)

    def ensure_detail(self, hid, offline=False):
        return None

    def summary(self, hid):
        return None

    def trios(self, hid):
        return []

    def item(self, iid):
        return None

    def is_boots(self, iid):
        return False


CN = FakeData([
    ("1322", "罪恶快感"),
    ("3004", "罪恶快感！"),
    ("1001", "泰坦的坚决"),
    ("2003", "升级：献祭"),
    ("2001", "小心手雷！"),
])
TW = FakeData([
    ("1322", "狂躁！"),
    ("3004", "大鬧一場"),
    ("2018", "純粹 - 法師"),
    ("2087", "大法師"),
    ("t1", "泰坦的決意"),
    ("t2", "劍舞之心"),
], region="TW", rarity={"2018": 0, "2087": 2, "t1": 0, "t2": 0})


def line(name, x=100, y=100, w=None):
    return [(name, x, y, w or max(1, len(name)) * 40, 40)]


class VisionCollisionTest(unittest.TestCase):
    def test_cn_bang_title_is_3004_for_both_marks(self):
        for title in ("罪恶快感！", "罪恶快感!"):
            with self.subTest(title=title):
                lines = [line(title, 100, 100, 250), line("泰坦的坚决", 600, 100, 200)]
                got = vision.find_augments(CN, lines, 1000, 200)
                self.assertEqual([h["aid"] for h in got], ["3004", "1001"])

    def test_cn_separate_ocr_bang_token_is_3004(self):
        for bang in ("！", "!"):
            with self.subTest(bang=bang):
                lines = [[("罪恶快感", 100, 100, 160, 40), (bang, 260, 100, 30, 40)],
                         line("泰坦的坚决", 600, 100, 200)]
                got = vision.find_augments(CN, lines, 1000, 200)
                self.assertEqual([h["aid"] for h in got], ["3004", "1001"])

    def test_cn_plain_title_keeps_its_own_pending_slot(self):
        lines = [line("泰坦的坚决", 100, 100, 200), line("罪恶快感", 500, 100, 160),
                 line("升级：献祭", 800, 100, 200)]
        got = vision.find_augments(CN, lines, 1000, 200)
        self.assertEqual([h["aid"] for h in got],
                         ["1001", vision.CN_PENDING_AID, "2003"])
        self.assertAlmostEqual(got[0]["cx"], 0.2, places=3)
        self.assertAlmostEqual(got[1]["cx"], 0.58, places=3)
        self.assertAlmostEqual(got[2]["cx"], 0.9, places=3)

    def test_cn_same_row_bang_and_plain_are_distinguishable(self):
        cases = (("罪恶快感！", "罪恶快感", ["3004", vision.CN_PENDING_AID]),
                 ("罪恶快感", "罪恶快感！", [vision.CN_PENDING_AID, "3004"]))
        for first, second, expected in cases:
            with self.subTest(first=first, second=second):
                lines = [[(first, 100, 100, 250, 40), (second, 600, 100, 200, 40)]]
                got = vision.find_augments(CN, lines, 1000, 200)
                self.assertEqual([h["aid"] for h in got], expected)
                self.assertLess(got[0]["cx"], got[1]["cx"])

    def test_other_cn_bang_names_keep_matching(self):
        lines = [line("小心手雷！", 100, 100, 200), line("泰坦的坚决", 600, 100, 200)]
        got = vision.find_augments(CN, lines, 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["2001", "1001"])

    def test_tw_bang_names_and_mage_short_title_unaffected(self):
        lines = [line("狂躁！", 100, 100, 150), line("大鬧一場", 600, 100, 200)]
        got = vision.find_augments(TW, lines, 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["1322", "3004"])
        self.assertNotIn(vision.CN_PENDING_AID, [h["aid"] for h in got])

        mage_lines = [line("泰坦的決意", 100, 100, 200), line("法師", 500, 100, 80),
                      line("劍舞之心", 800, 100, 200)]
        got = vision.find_augments(TW, mage_lines, 1200, 200)
        self.assertEqual([h["aid"] for h in got], ["t1", "2018", "t2"])

    def test_title_reread_preserves_bang_or_pending(self):
        self.assertEqual(vision._match_name(CN, "罪恶快感！"), ("3004", True))
        self.assertEqual(vision._match_name(CN, "罪恶快感!"), ("3004", True))
        self.assertEqual(vision._match_name(CN, "罪恶快感"), (vision.CN_PENDING_AID, False))
        self.assertEqual(vision._match_name(CN, "罪恶快敢！"), ("3004", False))
        self.assertEqual(vision._match_name(CN, "罪恶快敢"), (vision.CN_PENDING_AID, False))

    def test_title_recovery_fills_missing_slot(self):
        from PIL import Image

        class FakeOCR:
            def __init__(self, text):
                self.text = text

            def recognize(self, path, timeout=10):
                return [[(self.text, 0, 0, 10, 10)]] if self.text else []

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "band.png")
            Image.new("L", (1000, 200), 30).save(path)
            base = [{"aid": "1", "cx": 0.27, "cy": 0.5},
                    {"aid": "2", "cx": 0.73, "cy": 0.5}]
            got = vision.recover_missing(FakeOCR("罪恶快感！"), CN, path, base, 1000, 200)
            self.assertEqual([h["aid"] for h in got], ["1", "3004", "2"])
            self.assertAlmostEqual(got[1]["cx"], 0.5)
            got = vision.recover_missing(FakeOCR("罪恶快感"), CN, path, base, 1000, 200)
            self.assertEqual([h["aid"] for h in got],
                             ["1", vision.CN_PENDING_AID, "2"])
            self.assertAlmostEqual(got[1]["cx"], 0.5)


class OfferDisplayTest(unittest.TestCase):
    def test_pending_slot_uses_proxy_without_cache_pollution(self):
        offer = [{"aid": "3004", "cx": 0.25, "cy": 0.4},
                 {"aid": vision.CN_PENDING_AID, "cx": 0.5, "cy": 0.4},
                 {"aid": "1001", "cx": 0.75, "cy": 0.4}]
        h = SimpleNamespace(
            args=SimpleNamespace(demo=True), phase="InProgress", cards=[],
            cs=SimpleNamespace(isVisible=lambda: False, dismissed=False),
            hidden_all=False, live={"items": [], "gold": 1000}, _fg=True, hero_id=None,
            offer=offer, offer_hidden=False, overview_manual=False, chosen=[], _sig=None,
            side=SimpleNamespace(equipment_locked=True, show_offer=Mock(),
                                 receive=Mock(), dismiss=Mock()),
            settings={"show_offer_panel": True, "show_champ_select": False,
                      "show_shop_panel": False},
            data=CN, shop_state=False,
        )
        self.assertIsNone(CN.augment(vision.CN_PENDING_AID))
        names_before = dict(CN.augment_names())
        with patch.object(app.winfx, "screen_rect", return_value=(0, 0, 1920, 1080)):
            app.Helper.refresh(h)
        h.side.show_offer.assert_called_once()
        ev = h.side.show_offer.call_args.args[1]
        self.assertEqual([o["aid"] for o in ev["options"]],
                         ["3004", vision.CN_PENDING_AID, "1001"])
        pending = ev["options"][1]
        self.assertEqual(pending["name"], app.CN_PENDING_NAME)
        self.assertEqual(pending["rarity"], 1)
        self.assertEqual(pending["rname"], "黄金")
        self.assertIsNone(pending["icon"])
        self.assertEqual(pending["source"], "none")
        self.assertIsNone(pending["final"])
        self.assertFalse(pending.get("best"))
        self.assertIsNone(pending.get("order"))
        self.assertEqual(app._offer_augment_name(CN, vision.CN_PENDING_AID), app.CN_PENDING_NAME)
        self.assertIsNone(CN.augment(vision.CN_PENDING_AID))
        self.assertEqual(CN.augment_names(), names_before)
        self.assertNotIn(app.CN_PENDING_NAME, CN.augment_names())


RECT = (0, 0, 1920, 1080)


class PendingClickTest(unittest.TestCase):
    def helper(self, aids=("3004", vision.CN_PENDING_AID, "1001")):
        h = SimpleNamespace(
            offer=[{"aid": a, "cx": x, "cy": 0.4} for a, x in zip(aids, (0.3, 0.5, 0.7))],
            chosen=[], _chosen_confirmed=set(), _offer_click=None, last_click=None,
            last_card_click=None, offer_t0=90, _maybe=None,
            CARD_Y=app.Helper.CARD_Y, REROLL_Y=app.Helper.REROLL_Y, HIDE_Y=app.Helper.HIDE_Y,
            log=Mock(), toast=SimpleNamespace(say=Mock()),
            data=SimpleNamespace(augment_name=lambda a: a),
        )
        h.click_zone = lambda r, c: app.Helper.click_zone(h, r, c)
        return h

    def test_bound_click_on_pending_slot_is_not_recorded(self):
        h = self.helper()
        app.Helper.capture_offer_click(h, RECT, (960, 450, 100))
        with patch("app.time.time", return_value=102), \
                patch.object(app.winfx, "game_rect", return_value=RECT), \
                patch("app.save_chosen_record") as save:
            self.assertIsNone(app.Helper.record_choice(h))
        self.assertEqual(h.chosen, [])
        self.assertEqual(h._chosen_confirmed, set())
        save.assert_not_called()

    def test_degraded_click_on_pending_slot_is_not_recorded(self):
        h = self.helper()
        h.last_click = (960, 450, 100)        # 未捕获按下事件，走降级点击路径
        with patch("app.time.time", return_value=102), \
                patch.object(app.winfx, "game_rect", return_value=RECT):
            self.assertIsNone(app.Helper.record_choice(h))
        self.assertEqual(h.chosen, [])
        self.assertEqual(h._chosen_confirmed, set())

    def test_hide_fallback_does_not_guess_record_pending_slot(self):
        h = self.helper()
        h.last_card_click = (960, 450, 100)   # 最后点过中间待确认卡
        h.last_click = (960, 820, 100)        # 点的是“收起”按钮，触发补记路径
        with patch("app.time.time", return_value=102), \
                patch.object(app.winfx, "game_rect", return_value=RECT):
            self.assertIsNone(app.Helper.record_choice(h))
        self.assertIsNone(h._maybe)
        self.assertEqual(h.chosen, [])

    def test_other_cards_still_clickable_around_pending_slot(self):
        for x, aid in ((576, "3004"), (1344, "1001")):
            with self.subTest(aid=aid):
                h = self.helper()
                app.Helper.capture_offer_click(h, RECT, (x, 450, 100))
                with patch("app.time.time", return_value=102), \
                        patch.object(app.winfx, "game_rect", return_value=RECT):
                    self.assertEqual(app.Helper.record_choice(h), aid)
                self.assertEqual(h.chosen, [aid])
                self.assertEqual(h._chosen_confirmed, {aid})

    def test_on_offer_does_not_backfill_pending_slot(self):
        st = SimpleNamespace(
            offer=None, chosen=[], _gone=(frozenset({"older"}), time.time(), None,
                                          vision.CN_PENDING_AID),
            offer_hidden=True, offer_end=0, _offer_gen=0,
            settings={"offer_panel_secs": 0}, data=CN, log=Mock(), refresh=lambda: None,
        )
        app.Helper.on_offer(st, [{"aid": "3004", "cx": 0.3, "cy": 0.4},
                                 {"aid": "1001", "cx": 0.7, "cy": 0.4}])
        self.assertEqual(st.chosen, [])


class Level18BurstTest(unittest.TestCase):
    def test_only_first_actual_level18_transition_adds_one_fast_window(self):
        self.assertEqual(app.level_up_burst(18, 17, False), (app.LEVEL_FAST_BURST, True))
        self.assertEqual(app.level_up_burst(18, 18, True), (0, True))
        self.assertEqual(app.level_up_burst(18, None, False), (0, False))   # 重启时已 18 级
        self.assertEqual(app.level_up_burst(18, 15, False), (app.LEVEL_FAST_BURST, True))
        self.assertEqual(app.level_up_burst(18, 17, True), (app.LEVEL_NORMAL_BURST, True))

    def test_other_levels_keep_original_cadence(self):
        for lvl in (3, 7, 11, 15):
            self.assertEqual(app.level_up_burst(lvl, lvl - 1, False),
                             (app.LEVEL_FAST_BURST, False))
        for lvl in (4, 5, 16, 17):
            self.assertEqual(app.level_up_burst(lvl, lvl - 1, False),
                             (app.LEVEL_NORMAL_BURST, False))
        self.assertEqual(app.level_up_burst(3, None, False), (0, False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
