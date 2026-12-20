"""多数据源、地区目录和本地缓存。"""
import json
import os
import re
import threading
import time

from haidou import Haidou
import sources as S
import taiwan
from webutil import http_get, parse_module  # noqa: F401  (其他模块从这里导入)

SCHEMA = 5
CACHE_TTL = 6 * 3600
DETAIL_TTL = 12 * 3600
RARITY_KEYS = ("silver", "gold", "prismatic")  # augment.rarity 0/1/2
SOURCE_NAMES = {"aramgg": "aramgg.com", "haidou": "海斗榜", "opgg": "OP.GG", "douhun": "douhunwiki.cn"}
LOW_SAMPLE_GAMES = 20
ITEM_SCHEMA = 4


def is_low_sample(row):
    """低样本判定：优先使用数据源明确给出的 lowSample，旧缓存按真实场次补齐。
    只影响排序/标注，不会把缺失场次改写成任何数字。"""
    if row.get("lowSample") is not None:
        return bool(row["lowSample"])
    games = row.get("games", row.get("playCount"))
    try:
        return 0 < int(games) < LOW_SAMPLE_GAMES
    except (TypeError, ValueError):
        return False


def norm(text):
    """名称归一化：去空白和标点，便于 OCR 文本与数据库名称比对。"""
    return re.sub(r"[\s·:：!！?？。.,，、\-—_~～'\"“”‘’()（）\[\]【】《》]", "", text or "")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, obj):
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


