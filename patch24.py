"""26.24 ARAM: Mayhem augment text corrections (CN/TW).

The public entry point is ``apply_catalog(meta, region)``.  It returns a deep
copy of ``meta`` with only the nine verified augment descriptions below
updated; the input mapping and every nested value remain untouched.  The
patch is enabled only for 16.24 / 26.24 and their numeric hotfix suffixes on
CN or TW catalogs, and each entry is matched by both its id and its localized
official name.  Unknown regions/versions, English names, and unexpected
catalog shapes are passed through without guessing or adding entries.
"""

from __future__ import annotations

import copy
import re

__all__ = ["apply_catalog"]

_VERSION = re.compile(r"^(?:16|26)\.24(?:\.\d+)*$")

_CN_UPDATES = {
    "2134": {
        "name": "电涌力场",
        "desc": (
            "获得召唤师技能「电涌力场」。施放后生成持续10秒的区域："
            "在区域内获得40%移动速度和150技能急速，并自动发射飞弹，"
            "对敌方造成你对其造成伤害的30%。冷却时间60秒。"
        ),
    },
    "3018": {
        "name": "大腕",
        "desc": (
            "获得35%暴击伤害、10%额外攻击力和40点固定额外攻击力。"
            "你的75%攻击速度会转化为暴击伤害。"
        ),
    },
    "1001": {
        "name": "泰坦的坚决",
        "desc": (
            "在承受或造成伤害时获得层数。每8层，获得适应之力、护甲、"
            "魔法抗性、体型和韧性。"
        ),
    },
    "2143": {
        "name": "升级：焚天",
        "desc": (
            "将【焚天】对每个目标的冷却时间缩短至5秒，并且治疗你15%已损失生命值。"
            "获得500金币。"
        ),
    },
    "3060": {
        "name": "单曲红人",
        "desc": (
            "每拥有100技能急速，【指定技能】技能的伤害就会提升75%，"
            "计算时也会计入该技能栏位的技能急速，但它本身不再受益于技能急速。"
        ),
    },
    "3116": {
        "name": "将他们放倒倒倒",
        "desc": (
            "普攻和技能在命中时造成额外魔法伤害，并对敌方英雄施加层数。"
            "达到满层时消耗所有层数，触发伤害：75-275（+10%已损失生命），"
            "并基于造成的伤害回复生命。"
        ),
    },
    "3052": {
        "name": "远射天资",
        "desc": (
            "在接近最大攻击距离处打出的攻击会附带额外物理伤害攻击特效，"
            "最大距离时额外命中伤害为22%额外AD+20%AP。"
        ),
    },
    "3071": {
        "name": "黄铜爆音",
        "desc": (
            "将一个召唤师技能替换为黄铜爆音。黄铜爆音：蓄力吹响大喇叭，"
            "击退敌军并造成90-160（+80%额外AD）（+60%AP）至"
            "200-700（+125%额外AD）（+90%AP）魔法伤害。"
        ),
    },
    "2141": {
        "name": "终极九头蛇",
        "desc": (
            "在完成一个【九头蛇】装备时，获得一个提亚马特。"
            "任务：拥有【贪欲九头蛇】、【亵渎九头蛇】和【巨型九头蛇】。"
            "奖励：获得【终极九头蛇】。终极九头蛇的主动伤害："
            "对目标造成4%最大生命，对其他敌军造成7%最大生命；"
            "被动伤害：60%AD+2%最大生命。"
        ),
    },
}

