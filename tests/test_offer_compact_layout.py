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
        settings.v.update(ui_scale=1.0, offer_scale=1.0, region_chosen=True)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
