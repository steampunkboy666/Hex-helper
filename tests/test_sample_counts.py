"""Offline regression for real sample counts and low-sample handling.

Run: ..\\hex-helper-release\\.venv\\Scripts\\python.exe tests\\test_sample_counts.py
No network and no user cache writes: all mutable work happens in temporary copies.
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import advisor  # noqa: E402
import config  # noqa: E402
import haidou  # noqa: E402
import sources  # noqa: E402
import ui  # noqa: E402
from data_source import Data, ITEM_SCHEMA, is_low_sample  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "haidou_876_low_sample.json").read_text(encoding="utf-8"))
GROUPS = FIXTURE["detail"]["groups"]
APP = QApplication.instance() or QApplication([])


def haidou_payload():
    """Parse the saved public 16.24 response through the real Haidou parser."""
    with patch.object(haidou.Haidou, "current", return_value=("fixture", "16.24")), \
            patch.object(haidou.Haidou, "_cohort", return_value=GROUPS):
        h = haidou.Haidou()
        return h.augments("876", "16.24"), h.items("876", "16.24")


def make_data(tmp):
    dest = Path(tmp) / "cache"
    shutil.copytree(config.CACHE_DIR, dest)
    data = Data(str(dest))
    assert data.load_cached()
    return data


def write_detail(data, kind, hid, obj):
    path = Path(data.dir) / "detail" / ("%s_%s.json" % (kind, hid))
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


class HaidouSampleTests(unittest.TestCase):
    def test_real_values_are_preserved_and_one_game_is_marked(self):
        augs, items = haidou_payload()
        low = next(r for r in augs if r["aid"] == "1092")
        strong = next(r for r in augs if r["aid"] == "2132")
        self.assertEqual(low["playCount"], 1)
        self.assertEqual(low["winRate"], 1.0)
        self.assertEqual(low["rawWinRate"], 1.0)
        self.assertEqual(low["sampleWinRate"], 0.5302)
        self.assertTrue(low["lowSample"])
        self.assertEqual(strong["playCount"], 186661)
        self.assertFalse(strong["lowSample"])
        # 低样本排在正常样本之后，不再因 rawWinRate=100% 抢榜首。
        self.assertLess(strong["rank"], low["rank"])
        self.assertNotEqual(low["tier"], "0")
        item = next(r for r in items["items"] if r["id"] == "3184")
        self.assertEqual(item["games"], 1)
        self.assertEqual(item["winRate"], 0.0)
        self.assertEqual(item["sampleWinRate"], 0.516)
        self.assertTrue(item["lowSample"])

    def test_hero_summary_keeps_real_games_and_low_sample(self):
        board = {
            "meta": {"appearances": 1000, "updatedAt": "2026-12-19T09:44:49Z"},
            "heroEntries": [
                {"championId": 876, "games": 1, "winRate": 0.5302,
                 "rawWinRate": 1.0, "lowSample": True},
                {"championId": 22, "games": 900, "winRate": 0.5200,
                 "rawWinRate": 0.5200, "lowSample": False},
            ],
        }
        with patch.object(haidou.Haidou, "current", return_value=("fixture", "16.24")), \
                patch.object(haidou, "board_snapshot", return_value=board):
            rows, version, updated = haidou.Haidou().summary()
        self.assertEqual(version, "16.24")
        self.assertEqual(updated, "2026-12-19")
        self.assertEqual(rows["876"]["games"], 1)
        self.assertTrue(rows["876"]["lowSample"])
        self.assertGreater(rows["876"]["rank"], rows["22"]["rank"])

    def test_games_one_without_low_sample_field_is_derived(self):
        groups = copy.deepcopy(GROUPS)
        for row in groups["kGold"]:
            if row["id"] == "1092":
                row.pop("lowSample", None)
            if row["id"] == "2132":
                row.pop("lowSample", None)
        with patch.object(haidou.Haidou, "current", return_value=("fixture", "16.24")), \
                patch.object(haidou.Haidou, "_cohort", return_value=groups):
            rows = haidou.Haidou().augments("876", "16.24")
        low = next(r for r in rows if r["aid"] == "1092")
        strong = next(r for r in rows if r["aid"] == "2132")
        self.assertEqual(low["playCount"], 1)
        self.assertTrue(low["lowSample"])
        self.assertFalse(strong["lowSample"])


class HaidouBoardPathTests(unittest.TestCase):
    @staticmethod
    def board(generation="GEN", patch="16.24", snapshot_id=None, games=1):
        return {
            "meta": {
                "queue": 2400, "patch": patch,
                "snapshotId": snapshot_id or generation,
                "appearances": 1000, "updatedAt": "2026-12-19T09:44:49Z",
            },
            "heroEntries": [
                {"championId": 876, "games": games, "winRate": 0.5302,
                 "rawWinRate": 1.0 if games == 1 else 0.5302, "lowSample": games == 1},
                {"championId": 22, "games": 900, "winRate": 0.52,
                 "rawWinRate": 0.52, "lowSample": False},
            ],
        }

    def test_new_board_path_is_preferred(self):
        calls = []

        def fake_read(url):
            calls.append(url)
            return self.board()

        with patch.object(haidou.Haidou, "current", return_value=("GEN", "16.24")), \
                patch.object(haidou, "read", side_effect=fake_read):
            rows, version, _ = haidou.Haidou().summary()
        self.assertEqual(calls, [haidou.BASE + "/GEN/views/board-v1/16.24/board.json"])
        self.assertEqual(version, "16.24")
        self.assertEqual(rows["876"]["games"], 1)
        self.assertTrue(rows["876"]["lowSample"])

    def test_new_404_falls_back_to_old_board_path(self):
        calls = []

        def fake_read(url):
            calls.append(url)
            if "/views/board-v1/" in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return self.board()

        with patch.object(haidou.Haidou, "current", return_value=("GEN", "16.24")), \
                patch.object(haidou, "read", side_effect=fake_read):
            rows, _, _ = haidou.Haidou().summary()
        self.assertEqual(len(calls), 2)
        self.assertIn("/views/board-v1/16.24/board.json", calls[0])
        self.assertEqual(calls[1], haidou.BASE + "/GEN/16.24/board.json?hero-ranking=all-v2&role-display=coverage-v1")
        self.assertEqual(rows["22"]["games"], 900)

    def test_new_other_http_error_does_not_fall_back(self):
        calls = []

        def fake_read(url):
            calls.append(url)
            raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)

        with patch.object(haidou.Haidou, "current", return_value=("GEN", "16.24")), \
                patch.object(haidou, "read", side_effect=fake_read):
            with self.assertRaises(urllib.error.HTTPError):
                haidou.Haidou().summary()
        self.assertEqual(len(calls), 1)

    def test_wrong_snapshot_is_rejected_on_new_and_old_paths(self):
        def bad_new(url):
            return self.board(snapshot_id="WRONG")

        calls = []

        def wrapped_new(url):
            calls.append(url)
            return bad_new(url)

        with patch.object(haidou.Haidou, "current", return_value=("GEN", "16.24")), \
                patch.object(haidou, "read", side_effect=wrapped_new):
            with self.assertRaises(ValueError):
                haidou.Haidou().summary()
        self.assertEqual(len(calls), 1)  # 错误快照不能偷偷回退

        def bad_old(url):
            if "/views/board-v1/" in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return self.board(snapshot_id="WRONG")

        with patch.object(haidou.Haidou, "current", return_value=("GEN", "16.24")), \
                patch.object(haidou, "read", side_effect=bad_old):
            with self.assertRaises(ValueError):
                haidou.Haidou().summary()


class SourceParserTests(unittest.TestCase):
    def test_aramgg_summary_keeps_games_and_ranks_low_sample_last(self):
        raw = [
            {"championId": "876", "tier": 1, "winRate": 1.0, "pickRate": 0.2,
             "numGames": 1, "version": "16.24", "date": "2026-12-19"},
            {"championId": "22", "tier": 2, "winRate": 0.53, "pickRate": 0.1,
             "numGames": 1000, "version": "16.24", "date": "2026-12-19"},
        ]
        with patch.object(sources, "http_get", return_value=json.dumps(raw)):
            summary, version, updated = sources.aramgg_summary()
        self.assertEqual(version, "16.24")
        self.assertEqual(updated, "2026-12-19")
        self.assertEqual(summary["876"]["games"], 1)
        self.assertTrue(summary["876"]["lowSample"])
        self.assertEqual(summary["22"]["games"], 1000)
        self.assertFalse(summary["22"]["lowSample"])
        self.assertLess(summary["22"]["rank"], summary["876"]["rank"])

    def test_aramgg_and_opgg_mark_low_sample_without_changing_counts(self):
        champ = {"augments": {
            "1092": {"tier": "2", "rank": "3", "num_games": "1", "win_rate": "1.0",
                     "pick_rate": "0.0", "win_rate_date": "2026-12-19"},
            "2132": {"tier": "1", "rank": "1", "num_games": "186661", "win_rate": "0.5413",
                     "pick_rate": "0.1963", "win_rate_date": "2026-12-19"},
        }, "augment_trios": {
            "1092:2132:1373": {"num_games": "1", "win_rate": "1.0"},
            "2132:1373:1390": {"num_games": "200", "win_rate": "0.58"},
        }}
        rows = sources.aramgg_augments("876", champ)
        low = next(r for r in rows if r["aid"] == "1092")
        self.assertEqual(low["games"], 1)
        self.assertEqual(low["winRate"], 1.0)
        self.assertTrue(low["lowSample"])
        trios = sources.aramgg_trios(champ)
        self.assertTrue(trios[0]["lowSample"] is False)
        self.assertEqual(trios[-1]["games"], 1)
        self.assertTrue(trios[-1]["lowSample"])

        page = ('{"children":"装备"}]}]'
                '{"ids":[3184],"pick_rate":50.0,"play":"1","win_rate":100.0}'
                '{"children":"核心装备"}]}]'
                '{"ids":[3031,3006,1001],"pick_rate":10.0,"play":"2","win_rate":50.0}'
                '{"children":"鞋子"}]}]'
                '{"ids":[3006],"pick_rate":80.0,"play":"100","win_rate":55.0}')
        with patch.object(sources, "_get_hero", return_value=page), \
                patch.object(sources, "decode_rsc", side_effect=lambda text: text):
            parsed = sources.opgg_items("lillia")
        self.assertEqual(parsed["items"][0]["games"], 1)
        self.assertTrue(parsed["items"][0]["lowSample"])
        self.assertEqual(parsed["cores"][0]["games"], 2)
        self.assertTrue(parsed["cores"][0]["lowSample"])
        self.assertEqual(parsed["boots"][0]["games"], 100)
        self.assertFalse(parsed["boots"][0]["lowSample"])


class DataSampleTests(unittest.TestCase):
    def test_best_augments_and_followups_prefer_normal_samples(self):
        augs, _ = haidou_payload()
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            write_detail(data, "aug", "876", {
                "source": "haidou", "version": data.meta["version"],
                "fetched_at": time.time(), "entries": augs,
                "trios": [
                    {"ids": ["1092", "2132", "1373"], "winRate": 1.0, "games": 1},
                    {"ids": ["2132", "1373", "1390"], "winRate": 0.58, "games": 200},
                ],
            })
            detail = data.ensure_detail("876", offline=True)
            self.assertIsNotNone(detail)
            gold = {str(x["augmentId"]): x for x in detail["allAugmentsByRarity"]["gold"]}
            self.assertEqual(gold["1092"]["playCount"], 1)
            self.assertEqual(gold["1092"]["winRate"], 1.0)
            self.assertTrue(gold["1092"]["lowSample"])
            self.assertNotEqual(gold["1092"]["q"], 1.0)  # 用平滑后胜率参与排序/评分
            top = [x["augmentId"] for x in detail["augmentsByRarity"]["gold"]]
            self.assertLess(top.index(2132), top.index(1092))

            rows = advisor.best_augments(data, "876", 5)
            low_in_best = [(name, r["aid"], r["play"]) for name, group in rows
                           for r in group if r.get("low_sample")]
            self.assertEqual(low_in_best, [])

            cand = advisor.rate_augment(data, "876", "2132")
            self.assertFalse(cand["low_sample"])
            follow = advisor.followups(data, "876", cand, [], set(), n=5)
            self.assertEqual([f["aid"] for f in follow if f.get("low_sample")], [])
            # 真实候选仍完整保留，并带低样本标记与真实场次。
            offer = advisor.evaluate_offer(data, "876", ["1092", "2132"], [])
            low_opt = next(o for o in offer["options"] if o["aid"] == "1092")
            self.assertTrue(low_opt["low_sample"])
            self.assertEqual(low_opt["play"], 1)
            self.assertEqual(low_opt["wr"], 1.0)
            # 低样本组合不再产生组合加分；正常组合仍可用。
            bonus_low, info_low = advisor.combo_bonus(data, "876", low_opt, [])
            self.assertEqual(bonus_low, 0.0)
            self.assertIsNone(info_low)
            bonus_strong, info_strong = advisor.combo_bonus(
                data, "876", advisor.rate_augment(data, "876", "2132"), [])
            self.assertGreater(bonus_strong, 0.0)
            self.assertFalse(info_strong["lowSample"])

    def test_old_cache_without_low_sample_flag_is_derived(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            write_detail(data, "aug", "876", {
                "source": "haidou", "version": data.meta["version"],
                "fetched_at": time.time(), "trios": [],
                "entries": [{
                    "aid": "1092", "tier": "2", "rank": 1, "winRate": 1.0,
                    "pickRate": 0.0, "playCount": 1, "perf": None,
                }],
            })
            detail = data.ensure_detail("876", offline=True)
            entry = detail["allAugmentsByRarity"]["gold"][0]
            self.assertTrue(entry["lowSample"])
            self.assertEqual(entry["playCount"], 1)
            self.assertEqual(entry["winRate"], 1.0)
            self.assertLess(entry["q"], 1.0)

    def test_item_and_core_fallbacks_do_not_displace_strong_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            hid = "876"
            items = [
                {"id": "6653", "pickRate": 0.8, "games": 800000, "winRate": 0.5324},
                {"id": "2503", "pickRate": 0.7, "games": 700000, "winRate": 0.526},
                {"id": "3116", "pickRate": 0.6, "games": 600000, "winRate": 0.53},
                {"id": "3184", "pickRate": 0.0, "games": 1, "winRate": 1.0, "lowSample": True},
            ]
            cores = [
                {"ids": ["3153", "6673", "3031"], "pickRate": 0.2, "games": 100, "winRate": 0.55},
                {"ids": ["3153", "6673", "3091"], "pickRate": 0.1, "games": 80, "winRate": 0.54},
                {"ids": ["3153", "6673", "3033"], "pickRate": 0.1, "games": 1, "winRate": 1.0,
                 "lowSample": True},
            ]
            data._detail[hid] = {
                "version": data.meta["version"], "fetched_at": time.time(), "stale": False,
                "itemBuilds": [], "trios": [],
                "itemStats": {"item_schema": ITEM_SCHEMA, "source": "haidou",
                              "items": items, "boots": [], "cores": cores},
            }
            top = data.top_items(hid, 3)
            self.assertEqual(set(r["id"] for r in top), {"6653", "2503", "3116"})
            self.assertNotIn("3184", [r["id"] for r in top])
            # 正常样本不足时才补低样本，且放在最后、保留真实值。
            data._detail[hid]["itemStats"]["items"] = items[:2] + [items[3]]
            top = data.top_items(hid, 3)
            self.assertEqual([r["id"] for r in top], ["6653", "2503", "3184"])
            self.assertTrue(top[-1]["lowSample"])
            self.assertEqual(top[-1]["games"], 1)
            strong_builds = data.builds(hid, 2)
            self.assertEqual(len(strong_builds), 2)
            self.assertTrue(all(not b["lowSample"] for b in strong_builds))
            all_builds = data.builds(hid, 3)
            self.assertEqual(len(all_builds), 3)
            self.assertFalse(all_builds[0]["lowSample"])
            self.assertFalse(all_builds[1]["lowSample"])
            self.assertTrue(all_builds[2]["lowSample"])
            self.assertEqual(all_builds[2]["playCount"], 1)
            # 新抓到的 OP.GG 核心若只有低样本，不覆盖缓存里的强样本。
            merged = data._merge_cores(
                [{"ids": ["3153", "6673", "3033"], "pickRate": 0.1, "games": 1,
                  "winRate": 1.0, "lowSample": True}],
                [{"ids": ["3153", "6673", "3031"], "pickRate": 0.2, "games": 100,
                  "winRate": 0.55}])
            self.assertEqual(merged[0]["games"], 100)
            self.assertFalse(merged[0]["lowSample"])

    def test_version_change_clears_details_and_ocr_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            # 现有旧详情文件没有 version，离线仍可用，但不能当新鲜数据。
            _, cached, fresh = data._cached_file("aug", "777", lambda source: 10 ** 9)
            self.assertTrue(cached)
            self.assertFalse(fresh)
            detail = data.ensure_detail("777", offline=True)
            self.assertIsNotNone(detail)
            self.assertTrue(data.augment_names())
            data._set_meta(dict(data.meta, version="16.25"))
            self.assertIsNone(data.detail_cached("777"))
            self.assertIsNone(data._aug_names)
            self.assertTrue(data.augment_names())

    def test_offline_old_detail_displays_but_needs_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)

            def age_and_version(version=None, item_schema=None):
                for kind in ("aug", "build", "items"):
                    path = Path(data.dir) / "detail" / ("%s_777.json" % kind)
                    obj = json.loads(path.read_text(encoding="utf-8"))
                    obj["fetched_at"] = time.time()
                    if version is None:
                        obj.pop("version", None)
                    else:
                        obj["version"] = version
                    if kind == "items" and item_schema is not None:
                        obj["item_schema"] = item_schema
                    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

            # 无版本号但 fetched_at 很新：离线仍能显示，不能伪装成当前版本的详情。
            age_and_version()
            detail = data.ensure_detail("777", offline=True)
            self.assertIsNotNone(detail)
            self.assertIsNone(detail["version"])
            self.assertTrue(detail["stale"])
            self.assertTrue(data.detail_stale("777"))

            # 旧版本 16.23 文件 + 当前 meta 16.24，同样需要刷新。
            age_and_version("16.23", ITEM_SCHEMA)
            data._set_meta(dict(data.meta, version="16.24"))
            data._detail.clear()
            detail = data.ensure_detail("777", offline=True)
            self.assertIsNotNone(detail)
            self.assertIsNone(detail["version"])
            self.assertTrue(detail["stale"])
            self.assertTrue(data.detail_stale("777"))

            # 全部分项版本一致且 item_schema 当前时才标记为新鲜。
            age_and_version("16.24", ITEM_SCHEMA)
            data._detail.clear()
            detail = data.ensure_detail("777", offline=True)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["version"], "16.24")
            self.assertFalse(detail["stale"])
            self.assertFalse(data.detail_stale("777"))

    def test_patch24_is_memory_only_and_reapplied_after_version_change(self):
        calls = []

        def apply_catalog(meta, region):
            calls.append((meta.get("version"), region))
            result = copy.deepcopy(meta)
            result["augments"] = dict(result.get("augments") or {})
            result["augments"]["424242"] = {
                "name": "patch24-test", "rarity": 0, "desc": "", "enabled": True,
            }
            return result

        fake = types.ModuleType("patch24")
        fake.apply_catalog = apply_catalog
        with patch.dict(sys.modules, {"patch24": fake}):
            with tempfile.TemporaryDirectory() as tmp:
                data = make_data(tmp)
                base = json.loads(Path(data.meta_path).read_text(encoding="utf-8"))
                # load_cached 应用内存补丁；磁盘 meta 必须保持原样。
                self.assertIn("424242", data.meta["augments"])
                disk = json.loads(Path(data.meta_path).read_text(encoding="utf-8"))
                self.assertNotIn("424242", disk["augments"])
                self.assertTrue(data.ensure_detail("777", offline=True))
                self.assertTrue(data.augment_names())
                before = len(calls)
                data._set_meta(dict(data.meta, version="16.25"))
                self.assertIsNone(data.detail_cached("777"))
                self.assertIsNone(data._aug_names)
                self.assertEqual(data.augment("424242")["name"], "patch24-test")
                self.assertGreater(len(calls), before)
                # 从数据源重新 load 时，写盘的也是未打补丁的 meta。
                with patch.object(data, "_meta_aramgg", lambda cached: copy.deepcopy(base)):
                    data.load(force=True, log=lambda *args: None)
                disk = json.loads(Path(data.meta_path).read_text(encoding="utf-8"))
                self.assertNotIn("424242", disk["augments"])
                self.assertIn("424242", data.meta["augments"])

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(sys.modules, {"patch24": None}):
                data = make_data(tmp)
                self.assertNotIn("424242", data.meta["augments"])
                self.assertIsNotNone(data.augment("2132"))


class UISampleTests(unittest.TestCase):
    def test_ui_labels_low_sample_with_real_count(self):
        augs, _ = haidou_payload()
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            write_detail(data, "aug", "876", {
                "source": "haidou", "version": data.meta["version"],
                "fetched_at": time.time(), "entries": augs, "trios": [],
            })
            data.ensure_detail("876", offline=True)
            offer = advisor.evaluate_offer(data, "876", ["1092", "2132"], [])
            settings = config.Settings()
            settings.v.update(offer_display_mode="simple", aug_notes=True)
            panel = ui.SidePanel(ui.Ctx(data, ui.ImageLoader(str(data.dir)), settings))
            try:
                for mode in ("simple", "detailed"):
                    settings.v["offer_display_mode"] = mode
                    panel.show_offer("876", offer, (0, 0, 3840, 2160))
                    APP.processEvents()
                    text = "\n".join(label.text() for label in panel.frame.findChildren(QLabel))
                    self.assertIn("低样本", text)
                    self.assertIn("1 场", text)
                    self.assertIn("100.0%", text)
            finally:
                panel.dismiss()
            _, tail = ui.build_stats({"winRate": 1.0, "playCount": 1,
                                      "pickRate": 0.0, "lowSample": True})
            self.assertEqual(tail, "1 场 · 低样本")


class QAPublicSnapshotTest(unittest.TestCase):
    def test_qa_1624_public_best_augments_skip_one_game_rows(self):
        qdir = ROOT / "build" / "qa-1624-public"
        if not (qdir / "zh_cn.json").exists():
            self.skipTest("optional QA public snapshots not present")
        catalog = json.loads((qdir / "zh_cn.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            data.meta["version"] = "16.24"
            data.meta["augments"] = catalog
            for hid in ("777", "22", "4", "876"):
                snap = json.loads((qdir / ("%s.json" % hid)).read_text(encoding="utf-8"))
                with patch.object(haidou.Haidou, "current", return_value=("qa", "16.24")), \
                        patch.object(haidou.Haidou, "_cohort", return_value=snap["detail"]["groups"]):
                    h = haidou.Haidou()
                    entries = h.augments(hid, "16.24")
                    items = h.items(hid, "16.24")
                write_detail(data, "aug", hid, {
                    "source": "haidou", "version": "16.24", "fetched_at": time.time(),
                    "entries": entries, "trios": [],
                })
                write_detail(data, "items", hid, {
                    "item_schema": ITEM_SCHEMA, "source": "haidou", "version": "16.24",
                    "fetched_at": time.time(), "items": items["items"],
                    "boots": items["boots"], "cores": [],
                })
                data.ensure_detail(hid, offline=True)
                rows = advisor.best_augments(data, hid, 5)
                low = [(name, row["aid"], row["play"]) for name, group in rows
                       for row in group if row.get("low_sample")]
                self.assertEqual(low, [], hid)


if __name__ == "__main__":
    unittest.main(verbosity=2)
