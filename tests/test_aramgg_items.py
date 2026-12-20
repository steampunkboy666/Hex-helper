"""Offline regression for aramgg single-item priority, haidou fill, OP.GG fallback.

Run: ..\\hex-helper-release\\.venv\\Scripts\\python.exe tests\\test_aramgg_items.py
No network and no user cache writes: all mutable work happens in temporary copies.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import config  # noqa: E402
import sources  # noqa: E402
from data_source import Data, ITEM_SCHEMA  # noqa: E402

HERO = "1"
NONBOOTS = ("6653", "2503", "3116", "3031", "3089", "3153")
BOOTS = ("3006", "3020", "3047")


def item_value(games, win_rate, pick_rate, patch="16.24", **extra):
    value = {
        "num_win_games": str(int(games * win_rate)),
        "win_rate": str(win_rate),
        "num_games": str(games),
        "pick_rate": str(pick_rate),
        "source": "aramgg-client-upload",
        "region": "WORLD",
        "game_patch": patch,
        "date": "2026-12-19",
    }
    value.update(extra)
    return value


def champ(items, augments=None, trios=None, matches=None):
    return {"items": items, "augments": augments or {}, "augment_trios": trios or {},
            "matches": matches or []}


def augment(aid, games=100, win_rate=0.54):
    return {aid: {"tier": "1", "rank": "1", "num_games": str(games), "win_rate": str(win_rate),
                  "pick_rate": "0.2", "win_rate_date": "2026-12-19"}}


def build_groups(*sets_, version="16.24"):
    return {"version": version, "groups": [{
        "tags": ["AP"], "winRate": 0.52, "pickRate": 0.1, "playCount": None,
        "coreBuilds": [{"items": [{"itemId": i} for i in ids], "winRate": 0.52,
                        "pickRate": 0.1, "playCount": None, "order": n, "label": "AP", "tags": ["AP"]}
                       for n, ids in enumerate(sets_, 1)],
    }]}


def full_builds(version="16.24"):
    return build_groups(("3031", "3089", "3153"), ("6653", "2503", "3116"),
                        ("3031", "3089", "3116"), version=version)


def make_data(root):
    dest = Path(root) / "cache"
    shutil.copytree(config.CACHE_DIR, dest)
    data = Data(str(dest))
    assert data.load_cached()
    return data


def row(item_id, games, win_rate, pick_rate=0.1, low=None):
    out = {"id": item_id, "games": games, "winRate": win_rate, "pickRate": pick_rate}
    if low is not None:
        out["lowSample"] = low
    return out


class SourceAramggItemTests(unittest.TestCase):
    def test_single_item_counts_are_preserved_and_low_sample_marked(self):
        rows = sources.aramgg_items(champ({
            "6653": item_value(3851, 0.4994, 0.0175),
            "3184": item_value(1, 1.0, 0.0),
            "3006": item_value(100, 0.55, 0.2),
        }), version="16.24")
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(by_id["6653"]["games"], 3851)
        self.assertEqual(by_id["6653"]["winRate"], 0.4994)
        self.assertEqual(by_id["6653"]["pickRate"], 0.0175)
        self.assertFalse(by_id["6653"]["lowSample"])
        self.assertEqual(by_id["3184"]["games"], 1)
        self.assertEqual(by_id["3184"]["winRate"], 1.0)
        self.assertTrue(by_id["3184"]["lowSample"])
        self.assertEqual(set(by_id), {"6653", "3184", "3006"})

    def test_version_equivalence_and_wrong_patch_filtering(self):
        fixture = champ({
            "6653": item_value(100, 0.50, 0.1, patch="16.24"),
            "2503": item_value(100, 0.51, 0.1, patch="26.24"),
            "3116": item_value(100, 0.52, 0.1, patch="16.23"),
            "3031": item_value(100, 0.53, 0.1, patch=None),
        })
        for version in ("16.24", "26.24"):
            rows = sources.aramgg_items(fixture, version=version)
            self.assertEqual({row["id"] for row in rows}, {"6653", "2503"}, version)
        self.assertEqual({row["id"] for row in sources.aramgg_items(fixture, version=None)},
                         {"6653", "2503", "3116", "3031"})


class DataAramggItemTests(unittest.TestCase):
    def test_primary_data_is_used_alone_when_it_is_enough(self):
        calls = []
        primary = champ({
            "6653": item_value(3000, 0.52, 0.3), "2503": item_value(2500, 0.51, 0.25),
            "3116": item_value(2000, 0.53, 0.2), "3006": item_value(1500, 0.50, 0.4),
        })
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            with patch.object(sources, "aramgg_champion", side_effect=lambda hid: primary) as get_champ, \
                    patch.object(sources, "opgg_items", side_effect=lambda *a: calls.append("opgg")), \
                    patch.object(data.haidou, "items", side_effect=lambda *a: calls.append("haidou")):
                stats = data._item_stats(HERO, build=full_builds(data.meta["version"]))
        self.assertEqual(calls, [])
        self.assertEqual(get_champ.call_count, 1)
        self.assertEqual(stats["source"], "aramgg")
        self.assertTrue(all(row["source"] == "aramgg" for row in stats["items"] + stats["boots"]))
        self.assertEqual(stats["cores"], [])

    def test_haidou_fills_only_missing_ids_without_splicing_stats(self):
        calls = []
        primary = champ({
            "6653": item_value(3851, 0.4994, 0.0175),
            "2503": item_value(4000, 0.52, 0.20),
            "3006": item_value(1000, 0.50, 0.30),
        })
        haidou = {
            "items": [
                row("6653", 999999, 0.99, 0.99),       # 主源已有：整行应保留主源值
                row("3116", 777, 0.54, 0.08),
                row("3031", 666, 0.55, 0.07),
            ],
            "boots": [row("3020", 500, 0.52, 0.10)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            with patch.object(sources, "aramgg_champion", return_value=primary), \
                    patch.object(sources, "opgg_items", side_effect=lambda *a: calls.append("opgg")), \
                    patch.object(data.haidou, "items", return_value=haidou):
                stats = data._item_stats(HERO, build=full_builds(data.meta["version"]))
        self.assertEqual(calls, [])
        by_id = {r["id"]: r for r in stats["items"]}
        self.assertEqual(by_id["6653"]["games"], 3851)
        self.assertEqual(by_id["6653"]["winRate"], 0.4994)
        self.assertEqual(by_id["6653"]["source"], "aramgg")
        self.assertEqual(by_id["3116"]["games"], 777)
        self.assertEqual(by_id["3116"]["winRate"], 0.54)
        self.assertEqual(by_id["3116"]["source"], "haidou")
        self.assertEqual(stats["source"], "aramgg+haidou")
        boots = {r["id"]: r for r in stats["boots"]}
        self.assertEqual(boots["3006"]["source"], "aramgg")
        self.assertEqual(boots["3020"]["source"], "haidou")

    def test_opgg_falls_back_for_singles_and_fills_real_trios_only(self):
        opgg = {
            "items": [row("6653", 3000, 0.52, 0.3), row("2503", 3000, 0.51, 0.25),
                      row("3116", 3000, 0.53, 0.2)],
            "boots": [row("3006", 2000, 0.50, 0.4)],
            "cores": [{"ids": ["3031", "3089", "3153"], "games": 120, "winRate": 0.56,
                       "pickRate": 0.1, "lowSample": False}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            with patch.object(sources, "aramgg_champion", side_effect=TimeoutError("主源不可用")), \
                    patch.object(data.haidou, "items", side_effect=sources.NoData("海斗榜也没有")), \
                    patch.object(sources, "opgg_items", return_value=opgg):
                stats = data._item_stats(HERO, build={"groups": []})
            self.assertEqual(stats["source"], "opgg")
            self.assertTrue(all(r["source"] == "opgg" for r in stats["items"] + stats["boots"]))
            self.assertEqual(stats["cores"][0]["ids"], ["3031", "3089", "3153"])
            data._detail[HERO] = {"version": data.meta["version"], "fetched_at": time.time(),
                                  "stale": False, "itemBuilds": [], "trios": [], "build_source": None,
                                  "itemStats": stats}
            builds = data.builds(HERO, 3)
            self.assertEqual(len(builds), 1)
            self.assertEqual(builds[0]["source"], "opgg")
            self.assertEqual([i["itemId"] for i in builds[0]["items"]], ["3031", "3089", "3153"])
            # 完整三件套只能来自真实三件套统计；单件再多也不能被拼成三件套。
            data._detail[HERO]["itemStats"] = dict(stats, cores=[])
            self.assertEqual(data.builds(HERO, 3), [])

    def test_top_items_excludes_boots_and_puts_weak_samples_last(self):
        items = [row("6653", 3000, 0.52, 0.30), row("2503", 3000, 0.51, 0.25),
                 row("3116", 3000, 0.53, 0.20), row("3031", 1, 1.0, 0.0, low=True)]
        boots = [row("3006", 4000, 0.99, 0.90, low=False)]
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            data._detail[HERO] = {
                "version": data.meta["version"], "fetched_at": time.time(), "stale": False,
                "itemBuilds": [], "trios": [],
                "itemStats": {"item_schema": ITEM_SCHEMA, "source": "aramgg",
                              "items": items, "boots": boots, "cores": []},
            }
            top = data.top_items(HERO, 3)
            self.assertEqual([r["id"] for r in top], ["3116", "6653", "2503"])
            self.assertNotIn("3006", [r["id"] for r in top])
            data._detail[HERO]["itemStats"]["items"] = items[:2] + [items[3]]
            top = data.top_items(HERO, 3)
            self.assertEqual([r["id"] for r in top], ["6653", "2503", "3031"])
            self.assertTrue(top[-1]["lowSample"])
            self.assertEqual(top[-1]["games"], 1)
            self.assertEqual(data.builds(HERO, 3), [])

    def test_ensure_detail_reuses_champ_and_never_persists_match_records(self):
        fetch_calls = []
        data_champ = champ({
            "6653": item_value(3000, 0.52, 0.3), "2503": item_value(2500, 0.51, 0.25),
            "3116": item_value(2000, 0.53, 0.2), "3006": item_value(1500, 0.50, 0.4),
        }, augments=augment("2132"), matches=[{"matchId": "SECRET-MATCH-RECORD"}])

        def get_champ(hid):
            fetch_calls.append(hid)
            return data_champ

        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            with patch.object(sources, "aramgg_champion", side_effect=get_champ), \
                    patch.object(sources, "aramgg_builds", return_value=full_builds()["groups"]), \
                    patch.object(sources, "opgg_items", side_effect=sources.NoData("不应调用")), \
                    patch.object(data.haidou, "augments", side_effect=sources.NoData("不应调用")), \
                    patch.object(data.haidou, "items", side_effect=sources.NoData("不应调用")):
                detail = data.ensure_detail(HERO)
            self.assertEqual(fetch_calls, [HERO])
            self.assertEqual(detail["aug_source"], "aramgg")
            self.assertEqual(detail["itemStats"]["source"], "aramgg")
            self.assertEqual(len(detail["itemBuilds"][0]["coreBuilds"]), 3)
            builds = data.builds(HERO, 3)
            self.assertEqual(len(builds), 3)
            self.assertTrue(all(build["source"] == "aramgg" for build in builds))
            for kind in ("aug", "build", "items"):
                path = Path(data.dir) / "detail" / ("%s_%s.json" % (kind, HERO))
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("SECRET-MATCH-RECORD", text)
                self.assertNotIn("matchId", text)

    def test_forced_haidou_isolates_aramgg_primary(self):
        build_calls = []
        haidou_aug = [{"aid": "2132", "tier": "1", "rank": 1, "winRate": 0.54, "pickRate": 0.2,
                      "playCount": 100, "lowSample": False, "perf": None}]
        haidou_items = {"items": [row("6653", 3000, 0.52, 0.3), row("2503", 3000, 0.51, 0.25),
                                  row("3116", 3000, 0.53, 0.2)],
                        "boots": [row("3006", 2000, 0.50, 0.4)]}
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            with patch.object(sources, "aramgg_champion", side_effect=TimeoutError("模拟主源故障")), \
                    patch.object(sources, "aramgg_builds",
                                 side_effect=lambda *a: build_calls.append("html")), \
                    patch.object(data.haidou, "augments", return_value=haidou_aug), \
                    patch.object(data.haidou, "items", return_value=haidou_items), \
                    patch.object(sources, "opgg_items", side_effect=sources.NoData("opgg 无数据")):
                detail = data.ensure_detail(HERO)
        self.assertEqual(build_calls, [])
        self.assertEqual(detail["aug_source"], "haidou")
        self.assertEqual(detail["itemStats"]["source"], "haidou")
        self.assertTrue(all(r["source"] == "haidou" for r in detail["itemStats"]["items"]))

    def test_old_or_unknown_build_groups_do_not_block_opgg_trios(self):
        primary = champ({
            "6653": item_value(3000, 0.52, 0.3), "2503": item_value(2500, 0.51, 0.25),
            "3116": item_value(2000, 0.53, 0.2), "3006": item_value(1500, 0.50, 0.4),
        })
        opgg = {"items": [row("3031", 900, 0.60, 0.1)], "boots": [],
                "cores": [{"ids": ["3031", "3089", "3153"], "games": 120, "winRate": 0.56,
                           "pickRate": 0.1, "lowSample": False}]}
        for old_version in ("16.23", None):
            with self.subTest(old_version=old_version), tempfile.TemporaryDirectory() as tmp:
                data = make_data(tmp)
                build = full_builds("16.23")
                if old_version is None:
                    build.pop("version", None)
                calls = []
                with patch.object(sources, "aramgg_champion", return_value=primary), \
                        patch.object(sources, "opgg_items",
                                     side_effect=lambda *a: calls.append("opgg") or opgg), \
                        patch.object(data.haidou, "items", side_effect=lambda *a: calls.append("haidou")):
                    stats = data._item_stats(HERO, build=build)
                self.assertEqual(calls, ["opgg"])
                self.assertEqual(stats["source"], "aramgg")
                self.assertEqual(stats["cores"][0]["ids"], ["3031", "3089", "3153"])
                self.assertTrue(all(route["source"] == "aramgg" for route in stats["items"]))

    def test_haidou_fill_threshold_ignores_low_sample_and_unknown_items(self):
        cases = [
            ("two_one_game_rows", {
                "6653": item_value(3000, 0.52, 0.3),
                "2503": item_value(1, 1.0, 0.0),
                "3116": item_value(1, 1.0, 0.0),
                "3006": item_value(1500, 0.50, 0.4),
            }),
            ("unknown_item", {
                "6653": item_value(3000, 0.52, 0.3),
                "999999": item_value(3000, 0.60, 0.3),
                "2503": item_value(1, 1.0, 0.0),
                "3006": item_value(1500, 0.50, 0.4),
            }),
        ]
        haidou = {"items": [row("3031", 1000, 0.55, 0.1), row("3089", 1000, 0.54, 0.1)],
                  "boots": []}
        for name, primary_items in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                data = make_data(tmp)
                calls = []
                with patch.object(sources, "aramgg_champion", return_value=champ(primary_items)), \
                        patch.object(sources, "opgg_items",
                                     side_effect=lambda *a: calls.append("opgg")), \
                        patch.object(data.haidou, "items",
                                     side_effect=lambda *a: calls.append("haidou") or haidou):
                    stats = data._item_stats(HERO, build=full_builds(data.meta["version"]))
                self.assertEqual(calls, ["haidou"], name)
                by_id = {r["id"]: r for r in stats["items"]}
                self.assertEqual(by_id["3031"]["source"], "haidou", name)
                self.assertEqual(stats["source"], "aramgg+haidou", name)

    def test_only_same_version_cores_are_retained_in_new_cache(self):
        cores = [{"ids": ["3031", "3089", "3153"], "games": 120, "winRate": 0.56,
                  "pickRate": 0.1, "lowSample": False}]
        primary = champ({
            "6653": item_value(3000, 0.52, 0.3), "2503": item_value(2500, 0.51, 0.25),
            "3116": item_value(2000, 0.53, 0.2), "3006": item_value(1500, 0.50, 0.4),
        })
        for cached_version, expected in (("16.23", []), ("16.24", cores), ("26.24", cores)):
            with self.subTest(cached_version=cached_version), tempfile.TemporaryDirectory() as tmp:
                data = make_data(tmp)
                path = Path(data.dir) / "detail" / ("items_%s.json" % HERO)
                cached = {"item_schema": ITEM_SCHEMA, "version": cached_version,
                          "fetched_at": time.time() - 10 ** 6, "source": "opgg",
                          "items": [row("3031", 1000, 0.55, 0.1)], "boots": [], "cores": cores}
                path.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                with patch.object(sources, "aramgg_champion", return_value=primary), \
                        patch.object(sources, "opgg_items", side_effect=sources.NoData("不应调用")), \
                        patch.object(data.haidou, "items", side_effect=sources.NoData("不应调用")):
                    stats = data._item_stats(HERO, build=full_builds(data.meta["version"]))
                self.assertEqual(stats["cores"], expected, cached_version)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["cores"], expected, cached_version)

    def test_mixed_source_label_is_displayable(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
        self.assertEqual(data.source_label("aramgg+haidou"), "aramgg.com + 海斗榜")
        self.assertEqual(data.source_label("haidou+opgg"), "海斗榜 + OP.GG")

    def test_shop_source_legend_shows_mixed_sources(self):
        from PySide6.QtWidgets import QApplication, QLabel
        import ui

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            data._detail[HERO] = {
                "version": data.meta["version"], "fetched_at": time.time(), "stale": False,
                "itemBuilds": [], "trios": [], "build_source": None,
                "augmentsByRarity": {}, "allAugmentsByRarity": {},
                "itemStats": {
                    "item_schema": ITEM_SCHEMA, "source": "aramgg+haidou",
                    "items": [dict(row("6653", 3000, 0.52, 0.3), source="aramgg"),
                              dict(row("2503", 3000, 0.51, 0.25), source="aramgg"),
                              dict(row("3116", 3000, 0.53, 0.2), source="aramgg")],
                    "boots": [dict(row("3006", 2000, 0.50, 0.4), source="haidou")],
                    "cores": [],
                },
            }
            settings = config.Settings()
            settings.v.update(shop_display_mode="original", ui_scale=1.0)
            panel = ui.SidePanel(ui.Ctx(data, ui.ImageLoader(str(data.dir)), settings))
            try:
                panel.show_shop(HERO, [], 0, (0, 0, 1920, 1080))
                app.processEvents()
                text = "\n".join(label.text() for label in panel.frame.findChildren(QLabel))
                self.assertIn("单件装备：aramgg.com + 海斗榜", text)
            finally:
                panel.dismiss()

    def test_old_item_cache_is_visible_offline_and_refreshes_to_new_schema(self):
        old_schema = ITEM_SCHEMA - 1
        old = {"item_schema": old_schema, "version": "16.24", "fetched_at": time.time(),
               "source": "haidou", "boots": [], "cores": [],
               "items": [row("6653", 3000, 0.52, 0.3), row("2503", 3000, 0.51, 0.25),
                         row("3116", 3000, 0.53, 0.2)]}
        fresh = champ({
            "6653": item_value(3851, 0.52, 0.3), "2503": item_value(3501, 0.51, 0.25),
            "3116": item_value(3001, 0.53, 0.2), "3006": item_value(2000, 0.50, 0.4),
        }, augments=augment("2132"))
        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            path = Path(data.dir) / "detail" / ("items_%s.json" % HERO)
            path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            detail = data.ensure_detail(HERO, offline=True)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["itemStats"]["item_schema"], old_schema)
            self.assertEqual(detail["itemStats"]["source"], "haidou")
            self.assertTrue(detail["stale"])
            self.assertTrue(data.detail_stale(HERO))
            with patch.object(sources, "aramgg_champion", return_value=fresh), \
                    patch.object(sources, "aramgg_builds", return_value=full_builds()["groups"]):
                detail = data.ensure_detail(HERO)
            self.assertEqual(detail["itemStats"]["item_schema"], ITEM_SCHEMA)
            self.assertEqual(detail["itemStats"]["source"], "aramgg")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["item_schema"], ITEM_SCHEMA)
            self.assertFalse(detail["stale"])

    def test_new_page_without_builds_is_not_fetched_again_and_old_cache_survives(self):
        calls = []
        old = {"source": "aramgg", "version": "16.23", "fetched_at": time.time() - 10 ** 6,
               "groups": full_builds()["groups"]}

        def no_builds(hid):
            calls.append(hid)
            raise sources.NoBuilds("该版本没有流派")

        with tempfile.TemporaryDirectory() as tmp:
            data = make_data(tmp)
            path = Path(data.dir) / "detail" / ("build_%s.json" % HERO)
            path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            offline = data._builds(HERO, offline=True)
            with patch.object(sources, "aramgg_builds", side_effect=no_builds):
                first = data._builds(HERO)
                second = data._builds(HERO)
        self.assertEqual(calls, [HERO])
        self.assertEqual(offline["groups"], old["groups"])
        self.assertIsNone(first)
        self.assertIsNone(second)


if __name__ == "__main__":
    unittest.main(verbosity=2)
