"""简洁/详细强化面板在 80% 与 140% 缩放时必须有可观察的尺寸差，紧凑时已选仍可见。"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel
import advisor
import config
import ui
from data_source import Data

q = QApplication.instance() or QApplication([])


def make_case():
    data = Data(config.CACHE_DIR)
    assert data.load_cached()
    hid = data.hero_by_alias("Yone") or next(iter(data.meta["summary"]))
    data.ensure_detail(hid, offline=True)
    rows = advisor.best_augments(data, hid)
    options = [entry["aid"] for _, group in rows for entry in group][:4]
    assert len(options) >= 3
    chosen = options[:2]
    ev = advisor.evaluate_offer(data, hid, options, chosen)
    assert ev["chosen"], ev
    return data, hid, ev


class OfferCompactLayoutTests(unittest.TestCase):
    def test_scales_and_chosen_are_visible_in_simple_and_detailed_modes(self):
        data, hid, ev = make_case()
        settings = config.Settings()
        # 有足够侧边高度时，调大应同时增大面板和字号。
        settings.v.update(ui_scale=1.0, offer_scale=1.0, region_chosen=True, panel_top=0.06, panel_bottom=0.86)
        panel = ui.SidePanel(ui.Ctx(data, ui.ImageLoader(config.CACHE_DIR), settings))
        rect = (0, 0, 2048, 1152)
        with patch.object(ui, "logical_game",
                          return_value=({"dpr": 1.25, "native": rect, "logical": rect}, rect)), \
                patch.object(ui.SidePanel, "_present", lambda self: None):
            for mode in ("simple", "detailed"):
                settings.v["offer_display_mode"] = mode
                observed = []
                for scale in (0.8, 1.4):
                    settings.v["offer_scale"] = scale
                    panel._refit = False
                    panel._fit = 1.0
                    panel._offer_compact = False
                    panel.show_offer(hid, ev, rect)
                    texts = [w.text() for w in panel.frame.findChildren(QLabel)]
                    self.assertTrue(any("已选" in t for t in texts), (mode, scale, texts[:5]))
                    observed.append((panel.frame.width(), panel.ctx.S(14)))
                (small_w, small_u), (large_w, large_u) = observed
                self.assertGreater(large_w, small_w, (mode, observed))
                self.assertGreater(large_u, small_u, (mode, observed))

    def test_each_offer_mode_keeps_card_details_visible_after_enlarging(self):
        data, hid, ev = make_case()
        settings = config.Settings()
        settings.v.update(
            ui_scale=1.0, offer_display_mode="detailed", aug_notes=True,
            panel_top=0.06, panel_bottom=0.58,
        )
        options = []
        for row in ev["options"]:
            options.append(dict(
                row, combo_info={"others": ["组合选项"], "have": [], "winRate": 0.55, "games": 20},
                follow=[{"name": "后续选择", "rarity": 0}],
                note={
                    "styles": ["测试路线"], "links": ["联动说明"], "warn": "",
                    "build": {"label": "推荐套路", "items": ["测试装备"], "winRate": 0.52},
                },
            ))
        self.assertGreaterEqual(len(options), 4)
        panel = ui.SidePanel(ui.Ctx(data, ui.ImageLoader(config.CACHE_DIR), settings))
        try:
            for w, h, dpr in ((1920, 1080, 1.0), (1024, 576, 1.25)):
                rect = (0, 0, w, h)
                screen = {"x": 0, "y": 0, "w": w, "h": h, "dpr": dpr, "avail": rect}
                with patch.object(ui, "logical_game", return_value=(screen, rect)), \
                        patch("winfx.overlay_style"), patch("winfx.raise_topmost"):
                    for mode in ("simple", "detailed"):
                        settings.v["offer_display_mode"] = mode
                        score = "综合" if mode == "simple" else "单项"
                        for count in (3, 4):
                            for scale in (1.0, 1.1, 1.4, 1.8, 1.0):
                                with self.subTest(mode=mode, rect=rect, scale=scale, options=count):
                                    settings.v["offer_scale"] = scale
                                    panel.show_offer(hid, dict(ev, options=options[:count]), rect)
                                    cards = [child for child in panel.frame.findChildren(ui.QFrame)
                                             if child.objectName() == "opt"]
                                    self.assertEqual(len(cards), count)
                                    for card in cards:
                                        labels = card.findChildren(QLabel)
                                        text = "\n".join(label.text() for label in labels)
                                        for marker in ("胜率", score, "组合选项", "适配", "联动说明", "测试装备", "后续选择"):
                                            self.assertIn(marker, text)
                                        for label in labels:
                                            self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                                    self.assertLessEqual(panel.y() + panel.height(), round(h * settings["panel_bottom"]))
        finally:
            panel.dismiss()


if __name__ == "__main__":
    unittest.main(verbosity=2)
