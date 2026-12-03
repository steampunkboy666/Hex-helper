"""首次启动区服选择、旧设置迁移、设置页手动切换与更新检查开关。"""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import app
import config
import ui

q = QApplication.instance() or QApplication([])
TMP = Path(__file__).resolve().parents[1] / ".tmp"


class RegionChoiceTests(unittest.TestCase):
    def setUp(self):
        self.dir = TMP / ("region_%d" % os.getpid())
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.patch = patch.object(config, "DATA_DIR", str(self.dir))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_settings(self, data):
        with open(self.dir / "settings.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    def test_fresh_install_is_not_treated_as_chosen(self):
        settings = config.Settings()
        self.assertFalse(settings["region_chosen"])
        self.assertFalse(settings.loaded)

    def test_legacy_region_and_ctrl_alt_s_migrate_without_prompt(self):
        self.write_settings({"region": "TW", "hotkeys": {"shop": "Ctrl+Alt+S"}})
        settings = config.Settings()
        self.assertTrue(settings["region_chosen"])
        self.assertEqual(settings["region"], "TW")
        self.assertEqual(settings["hotkeys"]["shop"], "TAB")
        self.assertEqual(settings["hotkeys"]["manual"], "Ctrl+Alt+S")

    def test_remembered_region_stays_chosen(self):
        self.write_settings({"region": "CN", "region_chosen": True})
        settings = config.Settings()
        self.assertTrue(settings["region_chosen"])

    def test_prompt_decision_is_once_and_ignores_default(self):
        self.assertTrue(app.needs_region_choice({"region": "CN", "region_chosen": False}))
        self.assertFalse(app.needs_region_choice({"region": "CN", "region_chosen": True}))
        self.assertFalse(app.needs_region_choice({"region": "CN", "region_chosen": False}, demo=True))

    def test_settings_page_exposes_both_regions_manual_key_and_update_toggle(self):
        settings = config.Settings()
        settings.v["region_chosen"] = True
        ctl = ui.ControlWindow(settings, settings["hotkeys"])
        self.assertIn("国服", ctl.region_combo.itemText(0))
        self.assertIn("台服", ctl.region_combo.itemText(1))
        self.assertIn("manual", ctl.shortcut_editors)
        self.assertIn("check_update", ctl.option_checks)
        self.assertFalse(ctl.option_checks["check_update"].isChecked())
        changes = []
        ctl.setting_changed.connect(lambda key, value: changes.append((key, value)))
        ctl.region_combo.setCurrentIndex(1)
        self.assertIn(("region", "TW"), changes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