_TW_UPDATES = {
    "2134": {
        "name": "高能量場域",
        "desc": (
            "獲得召喚師技能「高能量場域」。施放後生成持續10秒的區域："
            "在區域內獲得40%跑速和150技能加速，並自動發射飛彈，"
            "對敵軍造成你對其造成傷害的30%。冷卻時間60秒。"
        ),
    },
    "3018": {
        "name": "狂暴一擊",
        "desc": (
            "獲得35%暴擊傷害、10%額外物攻和40點固定額外物攻。"
            "你的75%攻速會轉化為暴擊傷害。"
        ),
    },
    "1001": {
        "name": "泰坦的決意",
        "desc": (
            "受到或造成傷害時獲得層數。每累積8層，便獲得適性之力、物防、"
            "魔防、體型和韌性。"
        ),
    },
    "2143": {
        "name": "升級突破天際",
        "desc": (
            "突破天際對每個目標的冷卻時間縮短至5秒，並治療自身15%已損失生命。"
            "獲得500金錢。"
        ),
    },
    "3060": {
        "name": "一片歌手",
        "desc": (
            "每有100技能加速，【指定技能】的傷害會提升75%，"
            "計算時也會計入該技能欄位的技能加速，但它本身不再受益於技能加速。"
        ),
    },
    "3116": {
        "name": "全面擊潰",
        "desc": (
            "普攻和技能命中時會造成額外魔法傷害，並對敵方英雄施加層數。"
            "達到滿層時消耗所有層數，觸發傷害：75-275（+10%已損失生命），"
            "並根據造成的傷害回復生命。"
        ),
    },
    "3052": {
        "name": "讓專業的來",
        "desc": (
            "在接近最大攻擊距離處打出的攻擊會附帶額外物理傷害攻擊特效，"
            "最大距離時額外命中傷害為22%額外物攻+20%魔攻。"
        ),
    },
    "3071": {
        "name": "銅管爆破",
        "desc": (
            "將一個召喚師技能替換為銅管爆破。銅管爆破：為巨型號角蓄能，"
            "擊退敵軍並造成90-160（+80%額外物攻）（+60%魔攻）至"
            "200-700（+125%額外物攻）（+90%魔攻）魔法傷害。"
        ),
    },
    "2141": {
        "name": "究極九頭蛇",
        "desc": (
            "合成一件九頭蛇道具時，獲得一把海神之斧。"
            "任務：持有狂怒九頭蛇、瀆神九頭蛇和泰坦九頭蛇。"
            "獎勵：獲得究極九頭蛇。究極九頭蛇的主動傷害："
            "對目標造成4%最大生命，對其他敵軍造成7%最大生命；"
            "被動傷害：60%物攻+2%最大生命。"
        ),
    },
}


def _applicable(meta, region):
    if region not in ("CN", "TW"):
        return False
    version = meta.get("version")
    return isinstance(version, str) and bool(_VERSION.fullmatch(version))


def apply_catalog(meta, region):
    """Return a detached catalog with the 26.24 corrections applied.

    ``meta`` may be any mapping-shaped catalog.  The returned value is always
    a deep copy when ``meta`` is a dict, so callers cannot accidentally mutate
    the original through either the top level or nested ``rules`` mappings.
    Entries are updated in place within that copy only when the entry is a
    dict, the id exists, and both the localized display name (and, on TW, the
    Chinese ``rules.name`` when present) match the official name for this
    patch.  Missing ids are never created.
    """
    if not isinstance(meta, dict):
        return meta
    result = copy.deepcopy(meta)
    if not _applicable(meta, region):
        return result

    augments = result.get("augments")
    if not isinstance(augments, dict):
        return result

    updates = _CN_UPDATES if region == "CN" else _TW_UPDATES
    for aid, update in updates.items():
        entry = augments.get(aid)
        if not isinstance(entry, dict) or entry.get("name") != update["name"]:
            continue  # id/name mismatch: leave this entry completely alone

        rules = entry.get("rules")
        if region == "TW" and isinstance(rules, dict):
            rules_name = rules.get("name")
            if rules_name is not None and rules_name != _CN_UPDATES[aid]["name"]:
                continue  # simplified-name mismatch inside TW rules

        entry["desc"] = update["desc"]
        if region == "TW" and isinstance(rules, dict):
            # TW recommendations read tags from rules, so keep its simplified
            # text aligned while preserving every other rules field.
            rules["desc"] = _CN_UPDATES[aid]["desc"]
    return result
