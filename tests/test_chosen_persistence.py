"""已确认强化按“可信对局 ID + 区服”持久化，迟到 ID 不覆盖同局记录、旧 ID 不串新局。"""
import json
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
TMP = Path(__file__).resolve().parents[1] / ".tmp"
TMP.mkdir(exist_ok=True)


class ChosenPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.path = TMP / ("chosen_%d.json" % os.getpid())
        try:
            self.path.unlink()
        except OSError:
            pass
        self.patch = patch.object(app, "CHOSEN_PATH", str(self.path))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        try:
            self.path.unlink()
        except OSError:
            pass

    @staticmethod
    def state(**kw):
        data = dict(match_id=None, live={"time": 10}, _chosen_loaded_for=None,
                    settings={"region": "TW"}, chosen=[], _chosen_confirmed=set(),
                    log=Mock(), offer=None, refresh=Mock(), _gone=None,
                    _offer_click=None, _maybe=None, last_card_click=None)
        data.update(kw)
        return SimpleNamespace(**data)

    def test_atomic_round_trip(self):
        self.assertTrue(app.save_chosen_record("TW", "123", ["a", "b"]))
        record = app.load_chosen_record()
        self.assertEqual(record["region"], "TW")
        self.assertEqual(record["game_id"], "123")
        self.assertEqual(record["chosen"], ["a", "b"])
        self.assertFalse(Path(str(self.path) + ".tmp").exists())

    def test_late_id_reads_disk_before_merging_new_confirmed_choice(self):
        app.save_chosen_record("TW", "777", ["old"])
        h = self.state(match_id=None, chosen=["new"], _chosen_confirmed={"new"})
        # ID 还没到：不能把新选择写到任何 ID
        self.assertFalse(app.Helper._persist_chosen(h))
        self.assertEqual(app.load_chosen_record()["game_id"], "777")
        self.assertEqual(app.load_chosen_record()["chosen"], ["old"])
        app.Helper.on_match_id(h, "777")
        self.assertEqual(h.chosen, ["old", "new"])
        self.assertEqual(set(h._chosen_confirmed), {"old", "new"})
        self.assertEqual(app.load_chosen_record()["chosen"], ["old", "new"])

    def test_known_id_change_clears_runtime_and_never_writes_old_choices_to_new_id(self):
        app.save_chosen_record("TW", "OLD", ["old"])
        h = self.state(match_id="OLD", chosen=["old"], _chosen_confirmed={"old"})
        app.Helper.on_match_id(h, "NEW")
        self.assertEqual(h.chosen, [])
        self.assertEqual(h._chosen_confirmed, set())
        # 旧记录仍在旧 ID 下，没有被写成 NEW
        record = app.load_chosen_record()
        self.assertEqual(record["game_id"], "OLD")
        self.assertEqual(record["chosen"], ["old"])

    def test_guessed_candidates_are_not_persisted(self):
        h = self.state(match_id="777", chosen=["confirmed", "guess"],
                       _chosen_confirmed={"confirmed"})
        self.assertTrue(app.Helper._persist_chosen(h))
        self.assertEqual(app.load_chosen_record()["chosen"], ["confirmed"])

    def test_undo_is_persisted_immediately(self):
        h = self.state(match_id="777", chosen=["a", "b"], _chosen_confirmed={"a", "b"})
        app.Helper._persist_chosen(h)
        h.chosen.pop()
        h._chosen_confirmed.discard("b")
        app.Helper._persist_chosen(h)
        self.assertEqual(app.load_chosen_record()["chosen"], ["a"])

    def test_region_or_id_mismatch_does_not_restore_or_overwrite(self):
        app.save_chosen_record("TW", "777", ["old"])
        h = self.state(match_id="777", settings={"region": "CN"})
        app.Helper._maybe_restore_chosen(h)
        self.assertEqual(h.chosen, [])
        self.assertEqual(app.load_chosen_record()["region"], "TW")
        h2 = self.state(match_id="888", settings={"region": "TW"})
        app.Helper._maybe_restore_chosen(h2)
        self.assertEqual(h2.chosen, [])
        self.assertEqual(app.load_chosen_record()["game_id"], "777")

    def test_record_file_shape_is_json_object(self):
        app.save_chosen_record("CN", "42", ["x"])
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(set(data), {"region", "game_id", "chosen", "saved_at"})


class UndoPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.path = TMP / ("chosen_undo_%d.json" % os.getpid())
        try:
            self.path.unlink()
        except OSError:
            pass
        self.path_patch = patch.object(app, "CHOSEN_PATH", str(self.path))
        self.path_patch.start()
        self.save = patch.object(config.Settings, "save")
        self.save.start()
        self.h = app.Helper(q, SimpleNamespace(demo=True, minimized=False))
        self.h.refresh = lambda: None
        self.h.live = {"items": [], "gold": 0}
        self.h.phase = "InProgress"
        self.h._fg = True
        self.h.match_id = "777"
        self.h.chosen = ["a", "b"]
        self.h._chosen_confirmed = {"a", "b"}
        self.h.data.augment_name = lambda aid: str(aid)
        app.Helper._persist_chosen(self.h)

    def tearDown(self):
        self.h.quit()
        self.save.stop()
        self.path_patch.stop()
        try:
            self.path.unlink()
        except OSError:
            pass

    def test_ctrl_alt_z_undo_persists_immediately(self):
        with patch.object(app.winfx, "hotkey_down",
                          side_effect=lambda codes: codes == self.h.hk["undo"]), \
                patch.object(app.winfx, "key_down", return_value=False), \
                patch.object(app.winfx, "key_hit", return_value=False), \
                patch.object(app.winfx, "foreground_is_game", return_value=True):
            self.h.poll_keys()
        self.assertEqual(self.h.chosen, ["a"])
        self.assertEqual(app.load_chosen_record()["chosen"], ["a"])

    def test_new_game_drops_old_match_id_even_after_live_gap(self):
        app.save_chosen_record("CN", "OLD", ["old"])
        self.h.settings.v["region"] = "CN"
        self.h.match_id = "OLD"
        self.h.chosen = ["old"]
        self.h._chosen_confirmed = {"old"}
        self.h.live = {"time": 200}
        self.h.prev_time = 200
        self.h.game_no = 1
        app.Helper.on_live(self.h, {"time": 1, "alias": None, "champ_name": None, "items": [],
                                    "gold": 0, "level": 3, "mode": "KIWI", "events": []})
        self.assertIsNone(self.h.match_id)
        self.assertEqual(self.h.chosen, [])
        self.assertEqual(app.load_chosen_record()["game_id"], "OLD")


if __name__ == "__main__":
    unittest.main(verbosity=2)
