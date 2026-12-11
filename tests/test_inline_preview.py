"""The console preview uses the overlay renderer and can switch to a floating window."""

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

import app
import config
import ui


def ready(previews):
    limit = time.monotonic() + 4
    while previews.loading and time.monotonic() < limit:
        QTest.qWait(20)
    assert not previews.loading and not previews.error, previews.error


if __name__ == "__main__":
    qapp = QApplication([])
    rect = (0, 0, 1920, 1080)
    screen = {"x": 0, "y": 0, "w": 1920, "h": 1080, "dpr": 1.0, "avail": rect}
    with (
        patch.object(config.Settings, "save"),
        patch.object(app.Helper, "fetch_detail_async"),
        patch.object(app.winfx, "screen_rect", return_value=rect),
        patch.object(ui, "logical_game", return_value=(screen, rect)),
    ):
        helper = app.Helper(qapp, SimpleNamespace(demo=False, minimized=False))
        try:
            assert helper.data.load_cached()
            control, previews = helper.control, helper.previews
            screenshot_dir = os.environ.get("HEX_CONSOLE_CAPTURE_DIR")
            if screenshot_dir:
                for window in (control, previews.panel, previews.toolbar):
                    window.setAttribute(Qt.WA_DontShowOnScreen)
            helper.change_setting("aug_notes", True)
            control.resize(1176, 732)
            control.show()
            control.navigation.setCurrentRow(3)
            qapp.processEvents()
            assert control.preview_rail.isVisible()
            control.preview_buttons["offer3"].click()
            ready(previews)
            assert previews.embedded and not previews.panel.isVisible()
            assert not previews.toolbar.isVisible() and not control.preview_image.pixmap().isNull()
            control.offer_zoom_slider.setValue(140)
            qapp.processEvents()
            assert helper.settings["offer_scale"] == 1.4 and control.offer_zoom.value() == 140
            content = "\n".join(w.text() for w in previews.panel.frame.findChildren(QLabel))
            assert "适配" in content and "出装" in content
            control.preview_buttons["offer4"].click()
            ready(previews)
            assert previews.embedded and previews.panel._n_opts == 4

            if screenshot_dir:
                target = Path(screenshot_dir)
                target.mkdir(parents=True, exist_ok=True)
                qapp.processEvents()
                assert control.grab().save(str(target / "海克斯推荐.png"))

            control.navigation.setCurrentRow(2)
            assert previews.kind is None
            control.preview_buttons["shop"].click()
            ready(previews)
            assert previews.embedded
            control.shop_zoom_slider.setValue(80)
            width = previews.panel.frame.width()
            control.shop_zoom.setValue(140)
            qapp.processEvents()
            assert previews.panel.frame.width() > width and control.shop_zoom_slider.value() == 140
            assert helper.settings["shop_scale"] == helper.settings["offer_scale"] == 1.4
            if screenshot_dir:
                assert control.grab().save(str(target / "出装推荐.png"))
            control.preview_float.click()
            ready(previews)
            assert not previews.embedded and previews.panel.isVisible() and previews.toolbar.isVisible()
            previews.stop()
            control.preview_buttons["shop"].click()
            ready(previews)
            control.resize(900, 640)
            ready(previews)
            assert not control.preview_rail.isVisible()
            assert not previews.embedded and previews.panel.isVisible()
        finally:
            helper.quit()
    print("PASS inline/floating previews, narrow-window fallback, independent scaling and retained detail")