class Data:
    def __init__(self, cache_dir, region="CN"):
        self.region = region
        if region == "TW":
            cache_dir = os.path.join(cache_dir, "TW")
        self.dir = cache_dir
        os.makedirs(os.path.join(cache_dir, "detail"), exist_ok=True)
        self.meta_path = os.path.join(cache_dir, "meta.json")
        self.meta = {}
        self._detail = {}
        self._aug_names = None
        self._down = {}
        self.haidou = Haidou()
        self._lock = threading.Lock()
        self._patch_lock = threading.Lock()
        self._patch_key = None
        self._local = threading.local()   # 单次取数内复用 champ 解析结果，不保存完整对局记录
        self.refreshing = set()   # 正在联网更新的英雄 id（界面据此显示“更新中…”）；"meta" 表示榜单

    # ------------------------------------------------------------ 基础数据
    def _is_down(self, name):
        if name.startswith(("aramgg", "haidou")) and os.environ.get("ARAM_FORCE_OPGG"):  # 仅测试用：模拟 aramgg 不可用
            return True
        return time.time() < self._down.get(name, 0)

    def _mark_down(self, name, secs=300):
        self._down[name] = time.time() + secs  # 短时间内不再反复请求已失败的源

    def source_label(self, source=None):
        key = source or self.meta.get("source")
        if not key:
            return "?"
        if "+" in key:
            return " + ".join(SOURCE_NAMES.get(part, part) for part in key.split("+"))
        return SOURCE_NAMES.get(key, "?")

    def load_cached(self):
        """只读本地缓存（不联网、不管多旧）：第二次起启动时先用它立刻显示，联网更新放到后台。"""
        cached = _read(self.meta_path)
        if cached and cached.get("schema") == SCHEMA and cached.get("summary"):
            self._set_meta(cached)
            self._apply_patch()
            return True
        return False

    def _set_meta(self, meta):
        """替换内存 meta；版本变化时丢弃旧版本的详情和 OCR 名称索引。"""
        old = getattr(self, "meta", None) or {}
        if old and not S.versions_equal(old.get("version"), (meta or {}).get("version")):
            with self._lock:
                self._detail.clear()
        self.meta = meta
        self._aug_names = None
        self._patch_key = None

    def _apply_patch(self):
        """按需应用可选的 patch24 目录补丁；只作用内存，不写回 meta.json。"""
        meta = getattr(self, "meta", None)
        if not isinstance(meta, dict) or not meta:
            return meta
        key = (id(meta), meta.get("version"), meta.get("fetched_at"), self.region)
        if getattr(self, "_patch_key", None) == key:
            return meta
        try:
            import patch24
        except Exception:  # 模块尚未生成/导入失败时保持原 meta；本版本只探测一次
            self._patch_key = key
            return meta
        fn = getattr(patch24, "apply_catalog", None)
        if not callable(fn):
            self._patch_key = key
            return meta
        try:
            with self._patch_lock:
                if getattr(self, "_patch_key", None) == key:
                    return self.meta
                result = fn(meta, self.region)
                if isinstance(result, dict):
                    self.meta = result
                self._patch_key = (id(self.meta), self.meta.get("version"),
                                   self.meta.get("fetched_at"), self.region)
                self._aug_names = None
                return self.meta
        except Exception:  # 补丁失败不影响原有数据
            self._patch_key = key
            return meta

    def meta_age(self):
        """榜单数据距上次联网获取过了多少秒（没有数据时为无穷大）。"""
        return time.time() - self.meta["fetched_at"] if self.meta.get("fetched_at") else float("inf")

    def meta_stale(self):
        return self.meta_age() >= CACHE_TTL or not self.meta.get("mode_catalog")

    def load(self, force=False, log=print):
        cached = _read(self.meta_path)
        if cached and cached.get("schema") != SCHEMA:
            cached = None
        age = (time.time() - cached.get("fetched_at", 0)) if cached else 1e18
        if cached and cached.get("mode_catalog") and not force and age < CACHE_TTL:
            self._set_meta(cached)
            self._apply_patch()
            return
        self._down.clear()
        errors, meta = [], None
        for name, fn in (("aramgg", self._meta_aramgg), ("haidou", self._meta_haidou),
                         ("opgg", self._meta_opgg)):
            try:
                log("正在从 %s 更新数据…" % SOURCE_NAMES[name])
                meta = fn(cached)
                break
            except Exception as e:  # noqa: BLE001
                self._mark_down(name)
                errors.append("%s：%s" % (SOURCE_NAMES[name], e))
                log("%s 获取失败：%s" % (SOURCE_NAMES[name], e))
        if meta is None and cached:
            log("所有数据源失败，使用本地缓存（%s，%.0f 小时前）" % (SOURCE_NAMES.get(cached.get("source")), age / 3600))
            self._set_meta(cached)
            self._apply_patch()
            return
        if meta is None:
            raise RuntimeError("无法获取数据且没有本地缓存 —— " + "；".join(errors))
        self._set_meta(meta)
        _write(self.meta_path, meta)   # 磁盘只保存原始 meta，不能把内存补丁写进去
        self._apply_patch()

    def _common(self, cached):
        c = cached or {}
        out = []
        heroes, items = (taiwan.heroes, taiwan.items) if self.region == "TW" else (S.official_heroes, S.official_items)
        for fn, key in ((heroes, "heroes"), (items, "items")):
            try:
                out.append(fn())
            except Exception:  # noqa: BLE001
                out.append(c.get(key))
        if not out[0] or not out[1]:
            raise RuntimeError("无法获取英雄/装备基础数据（%s）" % self.region)
        try:
            cat = taiwan.augments(S.aramgg_catalog) if self.region == "TW" else S.aramgg_catalog()
        except Exception:  # noqa: BLE001
            cat = c.get("augments")
        try:
            game_catalog = S.game_augment_catalog(self.region)
        except (OSError, ValueError, KeyError, RuntimeError):
            game_catalog = c.get("augments") or {}
        merged = dict(game_catalog)
        for aid, entry in (cat or {}).items():
            merged[aid] = dict(entry, name=game_catalog.get(aid, entry)["name"])
        return out[0], out[1], merged

    def _pack(self, source, summary, version, updated, heroes, items, cat, **extra):
        summary = {k: v for k, v in summary.items() if k in heroes}
        return {"schema": SCHEMA, "mode_catalog": True, "fetched_at": time.time(), "source": source, "version": version,
                "updated": updated, "total": len(summary), "heroes": heroes, "augments": cat or {}, "items": items,
                "summary": summary, **extra}

    def _meta_aramgg(self, cached):
        if self._is_down("aramgg"):
            raise RuntimeError("已被强制禁用（测试）")
        summary, ver, upd = S.aramgg_summary()
        heroes, items, cat = self._common(cached)
        if not cat:
            raise RuntimeError("强化目录缺失")
        return self._pack("aramgg", summary, ver, upd, heroes, items, cat)

    def _meta_opgg(self, cached):
        summary, keys, ver, upd = S.opgg_summary()
        heroes, items, cat = self._common(cached)
        if not cat:
            if self.region == "TW":
                raise RuntimeError("無法取得台服增幅裝置目錄")
            cat = S.douhun_meta()[1]
        return self._pack("opgg", summary, ver, upd, heroes, items, cat, opgg_keys=keys)

    def _meta_haidou(self, cached):
        summary, version, updated = self.haidou.summary()
        heroes, items, cat = self._common(cached)
        if not summary or not cat:
            raise S.NoData("海斗榜英雄数据或强化目录缺失")
        return self._pack("haidou", summary, version, updated, heroes, items, cat)

    # ------------------------------------------------------------ 查询
    def hero(self, cid):
        return self.meta["heroes"].get(str(cid))

    def hero_by_alias(self, alias):
        a = (alias or "").lower()
        for hid, h in self.meta["heroes"].items():
            if h["alias"].lower() == a:
                return hid
        return None

    def hero_by_name(self, name):
        for hid, h in self.meta["heroes"].items():
            if name in (h["title"], h["name"]):
                return hid
        return None

    def summary(self, cid):
        return self.meta["summary"].get(str(cid))

    def augment(self, aid):
        self._apply_patch()
        return self.meta["augments"].get(str(aid))

    def augment_name(self, aid):
        a = self.augment(aid)
        return a["name"] if a else "#%s" % aid

    def item(self, iid):
        return self.meta["items"].get(str(iid))

    def augment_names(self):
        """归一化名称 → 强化 id，用于 OCR 匹配。"""
        self._apply_patch()
        if self._aug_names is None:
            self._aug_names = {}
            for aid, a in self.meta["augments"].items():
                self._aug_names.setdefault(norm(a["name"]), aid)
        return self._aug_names

    # ------------------------------------------------------------ 英雄详情（按需、带缓存、可降级）
    def _chain(self, dataset):
        """详情的尝试顺序：aramgg 优先；失败过的源 5 分钟内不再重试，恢复后自动切回。"""
        return [n for n in ("aramgg", "haidou", "opgg") if not self._is_down(n + "_" + dataset)]

    def _cached_file(self, kind, hid, ttl_for):
        path = os.path.join(self.dir, "detail", "%s_%s.json" % (kind, hid))
        c = _read(path)
        # 没有版本号（旧版缓存）或版本不一致的详情不能当新鲜数据；离线时仍可降级读取。
        fresh = (bool(c) and c.get("version") is not None
                 and S.versions_equal(c.get("version"), self.meta.get("version"))
                 and time.time() - c.get("fetched_at", 0) < ttl_for(c.get("source")))
        return path, c, fresh

    def _opgg_key(self, hid):
        keys = self.meta.get("opgg_keys") or {}
        if hid in keys:
            return keys[hid]
        kp = os.path.join(self.dir, "opgg_keys.json")
        k = _read(kp) or {}
        if not k:
            try:
                k = S.opgg_summary()[1]
                _write(kp, k)
            except Exception:  # noqa: BLE001
                k = {}
        return k.get(hid) or (self.hero(hid) or {}).get("alias", "").lower()

    def _aramgg_champ(self, hid):
        """取一次 champ 并只保留解析后的统计；同一线程短时间内复用，不持有完整对局记录。"""
        hid = str(hid)
        version = self.meta.get("version")
        hit = getattr(self._local, "aramgg", None)
        if hit and hit.get("hid") == hid and S.versions_equal(hit.get("version"), version):
            age = time.time() - hit.get("at", 0)
            if hit.get("error") and age < 5:
                if hit["error"] == "nodata":
                    raise S.NoData("英雄强化数据缺失")
                raise RuntimeError("aramgg 英雄详情请求失败")
            if not hit.get("error") and age < 60:
                return hit["data"]
        try:
            champ = S.aramgg_champion(hid)
        except (S.NoData, LookupError):
            self._local.aramgg = {"hid": hid, "version": version, "error": "nodata", "at": time.time()}
            raise
        except Exception:  # noqa: BLE001
            for name in ("aramgg_aug", "aramgg_items", "aramgg_build"):
                self._mark_down(name)
            self._local.aramgg = {"hid": hid, "version": version, "error": "failed", "at": time.time()}
            raise
        try:
            data = {"augments": S.aramgg_augments(hid, champ),
                    "trios": S.aramgg_trios(champ),
                    "items": S.aramgg_items(champ, version=version)}
        except Exception:  # noqa: BLE001
            for name in ("aramgg_aug", "aramgg_items", "aramgg_build"):
                self._mark_down(name)
            self._local.aramgg = {"hid": hid, "version": version, "error": "failed", "at": time.time()}
            raise
        self._local.aramgg = {"hid": hid, "version": version, "data": data, "at": time.time()}
        return data

    def _augment_entries(self, hid, offline=False):
        ttl = lambda src: DETAIL_TTL if src == "aramgg" else 3600  # noqa: E731
        path, cached, fresh = self._cached_file("aug", hid, ttl)
        if offline:
            return cached
        if fresh and not (cached["source"] != "aramgg" and not self._is_down("aramgg_aug") and
                          time.time() - cached["fetched_at"] > 900):
            return cached
        for src in self._chain("aug"):
            try:
                trios = []
                if src == "aramgg":
                    champ = self._aramgg_champ(hid)
                    raw, trios = champ["augments"], champ["trios"]
                    ents = [{"aid": r["aid"], "tier": r["tier"], "rank": r["rank"], "winRate": r["winRate"],
                             "pickRate": r["pickRate"], "playCount": r["games"],
                             "lowSample": is_low_sample(r), "perf": None} for r in raw]
                elif src == "opgg":
                    raw = S.opgg_augments(self._opgg_key(hid))
                    # op.gg 的梯队(0最好~5最差)才是可靠排序依据；综合分在低样本时会出现 170、0 等异常值，予以丢弃
                    ents = [{"aid": r["aid"], "tier": r["tier"] if r["pickRate"] >= 0.0005 else "5", "rank": None,
                             "winRate": None, "pickRate": r["pickRate"], "playCount": None,
                             "lowSample": False,
                             "perf": r["perf"] if 0 < r["perf"] <= 100 and r["pickRate"] >= 0.0005 else None}
                            for r in raw]
                else:
                    ents = self.haidou.augments(hid, self.meta.get("version"))
                if not ents:
                    raise S.NoData("空数据")
                out = {"source": src, "version": self.meta.get("version"),
                       "fetched_at": time.time(), "entries": ents, "trios": trios}
                _write(path, out)
                return out
            except (S.NoData, LookupError):
                continue  # 这个源没有该英雄的数据：只换下一个源，不判定源故障
            except Exception:  # noqa: BLE001
                self._mark_down(src + "_aug")
        return cached  # 全部失败：用旧缓存（可能为 None）

    def _builds(self, hid, offline=False):
        path, cached, fresh = self._cached_file("build", hid, lambda s: DETAIL_TTL)
        if offline:
            return cached
        if fresh:
            return cached
        # 联网时只把同版本的流派组当作当前数据；旧版/无版本号缓存只在离线降级时展示。
        same_cached = bool(cached) and S.versions_equal(cached.get("version"), self.meta.get("version"))
        # 新版 aramgg 英雄页已经没有“流派/核心出装”：每个版本/英雄只探测一次，旧缓存继续保留。
        absent = self._build_absent_path(hid)
        marker = _read(absent)
        if (marker and S.versions_equal(marker.get("version"), self.meta.get("version"))
                and time.time() - marker.get("checked_at", 0) < DETAIL_TTL):
            return cached if same_cached else None
        if not self._is_down("aramgg_build"):
            try:
                out = {"source": "aramgg", "version": self.meta.get("version"),
                       "fetched_at": time.time(), "groups": S.aramgg_builds(hid)}
                _write(path, out)
                try:
                    os.remove(absent)
                except OSError:
                    pass
                return out
            except S.NoData:
                # 页面正常但没有流派出装；记录负缓存，避免每次刷新都重复拉同一份 HTML。
                _write(absent, {"version": self.meta.get("version"), "checked_at": time.time()})
            except Exception:  # noqa: BLE001
                self._mark_down("aramgg_build")
        return cached if same_cached else None

    def _build_absent_path(self, hid):
        return os.path.join(self.dir, "detail", "build-absent_%s.json" % hid)

    def _clear_aramgg_cache(self):
        try:
            del self._local.aramgg
        except AttributeError:
            pass

    def _merge_cores(self, new_cores, cached_cores):
        """保留已有强核心：新抓取只有低样本时，不让它覆盖缓存里的正常样本。"""
        def normalize(rows):
            out = []
            for row in rows or []:
                item = dict(row)
                item["lowSample"] = is_low_sample(item)
                out.append(item)
            return out

        new, old = normalize(new_cores), normalize(cached_cores)
        if any(not row["lowSample"] for row in new):
            return new
        if any(not row["lowSample"] for row in old):
            return old
        return new or old

    def _add_item_rows(self, rows, source, target, seen):
        """按装备 ID 补缺；同一 ID 已存在就整行跳过，绝不把两个来源的胜率/场次拼在一起。"""
        for row in rows or []:
            item_id = str(row.get("id") or "")
            if not item_id or item_id in seen:
                continue
            item = dict(row)
            item["source"] = item.get("source") or source
            item["lowSample"] = is_low_sample(item)
            seen.add(item_id)
            target.append(item)

    @staticmethod
    def _item_source(rows):
        used = {row.get("source") for row in rows if row.get("source")}
        return "+".join(src for src in ("aramgg", "haidou", "opgg") if src in used) or None

    def _strong_single_count(self, rows):
        """足够的主源单件：可识别、非鞋、非低样本；1 场 100% 不能算作 TOP3 的补缺完成。"""
        return sum(1 for row in rows or []
                   if self.item(str(row.get("id"))) and not self.is_boots(row.get("id"))
                   and not is_low_sample(row))

    def _item_stats(self, hid, offline=False, build=None):
        """单件装备：aramgg 优先；主源不足时海斗榜按 ID 补缺，OP.GG 兜底；三件套只用真实组合。"""
        path, cached, fresh = self._cached_file("items", hid, lambda src: DETAIL_TTL)
        if offline:
            self._clear_aramgg_cache()
            return cached
        current = bool(cached) and cached.get("item_schema") == ITEM_SCHEMA
        promote = (fresh and current and "aramgg" not in str(cached.get("source") or "")
                   and not self._is_down("aramgg_items")
                   and time.time() - cached.get("fetched_at", 0) > 900)
        if fresh and current and not promote:
            self._clear_aramgg_cache()
            return cached

        version = self.meta.get("version")
        items, boots = [], []
        item_seen, boot_seen = set(), set()

        if not self._is_down("aramgg_items"):
            try:
                for row in self._aramgg_champ(hid)["items"]:
                    if self.is_boots(row["id"]):
                        self._add_item_rows([row], "aramgg", boots, boot_seen)
                    else:
                        self._add_item_rows([row], "aramgg", items, item_seen)
            except (S.NoData, LookupError):
                pass
            except Exception:  # noqa: BLE001
                self._mark_down("aramgg_items")

        # 主源的单件足够 TOP3 时只用主源；不足才向海斗榜按 ID 补缺（主源已有的 ID 不覆盖）。
        if self._strong_single_count(items) < 3 and not self._is_down("haidou_items"):
            try:
                haidou = self.haidou.items(hid, version)
            except (S.NoData, LookupError):
                pass
            except Exception:  # noqa: BLE001
                self._mark_down("haidou_items")
            else:
                self._add_item_rows(haidou.get("items"), "haidou", items, item_seen)
                self._add_item_rows(haidou.get("boots"), "haidou", boots, boot_seen)

        known_boots = {str(row["id"]) for row in boots}
        # 旧版/未知版本的流派组不能阻断本版 OP.GG 三件套；这里只认当前版本。
        build_matches = bool(build) and S.versions_equal((build or {}).get("version"), self.meta.get("version"))
        full_sets = set()
        if build_matches:
            full_sets = {frozenset(str(i["itemId"]) for i in route["items"]
                                   if self.item(i["itemId"]) and not self.is_boots(i["itemId"])
                                   and str(i["itemId"]) not in known_boots)
                         for group in build.get("groups", []) for route in group.get("coreBuilds", [])}
        need_singles = self._strong_single_count(items) < 3
        need_cores = sum(len(ids) >= 3 for ids in full_sets) < 3
        cores_new = []
        if (need_singles or need_cores) and not self._is_down("opgg_items"):
            try:
                opgg = S.opgg_items(self._opgg_key(hid))
            except S.NoData:
                opgg = {}
            except Exception:  # noqa: BLE001
                self._mark_down("opgg_items")
                opgg = {}
            if opgg:
                # OP.GG 单件只在主源+海斗榜仍不够 TOP3 时兜底；即使为三件套来访也不抢主源单件。
                if need_singles:
                    self._add_item_rows(opgg.get("items"), "opgg", items, item_seen)
                    self._add_item_rows(opgg.get("boots"), "opgg", boots, boot_seen)
                cores_new = opgg.get("cores") or []

        if not items and not boots and not cores_new:
            self._clear_aramgg_cache()
            return cached
        cached_cores = ((cached or {}).get("cores")
                        if S.versions_equal((cached or {}).get("version"), version) else None)
        out = {"item_schema": ITEM_SCHEMA, "version": version, "fetched_at": time.time(),
               "source": self._item_source(items + boots) or ("opgg" if cores_new else None),
               "items": items, "boots": boots,
               "cores": self._merge_cores(cores_new, cached_cores)}
        _write(path, out)
        self._clear_aramgg_cache()
        return out

    def _adj_wr(self, cid, r, k=100):
        """排序用胜率：场次少的向英雄整体胜率收缩（30 场 70% 不该排在 400 场 60% 前面）；界面仍显示原始胜率。"""
        base = (self.summary(cid) or {}).get("winRate") or 0.5
        return (r["winRate"] * r["games"] + base * k) / (r["games"] + k)

    def is_boots(self, iid, depth=0):
        """鞋子及其所有升级版（合成路线里含“鞋子”1001 的都算）。"""
        iid = str(iid)
        if iid == "1001" or depth > 4:
            return iid == "1001"
        return any(self.is_boots(c, depth + 1) for c in (self.item(iid) or {}).get("from", []))

    def top_items(self, cid, n=3):
        """除鞋子外胜率最高的 n 件装备。样本太少的胜率不可信：先要求选用率 ≥3% 且 ≥30 场，不够再放宽。"""
        st = (self.detail_cached(cid) or {}).get("itemStats") or {}
        boots = {str(b["id"]) for b in st.get("boots", [])}
        rows = [r for r in st.get("items", []) if str(r["id"]) not in boots and not self.is_boots(r["id"])
                and self.item(r["id"])]
        ok = []
        for min_pick, min_games in ((0.03, 30), (0.01, 15), (0, 0)):
            ok = [r for r in rows if not is_low_sample(r)
                  and r["pickRate"] >= min_pick and r["games"] >= min_games]
            if len(ok) >= n:
                break
        ok.sort(key=lambda r: -self._adj_wr(cid, r))
        if len(ok) < n:
            # 只有正常样本不足时才补低样本，且永远排在正常样本之后。
            weak = [r for r in rows if is_low_sample(r)]
            weak.sort(key=lambda r: -self._adj_wr(cid, r))
            ok = ok + weak[:n - len(ok)]
        return [dict(r, itemId=str(r["id"]), name=self.item(r["id"])["name"], icon=self.item(r["id"]).get("icon"),
                     lowSample=is_low_sample(r))
                for r in ok[:n]]

    def trios(self, cid):
        return (self.detail_cached(cid) or {}).get("trios") or []

    def ensure_detail(self, cid, offline=False):
        """获取该英雄的强化统计和出装；任何一部分失败都会尽量降级，全部没有则返回 None。
        offline=True：只用本地缓存（不管多旧，不联网），用于先把上次的数据立刻显示出来。"""
        hid = str(cid)
        with self._lock:
            hit = self._detail.get(hid)
            if hit and (offline or not self.detail_stale(hid)):
                return hit
        aug, build = self._augment_entries(hid, offline), self._builds(hid, offline)
        items = self._item_stats(hid, offline, build)
        if not aug and not build and not items:
            return None
        by_rarity = {k: [] for k in RARITY_KEYS}
        aug_source = (aug or {}).get("source")
        for e in (aug or {}).get("entries", []):
            a = self.augment(e["aid"])
            if not a or a.get("enabled") is False:
                continue
            low = is_low_sample(e)
            if e["winRate"] is not None:
                if low:
                    q = e.get("sampleWinRate")
                    if q is None:
                        games = e.get("playCount") or 0
                        q = self._adj_wr(cid, {"winRate": e["winRate"], "games": games})
                else:
                    q = e["winRate"]
            elif aug_source == "opgg":
                q = 0.9 - 0.1 * int(e["tier"] or 5) + (e["perf"] or 0) / 1000  # 梯队为主，综合分为辅
            else:
                q = 0.45
            by_rarity[RARITY_KEYS[a["rarity"] if a["rarity"] in (0, 1, 2) else 0]].append({
                "augmentId": int(e["aid"]), "tier": e["tier"], "winRate": e["winRate"], "pickRate": e["pickRate"],
                "playCount": e["playCount"], "perf": e["perf"], "rank": e["rank"], "q": q,
                "lowSample": low, "sampleWinRate": e.get("sampleWinRate"), "wins": e.get("wins")})
        top = {}
        for k, lst in by_rarity.items():
            lst.sort(key=lambda x: -x["q"])
            top[k] = sorted(lst, key=lambda x: (int(bool(x.get("lowSample"))), int(x["tier"] or 9),
                                                x["rank"] if x["rank"] else 9999, -x["q"]))[:8]
        trios = []
        for t in (aug or {}).get("trios") or []:
            item = dict(t)
            item["lowSample"] = is_low_sample(item)
            trios.append(item)
        aug_meta = aug or build or items
        parts = [p for p in (aug, build, items) if p]
        current_parts = (all(S.versions_equal(p.get("version"), self.meta.get("version")) for p in parts)
                         and (items is None or items.get("item_schema") == ITEM_SCHEMA))
        d = {"allAugmentsByRarity": by_rarity, "augmentsByRarity": top,
             "itemBuilds": (build or {}).get("groups", []),
             "itemStats": items, "trios": trios,
             "aug_source": aug_source, "build_source": (build or {}).get("source"),
             "version": self.meta.get("version") if current_parts else None,
             "date": time.strftime("%Y-%m-%d", time.localtime(aug_meta["fetched_at"])), "_ts": time.time()}
        # 这张卡片的数据是什么时候联网拿到的：取各部分里最旧的那个；超过 12 小时算“旧数据”，需要后台更新
        d["fetched_at"] = min(p["fetched_at"] for p in (aug, build, items) if p)
        d["stale"] = (time.time() - d["fetched_at"] >= DETAIL_TTL) or not current_parts
        with self._lock:
            self._detail[hid] = d
        return d

    def ensure_item_stats(self, cid):
        """单件装备/三件套统计（op.gg）还没拿到时补拿一次（写入客户端推荐页前用，否则推荐页会很单薄）。"""
        hid = str(cid)
        det = self.detail_cached(hid)
        if det is None or det.get("itemStats"):
            return bool(det)
        st = self._item_stats(hid)
        if st:
            with self._lock:
                det["itemStats"] = st
        return bool(st)

    def detail_cached(self, cid):
        return self._detail.get(str(cid))

    def detail_stale(self, cid):
        """内存里没有这个英雄的数据，或者是超过 12 小时的旧数据。"""
        det = self._detail.get(str(cid))
        return (det is None or not S.versions_equal(det.get("version"), self.meta.get("version"))
                or time.time() - det["fetched_at"] >= DETAIL_TTL
                or (det.get("itemStats") is not None and det["itemStats"].get("item_schema") != ITEM_SCHEMA))

    def _boots_ids(self, cid):
        st = (self.detail_cached(cid) or {}).get("itemStats") or {}
        return {str(b["id"]) for b in st.get("boots", [])}

    def _no_boots(self, cid, iid):
        return str(iid) not in self._boots_ids(cid) and not self.is_boots(iid)

    def builds(self, cid, limit=3):
        """完整的非鞋三件套，优先 aramgg，再以 OP.GG 补齐空缺。"""
        st = (self.detail_cached(cid) or {}).get("itemStats") or {}
        builds, seen = [], set()

        def add(ids, stats, source):
            ids = list(dict.fromkeys(str(i) for i in ids if self._no_boots(cid, i) and self.item(i)))[:3]
            key = frozenset(ids)
            if len(ids) == 3 and key not in seen:
                seen.add(key)
                builds.append({"items": [dict(self.item(i), itemId=i) for i in ids],
                               **stats, "label": f"三件套 {len(builds) + 1}", "source": source})

        detail = self.detail_cached(cid) or {}
        for row in self._aramgg_builds(cid):
            add((i["itemId"] for i in row["items"]),
                dict({k: row.get(k) for k in ("winRate", "pickRate", "playCount")}, lowSample=False),
                detail.get("build_source") or "aramgg")
        cores = [row for row in st.get("cores", [])
                 if len({i for i in row["ids"] if self._no_boots(cid, i) and self.item(i)}) >= 3]
        strong = [row for row in cores if not is_low_sample(row)]
        weak = [row for row in cores if is_low_sample(row)]
        eligible = []
        for min_pick, min_games in ((.02, 30), (.01, 15), (0, 0)):
            eligible = [row for row in strong if row["pickRate"] >= min_pick and row["games"] >= min_games]
            if len(eligible) >= max(0, limit - len(builds)):
                break
        for row in sorted(eligible, key=lambda row: -self._adj_wr(cid, row)):
            if len(builds) >= limit:
                break
            add(row["ids"], {"winRate": row["winRate"], "pickRate": row["pickRate"],
                             "playCount": row["games"], "lowSample": False}, "opgg")
        for row in sorted(weak, key=lambda row: -self._adj_wr(cid, row)):
            if len(builds) >= limit:
                break
            add(row["ids"], {"winRate": row["winRate"], "pickRate": row["pickRate"],
                             "playCount": row["games"], "lowSample": True}, "opgg")
        return builds[:limit]

    def _aramgg_builds(self, cid):
        """aramgg 的核心出装（含鞋），按选取率降序。"""
        det = self.detail_cached(cid)
        out, seen = [], set()
        for g in (det or {}).get("itemBuilds", []):
            for b in g.get("coreBuilds", []):
                out.append(b)
        out.sort(key=lambda b: -(b.get("playCount") or b.get("pickRate") or 0))
        uniq = []
        for b in out:
            sig = tuple(str(i["itemId"]) for i in b["items"])
            if sig not in seen:
                seen.add(sig)
                uniq.append(b)
        return uniq
