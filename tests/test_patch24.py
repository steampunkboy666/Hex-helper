# -*- coding: utf-8 -*-
"""26.24 海克斯强化文案补丁的离线回归测试。

覆盖 CN/TW 九个指定 ID、版本门槛、ID+简繁名称校验、TW rules 关联文案、
关键标签不新增虚假联动、跨版本无残留，以及原字典/嵌套字段不被污染。
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import advisor
import patch24


TARGET_NAMES = {
    "2134": ("电涌力场", "高能量場域"),
    "3018": ("大腕", "狂暴一擊"),
    "1001": ("泰坦的坚决", "泰坦的決意"),
    "2143": ("升级：焚天", "升級突破天際"),
    "3060": ("单曲红人", "一片歌手"),
    "3116": ("将他们放倒倒倒", "全面擊潰"),
    "3052": ("远射天资", "讓專業的來"),
    "3071": ("黄铜爆音", "銅管爆破"),
    "2141": ("终极九头蛇", "究極九頭蛇"),
}
TARGET_IDS = tuple(TARGET_NAMES)
ENGLISH_NAMES = {
    "2134": "Surge Field",
    "3018": "Big Shot",
    "1001": "Titan's Resolve",
    "2143": "Upgrade: Sundered Sky",
    "3060": "One Hit Wonder",
    "3116": "Take 'Em Down Down Down",
    "3052": "Hands Off the Talent",
    "3071": "Brass Blast",
    "2141": "Ultimate Hydra",
}

# Real 16.23 cache text, used only to make the tag-regression assertion
# independent of the new prose.
OLD_DESC_CN = {
    "2134": "在施放终极技能时，在你周围生成一个地带来提供技能急速和移动速度。在其中时，它会发射飞弹，飞弹造成相当于你造成的20%伤害。",
    "3018": "获得35%暴击伤害和25%额外攻击力。你的75%攻击速度转化为暴击伤害。",
    "1001": "在承受或造成伤害时获得层数。每7层，获得适应之力、护甲、魔法抗性、体型和韧性。",
    "2143": "将【焚天】对每个目标的冷却时间缩短至5秒，并且治疗你9%已损失生命值。获得500金币。",
    "3060": "每拥有100技能急速，【指定技能】技能的伤害就会提升75%，但它不再受益于技能急速。",
    "3116": "普攻和技能在命中时造成额外魔法伤害并对敌方英雄施加层数。在满层时，消耗所有层数，基于已损失生命值造成魔法伤害，并基于造成的伤害回复生命值。",
    "3052": "在接近最大攻击距离处打出的攻击会附带额外物理伤害攻击特效。",
    "3071": "将一个召唤师技能替换为黄铜爆音。黄铜爆音：蓄力吹响大喇叭，击退并对敌人造成魔法伤害。",
    "2141": "在完成一个【九头蛇】装备时，获得一个提亚马特。任务：拥有【贪欲九头蛇】，【亵渎九头蛇】和【巨型九头蛇】。奖励：获得【终极九头蛇】。",
}
OLD_DESC_TW = {
    "2134": "施放大絕時，生成一個區域，為你提供技能加速和跑速。在裡面時，會發射飛彈，造成等同於你20%的傷害。",
    "3018": "獲得35%暴擊傷害和25%額外物攻。75%攻速轉換為暴擊傷害。",
    "1001": "受到或造成傷害時獲得層數。每累積7層，便獲得適性之力、物防、魔防、體型和韌性。",
    "2143": "突破天際對每個目標的冷卻時間縮短至5秒，並治療自身9%已損失生命。獲得500金錢。",
    "3060": "每有 100技能加速，指定技能的傷害增加75%，但不再受益於技能加速。",
    "3116": "普攻和技能會造成額外魔法傷害，並對敵方英雄附加層數。滿層時，會消耗層數造成已損失生命的魔法傷害，並根據傷害量為你回復生命。",
    "3052": "攻擊距離如接近最大射程，會於命中時額外造成物理傷害。",
    "3071": "將一個召喚師技能替換為銅管爆破。銅管爆破：為巨型號角蓄能，擊退敵軍並對其造成魔法傷害。",
    "2141": "合成一件九頭蛇道具時，獲得一把海神之斧。任務：持有狂怒九頭蛇、瀆神九頭蛇和泰坦九頭蛇。獎勵：獲得究極九頭蛇。",
}

REQUIRED_CN = {
    "2134": ("召唤师技能", "60秒", "10秒", "40%移动速度", "150技能急速", "30%", "冷却时间"),
    "3018": ("35%暴击伤害", "10%额外攻击力", "40点", "75%攻击速度"),
    "1001": ("每8层",),
    "2143": ("冷却时间缩短至5秒", "15%已损失生命值", "500金币"),
    "3060": ("100技能急速", "75%", "技能栏位"),
    "3116": ("75-275", "+10%已损失生命", "回复生命"),
    "3052": ("22%额外AD", "20%AP", "物理伤害攻击特效"),
    "3071": ("90-160", "200-700", "125%额外AD", "90%AP", "魔法伤害"),
    "2141": ("4%最大生命", "7%最大生命", "60%AD", "2%最大生命"),
}
REQUIRED_TW = {
    "2134": ("召喚師技能", "60秒", "10秒", "40%跑速", "150技能加速", "30%", "冷卻時間"),
    "3018": ("35%暴擊傷害", "10%額外物攻", "40點", "75%攻速"),
    "1001": ("每累積8層",),
    "2143": ("冷卻時間縮短至5秒", "15%已損失生命", "500金錢"),
    "3060": ("100技能加速", "75%", "技能欄位"),
    "3116": ("75-275", "+10%已損失生命", "回復生命"),
    "3052": ("22%額外物攻", "20%魔攻", "物理傷害攻擊特效"),
    "3071": ("90-160", "200-700", "125%額外物攻", "90%魔攻", "魔法傷害"),
    "2141": ("4%最大生命", "7%最大生命", "60%物攻", "2%最大生命"),
}


def make_meta(region="CN", version="16.24", names=None):
    """Build a complete CN/TW-shaped catalog with all nine ids plus a sentinel."""
    names = names or {}
    cn = region == "CN"
    descs = OLD_DESC_CN if cn else OLD_DESC_TW
    title = "CN" if cn else "TW"
    augments = {}
    for index, aid in enumerate(TARGET_IDS):
        icon = "https://example.invalid/%s.png" % aid
        entry = {
            "name": names.get(aid, TARGET_NAMES[aid][0 if cn else 1]),
            "desc": descs[aid],
            "rarity": index % 3,
            "icon": icon,
            "enabled": True,
            "winRate": 0.50 + index / 100,
            "playCount": 100 + index,
        }
        if not cn:
            entry["rules"] = {
                "name": TARGET_NAMES[aid][0],
                "desc": OLD_DESC_CN[aid],
                "rarity": entry["rarity"],
                "icon": icon,
                "enabled": True,
            }
        augments[aid] = entry
    augments["9999"] = {
        "name": "未涉及的强化", "desc": "保持原样", "rarity": 2,
        "icon": "https://example.invalid/9999.png", "enabled": True,
        "winRate": 0.49, "playCount": 7,
    }
    return {
        "schema": 5,
        "mode_catalog": True,
        "version": version,
        "source": "test",
        "updated": "2026-12-08",
        "fetched_at": 123.0,
        "region": title,
        "augments": augments,
        "summary": {"1": {"winRate": 0.5, "rank": 1}},
        "heroes": {"1": {"title": "测试英雄"}},
        "items": {},
    }


def old_tags(meta, aid, region):
    entry = meta["augments"][aid]
    source = entry["rules"] if region == "TW" else entry
    return advisor.aug_tags(source)


def new_tags(meta, aid, region):
    entry = meta["augments"][aid]
    source = entry["rules"] if region == "TW" else entry
    return advisor.aug_tags(source)


class Patch24Tests(unittest.TestCase):
    def assert_preserved(self, before, after, aid, region):
        old = before["augments"][aid]
        new = after["augments"][aid]
        for key in ("name", "rarity", "icon", "enabled", "winRate", "playCount"):
            self.assertEqual(new[key], old[key], "%s %s changed" % (region, key))
        if region == "TW":
            self.assertIsInstance(new.get("rules"), dict)
            for key in set(old["rules"]) - {"desc"}:
                self.assertEqual(new["rules"][key], old["rules"][key], "rules.%s changed" % key)
            self.assertEqual(new["rules"]["name"], TARGET_NAMES[aid][0])

    def test_cn_updates_all_nine_and_preserves_everything_else(self):
        base = make_meta("CN", "16.24")
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "CN")
        self.assertIsNot(out, base)
        self.assertEqual(base, before)
        self.assertEqual(out["version"], before["version"])
        self.assertEqual(out["summary"], before["summary"])
        self.assertEqual(set(out["augments"]), set(before["augments"]))
        self.assertEqual(out["augments"]["9999"], before["augments"]["9999"])
        for aid in TARGET_IDS:
            with self.subTest(aid=aid):
                entry = out["augments"][aid]
                self.assertEqual(entry["name"], TARGET_NAMES[aid][0])
                self.assertNotEqual(entry["desc"], before["augments"][aid]["desc"])
                for text in REQUIRED_CN[aid]:
                    self.assertIn(text, entry["desc"])
                self.assert_preserved(before, out, aid, "CN")
        self.assertNotIn("终极技能", out["augments"]["2134"]["desc"])
        self.assertNotIn("大招", out["augments"]["2134"]["desc"])
        self.assertNotIn("每7层", out["augments"]["1001"]["desc"])

    def test_tw_updates_all_nine_and_its_simplified_rules(self):
        cn_out = patch24.apply_catalog(make_meta("CN", "16.24"), "CN")
        base = make_meta("TW", "16.24")
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "TW")
        self.assertIsNot(out, base)
        self.assertEqual(base, before)
        self.assertEqual(set(out["augments"]), set(before["augments"]))
        for aid in TARGET_IDS:
            with self.subTest(aid=aid):
                entry = out["augments"][aid]
                self.assertEqual(entry["name"], TARGET_NAMES[aid][1])
                self.assertNotEqual(entry["desc"], before["augments"][aid]["desc"])
                for text in REQUIRED_TW[aid]:
                    self.assertIn(text, entry["desc"])
                self.assertEqual(entry["rules"]["desc"], cn_out["augments"][aid]["desc"])
                self.assert_preserved(before, out, aid, "TW")
        self.assertNotIn("大絕", out["augments"]["2134"]["desc"])
        self.assertNotIn("每7層", out["augments"]["1001"]["desc"])

    def test_tags_gain_no_false_associations_and_surge_loses_ult(self):
        for region in ("CN", "TW"):
            base = make_meta(region, "16.24")
            before = copy.deepcopy(base)
            out = patch24.apply_catalog(base, region)
            for aid in TARGET_IDS:
                with self.subTest(region=region, aid=aid):
                    previous = old_tags(before, aid, region)
                    current = new_tags(out, aid, region)
                    if aid == "2134":
                        self.assertEqual(current, previous - {"大招"})
                        self.assertIn("急速", current)
                        self.assertNotIn("大招", current)
                    else:
                        self.assertEqual(current, previous)
        # Coefficients in the last three must not manufacture stat tags.
        cn = patch24.apply_catalog(make_meta("CN", "16.24"), "CN")
        self.assertEqual(new_tags(cn, "3052", "CN"), {"命中", "攻击力"})
        self.assertEqual(new_tags(cn, "3071", "CN"), {"法伤"})
        self.assertEqual(new_tags(cn, "2141", "CN"), set())
        self.assertNotIn("法强", new_tags(cn, "3052", "CN"))
        self.assertFalse({"攻击力", "法强"} & new_tags(cn, "3071", "CN"))
        self.assertFalse({"攻击力", "法强"} & new_tags(cn, "2141", "CN"))

    def test_version_gate_accepts_only_1624_2624_and_numeric_hotfixes(self):
        for version in ("16.24", "16.24.0", "16.24.1", "26.24", "26.24.1", "26.24.12"):
            with self.subTest(version=version):
                before = make_meta("CN", version)
                out = patch24.apply_catalog(before, "CN")
                self.assertIn("每8层", out["augments"]["1001"]["desc"])
        for version in ("16.23", "16.24a", "16.24.1-beta", "16.240", "16.25",
                        "17.24", "26.23", "26.25", "27.24", "16.24 ", " 16.24", "", None):
            with self.subTest(version=version):
                base = make_meta("CN", version)
                before = copy.deepcopy(base)
                out = patch24.apply_catalog(base, "CN")
                self.assertEqual(out, before)
                self.assertEqual(base, before)

    def test_unknown_regions_and_english_names_are_not_guessed(self):
        for region in ("EN", "en_US", "cn", "tw", "CN ", "TW ", "", None, "JP"):
            with self.subTest(region=region):
                base = make_meta("CN", "16.24")
                before = copy.deepcopy(base)
                out = patch24.apply_catalog(base, region)
                self.assertEqual(out, before)
                self.assertEqual(base, before)
        base = make_meta("CN", "16.24", ENGLISH_NAMES)
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "CN")
        self.assertEqual(out, before)
        self.assertEqual(base, before)

    def test_id_and_localized_name_mismatch_leaves_entry_untouched(self):
        base = make_meta("CN", "16.24")
        base["augments"]["2134"]["name"] = ENGLISH_NAMES["2134"]
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "CN")
        self.assertEqual(out["augments"]["2134"], before["augments"]["2134"])
        self.assertIn("每8层", out["augments"]["1001"]["desc"])
        self.assertEqual(base, before)

        tw = make_meta("TW", "16.24")
        tw["augments"]["3018"]["name"] = TARGET_NAMES["3018"][0]
        before_bad = copy.deepcopy(tw)
        out_tw = patch24.apply_catalog(tw, "TW")
        self.assertEqual(out_tw["augments"]["3018"], before_bad["augments"]["3018"])
        self.assertEqual(out_tw["augments"]["3018"]["rules"], before_bad["augments"]["3018"]["rules"])
        self.assertIn("每累積8層", out_tw["augments"]["1001"]["desc"])
        self.assertEqual(tw, before_bad)
        self.assertEqual(base, before)

    def test_tw_rules_name_mismatch_is_fail_closed(self):
        base = make_meta("TW", "16.24")
        base["augments"]["3052"]["rules"]["name"] = "错误名称"
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "TW")
        self.assertEqual(out["augments"]["3052"], before["augments"]["3052"])
        self.assertIn("每累積8層", out["augments"]["1001"]["desc"])
        self.assertEqual(base, before)

    def test_missing_target_is_not_added_and_unrelated_entries_are_untouched(self):
        base = make_meta("CN", "16.24")
        del base["augments"]["2141"]
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "CN")
        self.assertNotIn("2141", out["augments"])
        self.assertEqual(set(out["augments"]), set(before["augments"]))
        self.assertEqual(out["augments"]["9999"], before["augments"]["9999"])
        self.assertIn("每8层", out["augments"]["1001"]["desc"])
        self.assertEqual(base, before)

    def test_nested_fields_are_not_shared_with_the_input(self):
        base = make_meta("TW", "16.24")
        before = copy.deepcopy(base)
        out = patch24.apply_catalog(base, "TW")
        out["augments"]["2134"]["desc"] = "mutated"
        out["augments"]["2134"]["rules"]["desc"] = "mutated rules"
        out["augments"]["2134"]["rules"]["name"] = "mutated name"
        out["augments"]["9999"]["desc"] = "mutated sentinel"
        self.assertEqual(base, before)

    def test_switching_versions_has_no_residue(self):
        base = make_meta("CN", "16.24")
        first = patch24.apply_catalog(base, "CN")
        self.assertIn("每8层", first["augments"]["1001"]["desc"])
        base["version"] = "16.25"
        second = patch24.apply_catalog(base, "CN")
        self.assertEqual(second["augments"]["1001"]["desc"], OLD_DESC_CN["1001"])
        self.assertIn("每8层", first["augments"]["1001"]["desc"])
        base["version"] = "16.24"
        third = patch24.apply_catalog(base, "CN")
        self.assertIn("每8层", third["augments"]["1001"]["desc"])

    def test_real_local_caches_have_all_expected_names_and_are_not_mutated(self):
        for region, relative in (("CN", "data/cache/meta.json"),
                                 ("TW", "data/cache/TW/meta.json")):
            path = ROOT / relative
            if not path.exists():
                continue
            with self.subTest(region=region):
                base = json.loads(path.read_text(encoding="utf-8"))
                base["version"] = "16.24"
                before = copy.deepcopy(base)
                out = patch24.apply_catalog(base, region)
                self.assertEqual(base, before)
                self.assertEqual(set(out["augments"]), set(before["augments"]))
                for aid in TARGET_IDS:
                    self.assertIn(aid, out["augments"])
                    self.assertEqual(out["augments"][aid]["name"], TARGET_NAMES[aid][0 if region == "CN" else 1])
                    self.assertNotEqual(out["augments"][aid]["desc"], before["augments"][aid]["desc"])
                    for key in ("name", "icon", "rarity", "enabled"):
                        self.assertEqual(out["augments"][aid][key], before["augments"][aid][key])


if __name__ == "__main__":
    unittest.main(verbosity=2)
