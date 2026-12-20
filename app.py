"""主控制器：把客户端(LCU)、对局实时数据、画面识别、快捷键和各个悬浮窗串起来。"""
import argparse
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QLockFile, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

import advisor
import config
import feedback
import gamecfg
import itemsets
import layout
import report
import selfcheck
import ui
import vision
import webutil
import winfx
from data_source import Data
from lcu import LCU, DemoLCU, LCUError
from live import DemoLive, LiveClient

ARAM_QUEUES = (450, 2400)
NON_ARAM_MODES = ("CLASSIC", "CHERRY", "TUTORIAL", "PRACTICETOOL", "TFT")  # 召唤师峡谷/斗魂/训练等不显示
logger = logging.getLogger("aram")

# 已确认强化记录：按“对局 ID + 区服”保存，重启后仍在同一局才恢复。
# 只保存点击确认过的卡片；三选一消失时靠猜测补记的候选不会写入。
CHOSEN_PATH = os.path.join(config.DATA_DIR, "chosen.json")
CN_PENDING_NAME = "罪恶快感·待确认"
PENTAKILL_LEVEL = 18
LEVEL_FAST_BURST = 25
LEVEL_NORMAL_BURST = 6


def level_up_burst(lvl, last_level, pentakill18_done):
    """等级上升时的快速 OCR 窗口 (秒, 新的 pentakill18_done)。

    3 级（开局）起每 4 级弹三选一，给 25 秒快速识别，其余升级给 6 秒。
    18 级五杀乐队会多一次能力强化选择：只在首次实际从低一级升到 18 级时
    额外给一次短时快速扫描；重启时已 18 级（last_level 为空）不触发。
    """
    if last_level is None or not lvl or lvl <= last_level:
        return 0, pentakill18_done
    secs = (LEVEL_FAST_BURST if lvl >= 3 and (lvl - 3) % 4 == 0
            else LEVEL_NORMAL_BURST)
    if lvl == PENTAKILL_LEVEL and not pentakill18_done:
        pentakill18_done = True
        secs = max(secs, LEVEL_FAST_BURST)
    return secs, pentakill18_done


def _is_pending_aid(aid):
    return str(aid) == vision.CN_PENDING_AID


def _offer_augment_name(data, aid):
    if _is_pending_aid(aid):
        return CN_PENDING_NAME
    return data.augment_name(aid)


class _OfferDataProxy:
    """只在展示路径提供待确认占位项；不读写、也不污染原数据缓存。"""

    def __init__(self, data):
        self._data = data

    def __getattr__(self, name):
        return getattr(self._data, name)

    def augment(self, aid):
        if _is_pending_aid(aid):
            return {"name": CN_PENDING_NAME, "rarity": 1, "icon": None,
                    "desc": "", "enabled": True}
        return self._data.augment(aid)

    def augment_name(self, aid):
        if _is_pending_aid(aid):
            return CN_PENDING_NAME
        return self._data.augment_name(aid)


def load_chosen_record(path=None):
    """读取本机记录；文件不存在、损坏或字段不完整时返回 None。"""
    path = path or CHOSEN_PATH
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    region, game_id = data.get("region"), data.get("game_id")
    chosen = data.get("chosen")
    if region not in ("CN", "TW") or not game_id or not isinstance(chosen, list):
        return None
    return {"region": region, "game_id": str(game_id),
            "chosen": [str(a) for a in chosen if isinstance(a, (str, int))],
            "saved_at": data.get("saved_at")}


def save_chosen_record(region, game_id, chosen, path=None):
    """原子写入：先写同目录临时文件并落盘，再用 os.replace 替换，避免半截文件。"""
    path = path or CHOSEN_PATH
    payload = {"region": region, "game_id": str(game_id),
               "chosen": [str(a) for a in chosen],
               "saved_at": time.time()}
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False



class Bus(QObject):
    phase = Signal(str)
    cards = Signal(list)
    live = Signal(object)
    offer = Signal(object)
    status = Signal(str, str, object)
    log = Signal(str)
    data_ready = Signal()
    checks = Signal(list)
    detail = Signal(str)
    shopv = Signal(str, bool)
    shop_scan = Signal(int, str, bool)
    layout = Signal(str, object, bool)
    report = Signal(object)
    match = Signal(str)


class Toast(QWidget):
    """屏幕上方的短暂提示（点击穿透）。"""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus |
                            Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setStyleSheet("QFrame{background:rgba(8,16,24,235);border:1px solid #a8863e;border-radius:10px;}")
        lay.addWidget(self.frame)
        fl = QVBoxLayout(self.frame)
        self.label = QLabel()
        self.label.setStyleSheet("color:#eef3f6;font-family:'%s';font-size:16px;background:transparent;border:none;"
                                 "padding:6px 14px;" % ui.FONT)
        fl.addWidget(self.label)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)

    def say(self, text, rect, ms=4000):
        self.label.setText(text)
        self.adjustSize()
        _, (l, t, w, h) = ui.logical_game(rect)
        self.move(int(l + (w - self.width()) / 2), int(t + 40))
        if not self.isVisible():
            self.show()
            winfx.overlay_style(int(self.winId()), click_through=True)
        self.timer.start(ms)


class Helper(QObject):
    def __init__(self, qapp, args):
        super().__init__()
        self.qapp, self.args = qapp, args
        self.settings = config.Settings()
        # 运行中的区服固定为启动时的选择；设置页切换只保存，重启后才换数据源/OCR/记录命名空间。
        self.runtime_region = self.settings["region"]
        self.data = Data(config.CACHE_DIR, self.settings["region"])
        self.bus = Bus()
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(3)
        self._fetching = set()
        self._offer_click = None
        self._offer_observed = None
        self._live_misses = 0
        self._preview_generation = 0
        self._preview_visible = False
        self._load_lock = threading.Lock()
        self._item_set_for = None          # 本次选人已写入客户端出装的英雄
        self._report_for = None            # 已出过战报的对局 gameId
        self._report_busy = False
        self.loader = ui.ImageLoader(config.CACHE_DIR)
        self.ctx = ui.Ctx(self.data, self.loader, self.settings)
        # 状态
        self.phase, self.live, self.champ_hero, self.hero_id = "None", None, None, None
        self.cards, self.offer, self.chosen = [], None, []
        self.shop_state, self.overview_manual = False, False   # 出装面板实际显示 / 强化速查
        self.shop_revision, self.shop_manual = 0, False
        # 商店物理状态与出装快捷键分开：shop_open 是画面/按键确认的“商店真的开着”，
        # _shop_intent 是刚按下 P/金币按钮、等待画面确认的打开意图；两者都不受 Ctrl+Alt+H 影响。
        self.shop_open, self._shop_intent = False, False
        self._shop_intent_at = 0.0
        self._shop_intent_from_key = False
        self._shop_escape_suppressed = False
        self._equip_hotkey_on = False
        self._shop_demo_override = False
        self.match_id = None                 # LCU gameflow/session 里的对局 ID（只作恢复键）
        self._chosen_confirmed = set()       # 点击确认过的强化 ID；猜测补记的不在此列
        self._chosen_lock = threading.Lock()
        self._chosen_loaded_for = None
        self.restart_requested = False
        self.hidden_all, self.last_click, self.prev_time = False, None, 0
        self.demo_t0 = None
        self._sig = None
        self.vq = queue.Queue()      # 主线程 → 画面线程的事件（按键/点击）
        self.offer_end, self._fg, self._seen_events = 0.0, True, set()
        self.game_no = 0             # 第几局（画面线程据此判断这局是否已量过商店位置）
        self._gone = None            # 上一次三选一消失时的 (那组强化, 时间, 当时记录的选择)
        self.ocr = vision.OcrWorker(os.path.join(config.DATA_DIR, "ocr"), self.settings["region"])
        # 窗口
        hk = self.settings["hotkeys"]
        self.control = ui.ControlWindow(self.settings, hk)
        self.tray = ui.Tray(self.control, self.quit)
        self.tray.show()
        self.cs = ui.ChampSelectWindow(self.ctx)
        self.side = ui.SidePanel(ui.Ctx(self.data, self.loader, self.settings))  # 各窗口各自按分辨率缩放
        self.side.equipment_lock_changed.connect(self.on_equipment_lock_changed)
        self.toast = Toast()
        from feature_previews import FeaturePreviews
        self.previews = FeaturePreviews(self)
        # 信号
        b = self.bus
        b.phase.connect(self.on_phase)
        b.cards.connect(self.on_cards)
        b.live.connect(self.on_live)
        b.shopv.connect(self.on_shop_verdict)
        b.shop_scan.connect(self.on_shop_scan)
        b.layout.connect(self.on_layout)
        b.offer.connect(self.on_offer)
        b.status.connect(self.control.set_status)
        b.log.connect(self.control.add_log)
        b.data_ready.connect(self.start_workers)
        b.checks.connect(self.on_checks)
        b.detail.connect(self.on_detail)
        b.report.connect(self.show_report)
        b.match.connect(self.on_match_id)
        c = self.control
        c.toggle_side.connect(self.toggle_side)
        c.scale_changed.connect(self.change_scale)
        c.preview.connect(self.preview)
        c.preview_requested.connect(self.preview_feature)
        c.refresh_data.connect(lambda: self.load_data(force=True))
        c.quit_requested.connect(self.quit)
        c.restart_requested.connect(self.restart)
        c.run_check.connect(self.run_selfcheck)
        c.export_diag.connect(self.export_diag)
        c.report_bug.connect(self.open_feedback)
        c.setting_changed.connect(self.change_setting)
        self.last_checks = []
        self.loader.loaded.connect(lambda *_: None)
        # 按键轮询
        self.hk = {k: winfx.parse_hotkey(v) for k, v in hk.items()}
        self.vk_shop = winfx.vk(self.settings["shop_key"])
        self.vk_esc, self.vk_lb, self.vk_enter = winfx.vk("ESC"), winfx.vk("LBUTTON"), winfx.vk("ENTER")
        self.chatting = False
        self.prev_keys = {}
        t = QTimer(self)
        t.timeout.connect(self.poll_keys)
        t.start(40)
        self.layout_notes = []
        self.cs.report = self.log
        ct = QTimer(self)  # 客户端被移动/改变大小后，选人窗口跟着重新摆放
        ct.timeout.connect(self.cs.follow_client)
        ct.start(1000)
        fg = QTimer(self)  # 游戏不在前台（切到别的窗口）时收起面板，回来再显示
        fg.timeout.connect(self.check_foreground)
        fg.start(400)
        if os.environ.get("ARAM_SNAP"):  # 开发调试：把自己的窗口渲染成图片（不截全屏）
            self._snap_n = {}
            st = QTimer(self)
            st.timeout.connect(self._snap)
            st.start(1500)

    def _snap(self):
        d = os.environ["ARAM_SNAP"]
        for name, w in (("cs", self.cs), ("side", self.side), ("control", self.control)):
            if w.isVisible():
                n = self._snap_n[name] = self._snap_n.get(name, 0) + 1
                w.grab().save(os.path.join(d, "%s_%02d.png" % (name, n)))

    # ------------------------------------------------------------ 日志
    def log(self, msg):
        logger.info(msg)
        self.bus.log.emit(time.strftime("%H:%M:%S ") + str(msg))

    # ------------------------------------------------------------ 数据
    def load_data(self, force=False):
        # 用过一次以后：先用上次缓存的数据立刻启动和显示，再在后台联网，有新数据再刷新界面
        if not self._load_lock.acquire(blocking=False):
            return
        if not force and not self.data.meta and self.data.load_cached():
            age, stale = self.data.meta_age(), self.data.meta_stale()
            self.log("先用本地缓存的数据（%s更新）" % ui.age_text(self.data.meta["fetched_at"]))
            if stale:
                self.data.refreshing.add("meta")   # 先标上，第一次显示就能看到“正在后台更新”
            self.bus.data_ready.emit()
            if not stale:
                self._load_lock.release()
                return
            self.log("缓存已超过 %d 小时，正在后台联网更新…" % (age // 3600))
        else:
            self.bus.status.emit("data", "正在加载数据…", None)

        def work():
            try:
                self.data.load(force=force, log=self.log)
                self.data.refreshing.discard("meta")
                self.bus.data_ready.emit()
            except Exception as e:  # noqa: BLE001
                self.log("数据加载失败：%s" % e)
                self.data.refreshing.discard("meta")
                if self.data.meta:   # 已经在用缓存：继续用，只提示更新失败
                    self.bus.data_ready.emit()
                    return
                self.bus.status.emit("data", "加载失败：%s" % e, False)
                self.run_selfcheck()
            finally:
                self._load_lock.release()
        threading.Thread(target=work, daemon=True).start()

    def start_workers(self):
        m = self.data.meta
        self.bus.status.emit("data", "%s 版 · 更新于 %s · %d 个英雄 · 来源 %s%s · 本机获取于 %s%s" % (
            m["version"], m["updated"], m["total"], self.data.source_label(),
            {"haidou": "（混合样本，区服未核验）", "opgg": "（备用梯队）"}.get(m.get("source"), ""), ui.age_text(m["fetched_at"]),
            "（正在后台更新…）" if "meta" in self.data.refreshing else ""),
            True if m.get("source") == "aramgg" else None)
        if getattr(self, "_started", False):
            self.cs.render() if self.cs.isVisible() else None
            return
        self._started = True
        for target in (self.client_loop, self.live_loop, self.vision_loop):
            threading.Thread(target=self._guard(target, restart=True), daemon=True).start()
        threading.Thread(target=self._guard(self.ocr_start), daemon=True).start()
        if self.settings["check_update"]:
            self.pool.submit(self._guard(self.check_update))
        self.refresh_shop_status()

    def check_update(self):
        """启动时查一次 GitHub 有没有新版本（只读一个公开接口，查不到也不影响使用，不会自动下载）。"""
        try:
            new = webutil.latest_release()
        except Exception as e:  # noqa: BLE001
            logger.info("检查新版本失败：%s", e)
            return
        if new:
            self.log("发现新版本 %s（当前 v%s），下载地址：%s" % (new[0], webutil.VERSION, new[1]))
            self.bus.status.emit("update", "%s|%s" % new, None)

    def _guard(self, fn, restart=False):
        """常驻线程出异常时记日志并在 2 秒后重启（以前一次异常就让整局的识别彻底停掉）。"""
        def run():
            while True:
                try:
                    fn()
                    return
                except Exception:  # noqa: BLE001
                    self.log("线程 %s 异常%s：\n%s" % (fn.__name__, "，2 秒后自动重启" if restart else "",
                                                   traceback.format_exc()))
                if not restart or self.stop.wait(2):
                    return
        return run

    # ------------------------------------------------------------ 客户端轮询（选人阶段）
    def client_loop(self):
        lcu, phase, queue_id, last, fails = None, None, None, None, 0
        include_team = self.settings["include_teammates"]
        while not self.stop.is_set():
            if lcu is None:
                lcu = DemoLCU([int(i) for i in self.data.meta["summary"]]) if self.args.demo else LCU.discover()
                if lcu is None:
                    if phase != "offline":
                        phase = "offline"
                        self.bus.status.emit("client", "未检测到英雄联盟客户端（启动客户端后自动连接）", None)
                        self.bus.phase.emit("None")
                    self.stop.wait(20 if self.live is not None else 4)
                    continue
                client_region = ""
                if not self.args.demo:
                    try:
                        locale = lcu.get("/riotclient/region-locale") or {}
                        client_region = " · " + " ".join(filter(None, (locale.get("region"), locale.get("locale"))))
                    except LCUError:
                        pass
                phase, fails = None, 0
            try:
                new = lcu.get("/lol-gameflow/v1/gameflow-phase") or "None"
                fails = 0
                if new != phase:
                    phase = new
                    self._item_set_for = None
                    self.bus.status.emit("client", "已连接%s · 当前阶段：%s" % (client_region, new), True)
                    self.bus.phase.emit(new)
                    logger.info("客户端阶段：%s", new)      # 每次阶段变化都记下（排查战报为什么没弹）
                    if new == "ChampSelect":
                        queue_id, last = None, None
                    if new in ("WaitingForStats", "PreEndOfGame", "EndOfGame"):
                        # 大乱斗结束后客户端可能停在点赞页（PreEndOfGame）就直接“再来一局”，不一定会进 EndOfGame
                        if self.settings["post_game_report"] and not self._report_busy:
                            self._report_busy = True
                            self.pool.submit(self._guard(lambda l=lcu: self.make_report(l)))
                if phase in ("ChampSelect", "InProgress"):
                    # 只从官方客户端 session 取对局标识（gameId），不读其他玩家数据。
                    need_session = (phase == "ChampSelect" and queue_id is None) or \
                                   (phase == "InProgress" and not self.match_id)
                    if need_session:
                        gs = lcu.get("/lol-gameflow/v1/session") or {}
                        gid = (gs.get("gameData") or {}).get("gameId")
                        if gid:
                            self.bus.match.emit(str(gid))
                        if phase == "ChampSelect":
                            queue_id = ((gs.get("gameData") or {}).get("queue") or {}).get("id")
                if phase == "ChampSelect":
                    sess = lcu.get("/lol-champ-select/v1/session")
                    if sess:
                        aram = self.settings["any_mode"] or sess.get("benchEnabled") or queue_id in ARAM_QUEUES \
                            or sess.get("benchChampions")
                        cands = candidates(sess, self.settings["include_teammates"]) if aram else []
                        if cands and cands != last:
                            last = cands
                            self.bus.cards.emit(cands)  # 先显示卡片（榜单数据已在本地），详情在后台并发获取
                            for cid, _ in cands:
                                self.fetch_detail_async(cid)
                        mine = next((str(c) for c, t in cands if t == "mine"), None)
                        if mine and mine != self._item_set_for and self.settings["import_item_set"]:
                            self._item_set_for = mine
                            self.pool.submit(self._guard(lambda l=lcu, h=mine: self.write_item_set(l, h)))
            except LCUError as e:
                fails += 1
                if fails < 4:  # 客户端在游戏中偶尔响应慢：保留凭据直接重试，不要重新发现（会启动 PowerShell）
                    self.stop.wait(5 if self.live is not None else 2)
                    continue
                self.log("与客户端的连接断开：%s" % e)
                lcu, phase, fails = None, None, 0
                if self.live is None:
                    self.bus.phase.emit("None")
                self.stop.wait(10 if self.live is not None else 3)
                continue
            # 对局中只需要偶尔看一眼阶段；选人阶段才需要 1 秒一次
            self.stop.wait(1 if phase in ("ChampSelect", "Lobby", "Matchmaking", "ReadyCheck") or self.live is None else 5)

    def on_equipment_lock_changed(self):
        if self.side.equipment_locked and self.settings["shop_trigger_mode"] == "press":
            self._shop_until = time.monotonic() + max(1, int(self.settings["shop_auto_hide_secs"]))
        else:
            self._shop_until = 0.0
        self._equip_hotkey_on = (time.monotonic() < self._shop_until) if self.settings["shop_trigger_mode"] == "press" else self._equip_hotkey_on
        self._sig = None
        Helper._sync_shop_visibility(self)

    def change_setting(self, key, val):
        """控制台里改了显示/功能开关：保存并立即重画。"""
        self.settings.set(key, val)
        if key == "overlay_safe":
            self.side.set_safe_mode(val)
            self.previews.panel.set_safe_mode(val)
        self.control.refresh_home_settings(self.settings)
        if key == "region":
            # 区服影响数据源、译名和 OCR 语言，运行中不半切换；保存选择，重启后生效。
            self.settings.set("region_chosen", True)
            self.log("区服已保存：%s（重启程序后生效，选择已保留）" % self.region_label(val))
            self.bus.status.emit("data", "区服已保存为%s，重启程序后生效" % self.region_label(val), None)
            self.toast.say("区服已保存：%s。重启 Hex Helper 后生效。" % self.region_label(val),
                           winfx.game_rect() or winfx.screen_rect(), 5000)
            self._sig = None
            self.refresh()
            return
        if key in ("hotkeys", "shop_trigger_mode"):
            self._shop_until = 0.0
            self._equip_hotkey_on = False
            self.set_shop(False, "按住快捷键")
        if key == "shop_auto_hide_secs" and getattr(self, "_shop_until", 0) > time.monotonic():
            self._shop_until = time.monotonic() + max(1, int(val))
        if key in ("shop_trigger_mode", "shop_auto_hide_secs"):
            self.refresh_shop_status()
        if key == "hotkeys":
            self.hk = {k: winfx.parse_hotkey(v) for k, v in val.items()}
            self.prev_keys = {}
            self._equip_hotkey_on = False
            self.set_shop(False, "按住快捷键")
            self.refresh_shop_status()
        if key == "check_update" and val:
            self.pool.submit(self._guard(self.check_update))
        if key == "offer_panel_secs" and self.offer:
            self._offer_gen = getattr(self, "_offer_gen", 0) + 1
            self.offer_hidden = False
            if int(val) > 0:
                gen = self._offer_gen
                QTimer.singleShot(int(val) * 1000, lambda: self.hide_offer_panel(gen))
        if key == "champ_expand_mode":
            self.cs.details_expanded = False
            self.cs.expanded_hero = None
        if key == "import_item_set" and not val:
            self._item_set_for = None
        self.log("设置已保存：%s = %s" % (key, val))
        self._sig = None
        if key.startswith("shop_") and self._preview_visible and self.side.isVisible() and self.side._mode == "shop":
            self.side._last()
        if key in ("offer_scale", "offer_display_mode", "aug_notes") and self._preview_visible and self.side.isVisible() and self.side._mode in ("offer", "ov"):
            self.side._last()
        if key in ("preset", "aug_notes", "show_champ_select", "champ_expand_mode") and self.cs.isVisible():
            self.cs.render()
        Helper._sync_shop_visibility(self)
        self.refresh()
        self.previews.refresh(key)

    @staticmethod
    def region_label(region):
        return "台服 · 繁體中文" if region == "TW" else "国服 · 简体中文"

    def make_report(self, lcu):
        """对局结束：读赛后统计，算大腿分，交给界面画战报。客户端刚进结算页时数据可能还没准备好，重试几次。"""
        try:
            block = None
            for _ in range(15):             # 结算数据最多等 30 秒
                if self.stop.is_set() or not self.settings["post_game_report"]:
                    return
                try:
                    block = lcu.get("/lol-end-of-game/v1/eog-stats-block")
                except LCUError:
                    block = None
                if block and block.get("teams") and block.get("gameId") != self._report_for:
                    break
                self.stop.wait(2)
        finally:
            self._report_busy = False
        if block:   # 原始结算数据存一份，战报不对时方便排查字段
            try:
                os.makedirs(os.path.join(config.DATA_DIR, "reports"), exist_ok=True)
                with open(os.path.join(config.DATA_DIR, "reports", "last_eog.json"), "w", encoding="utf-8") as f:
                    json.dump(block, f, ensure_ascii=False, indent=1)
            except (OSError, TypeError, ValueError):
                pass
        rep = report.parse_eog(block, self.data)
        if not rep:
            self.log("赛后战报：没有读到这局的赛后统计")
            return
        if rep["game_id"] and rep["game_id"] == self._report_for:
            return
        self._report_for = rep["game_id"]
        self.bus.report.emit(rep)

    def show_report(self, rep):
        if not self.settings["post_game_report"]:
            return
        name = "战报_%s.png" % time.strftime("%Y%m%d_%H%M", time.localtime(rep["time"]))
        path = os.path.join(config.DATA_DIR, "reports", name)
        w = ui.ReportWindow(ui.Ctx(self.data, self.loader, self.settings), rep, path)
        self._report_win = w                   # 保持引用，窗口才不会被回收
        w.show()
        w.raise_()

        def save():
            if w.save():
                self.log("赛后战报已保存：%s" % path)
        QTimer.singleShot(1500, save)          # 等英雄头像加载完再存图

    def write_item_set(self, lcu, hid):
        """把该英雄的推荐出装写入客户端装备推荐页（换英雄会覆盖本程序上一次写入的那页）。"""
        time.sleep(1.5)                       # 选人时可能连续换英雄：稍等一下，只写最后选定的那个
        if hid != self._item_set_for or not self.settings["import_item_set"] or self.stop.is_set():
            return
        if self.data.detail_cached(hid) is None:
            self.data.ensure_detail(hid, offline=True) or self.data.ensure_detail(hid)
        self.data.ensure_item_stats(hid)      # 单件/三件套统计没拿到时推荐页只剩几件，先补拿
        if hid != self._item_set_for or not self.settings["import_item_set"] or self.stop.is_set():
            return
        try:
            ok, msg = itemsets.import_item_set(lcu, self.data, hid)
        except LCUError as e:
            ok, msg = False, "客户端拒绝写入（%s）" % e
        self.log(("" if ok else "导入出装失败：") + msg)

    def fetch_detail_async(self, cid):
        """先用本地缓存立刻显示（不管多旧），缓存超过 12 小时或没有缓存时再在后台联网，拿到后刷新卡片。"""
        cid = str(cid)
        if not self.data.detail_stale(cid) or cid in self._fetching:
            return
        self._fetching.add(cid)
        d = self.data

        def work():
            try:
                if d.detail_cached(cid) is None and d.ensure_detail(cid, offline=True):
                    self.bus.detail.emit(cid)          # 上次的数据先显示出来
                if d.detail_stale(cid):
                    d.refreshing.add(cid)
                    self.bus.detail.emit(cid)          # 卡片上显示“更新中…”
                    old = (d.detail_cached(cid) or {}).get("fetched_at")
                    det = d.ensure_detail(cid)
                    if det and old and det["fetched_at"] == old:
                        self.log("英雄 %s 联网更新没有拿到新数据，继续显示 %s的数据" % (cid, ui.age_text(old)))
            except Exception as e:  # noqa: BLE001
                self.log("英雄 %s 详情获取失败：%s" % (cid, e))
            finally:
                d.refreshing.discard(cid)
                self._fetching.discard(cid)
                self.bus.detail.emit(cid)
        self.pool.submit(self._guard(work))

    def on_detail(self, cid):
        """某个英雄的详情到了：合并刷新（图片陆续到达时也会走这里），避免频繁重建界面。"""
        if not getattr(self, "_render_pending", False):
            self._render_pending = True

            def go():
                self._render_pending = False
                if self.cs.isVisible():
                    self.cs.render()
                self._sig = None
                self.refresh()
                self.previews.refresh("data")
            QTimer.singleShot(300, go)

    # ------------------------------------------------------------ 对局实时数据
    def live_loop(self):
        client = LiveClient()
        while not self.stop.is_set():
            if self.args.demo:
                snap = self.demo_live.snapshot() if self.phase == "InProgress" and hasattr(self, "demo_live") else None
            else:
                snap = client.snapshot()
            self.bus.live.emit(snap)
            self.stop.wait(1.0 if self.args.demo else (1.5 if snap else 3))

    # ------------------------------------------------------------ 画面识别线程
    def ocr_start(self):
        if not self.settings["augment_ocr"]:
            self.bus.status.emit("ocr", "已在设置中关闭", None)
            self.run_selfcheck()
            return
        self.bus.status.emit("ocr", "正在启动系统 OCR…", None)
        if self.ocr.start():
            self.log("强化识别就绪：" + self.ocr.engine_label)
            self.bus.status.emit("ocr", "就绪（%s）· 自动识别强化选项" % self.ocr.engine_label, True)
        else:
            self.bus.status.emit("ocr", self.ocr.error or "不可用", False)
        self.run_selfcheck()  # OCR 启动结果出来后做一次完整自检

    # 三选一卡片的标题所在横条（实测 2560x1440：标题在 y≈0.41）。整块大图交给 Windows OCR 会一个字都认不出，
    # 只截这条横带则又快（约 0.1 秒）又准；横带没认出来时再用缩小的整块中部兜底一次。
    # 横带上下范围按画面高度比例；左右按“画面高度的倍数”从中心算起（适配 16:10 / 21:9 / 4:3）
    @staticmethod
    def aug_crops(rect):
        return ((vision.center_crop(rect, 0.96, 0.28, 0.56), 1920, 320 if rect[3] <= 720 else 300),   # 标题横带；低分辨率放大到 ≥300 像素高
                (vision.center_crop(rect, 0.96, 0.10, 0.90), 1280, 0))     # 兜底：缩小的整块中部

    # 三选一界面里的区域（纵向占画面高度的比例）：卡片本体 / 卡片下方的“刷新”按钮 / 再下方居中的“收起”按钮
    # （实测 1920x1080：卡片 y≈0.18~0.66，刷新按钮 y≈0.69~0.72，收起按钮 y≈0.77~0.81、宽约 0.1 倍画面高度）
    CARD_Y, REROLL_Y, HIDE_Y = (0.15, 0.67), (0.67, 0.75), (0.75, 0.84)

    def click_zone(self, rect, click):
        """点击落在三选一的哪里：'card'（选择）/ 'reroll'（刷新这张）/ 'hide'（收起）/ None。"""
        if not click or not rect:
            return None
        ry = (click[1] - rect[1]) / max(1, rect[3])
        rx = (click[0] - rect[0]) / max(1, rect[2])
        extent = layout.cards_extent(self.offer or [])
        if extent and not extent[0] <= rx <= extent[1]:
            return None
        if not extent and abs(rx - 0.5) > 0.62 * rect[3] / max(1, rect[2]):
            return None
        if self.CARD_Y[0] <= ry < self.CARD_Y[1]:
            return "card"
        if self.REROLL_Y[0] <= ry < self.REROLL_Y[1]:
            return "reroll"
        if self.HIDE_Y[0] <= ry < self.HIDE_Y[1] and abs(rx - 0.5) * rect[2] < 0.12 * rect[3]:
            return "hide"
        return None

    @staticmethod
    def gold_zone(rect, click):
        """点击是否落在画面下方 HUD 的金币/商店按钮附近（HUD 按画面高度缩放、居中，所以按高度换算横向范围）。
        实测 1920x1080：金币框约在 x≈0.55~0.63、y≈0.96~1.0；HUD 缩放不同会有偏移，所以范围放宽。"""
        if not rect or not click:
            return False
        rx = (click[0] - rect[0]) / max(1, rect[2])
        ry = (click[1] - rect[1]) / max(1, rect[3])
        dx = (rx - 0.5) * rect[2] / max(1, rect[3])     # 距画面中心的横向距离，单位：画面高度
        return ry >= 0.88 and -0.05 <= dx <= 0.45

    def small_frame(self, rect, mask=None):
        """画面缩小成 128x72 的 RGB 浮点图（本程序自己的面板区域涂掉）。返回 (图, 涂掉的区域)。"""
        a = vision.grab(rect, 128, 72).astype(np.float32)[:, :, 2::-1]
        m = mask
        if m is None and self.side.phys_rect:
            x, y, w, h = self.side.phys_rect
            m = (int((x - rect[0]) * 128 / rect[2]), int((y - rect[1]) * 72 / rect[3]),
                 int((x + w - rect[0]) * 128 / rect[2]) + 1, int((y + h - rect[1]) * 72 / rect[3]) + 1)
        if m:
            a[max(0, m[1]):max(0, m[3]), max(0, m[0]):max(0, m[2])] = 0
        return a, m

    def _augment_ocr_allowed(self):
        """真实商店打开（或等待打开基线）时暂停强化 OCR；出装快捷键单独显示面板不暂停。"""
        try:
            enabled = bool(self.settings["augment_ocr"])
        except (KeyError, TypeError):
            enabled = False
        waiting = getattr(self, "_shop_intent", False)
        if waiting and getattr(self, "_shop_intent_from_key", False):
            waiting = time.time() - self._shop_intent_at < 2.5
        return bool(getattr(getattr(self, "ocr", None), "ready", False) and enabled
                    and not (getattr(self, "shop_open", False) or waiting))

    def vision_loop(self):
        """画面线程（只读屏幕像素）。

        为了不拖累显卡：三选一出现并认全之后不再反复做 OCR，只每秒截一张 64x12 的小图看卡片区域有没有变化
        （刷新、选择、消失），有变化或点击了卡片/刷新按钮才重新识别；平时 5 秒看一眼，升级后/开局 1.5 秒一次。
        截图时把本程序自己的面板涂黑，避免 OCR 读到面板里的强化名。游戏不在前台时什么都不做。"""
        if self.args.demo:
            return
        sensor, shop_watch = vision.ShopSensor(), vision.ShopWatch()
        scene_game = None
        base_slow = 1.5 if (os.cpu_count() or 8) <= 4 else 1.0
        while not self.stop.is_set():
            if self.ocr.dead() and not self.ocr.error and self.settings["augment_ocr"] and time.time() - self.ocr.t_start > 30:
                self.log("OCR 进程意外退出（可能被安全软件结束），正在重新启动…")
                ok = self.ocr.start()
                self.bus.status.emit("ocr", "就绪（%s）· 自动识别强化选项" % self.ocr.engine_label if ok
                                     else (self.ocr.error or "不可用"), ok)
            rect = winfx.game_rect()
            if not rect or self.live is None or not winfx.foreground_is_game():
                shop_watch.revision = None
                try:
                    self.vq.get(timeout=0.5)
                except queue.Empty:
                    pass
                continue
            try:
                ev = self.vq.get(timeout=0.2)
            except queue.Empty:
                ev = None
            now = time.time()
            if scene_game != self.game_no:
                scene_game = self.game_no
                scan_last, prev_thumb, cur, pend_key, pend_n, none_n = 0.0, None, None, None, 0, 0
                burst_until, last_level, pentakill18_done, rescans, ref, ref_t = (
                    0.0, None, False, [], None, 0.0)
                shop_prev, shop_due, close_due, open_frame = False, 0.0, 0.0, None
                shop_probe_at = 0.0
                gone_t, n_scan, measured_game, last_wide_scan = 0.0, 0, None, 0.0
                cost, slow, told = 0.0, base_slow, False
            if ev == "click" and (cur or now - gone_t < 120):
                # 三选一期间（或刚收起/消失不久）点了鼠标：选择、刷新、收起、重新展开都是点出来的，
                # 0.7 / 1.8 / 3.5 秒后各看一次结果（选择后卡片有一段消失动画，看一次不一定准）
                rescans = [now + 0.7, now + 1.8, now + 3.5]
            rescan_at = rescans[0] if rescans else 0.0
            # ---------------- 商店开关的独立画面确认（与出装快捷键、强化 OCR 分离）
            # 打开：必须先有 P/金币按钮的意图，再用一帧有效的高分确认基线，普通画面的暗色区域不会误开。
            # 关闭：以已确认的打开基线为前提，连续两帧有效低分才收起；单帧误判/无效截图不清状态。
            revision = self.shop_revision
            intent = bool(getattr(self, "_shop_intent", False))
            opened = bool(getattr(self, "shop_open", False))
            try:
                extent_map = self.settings["shop_extent"] or {}
            except (KeyError, TypeError):
                extent_map = {}
            extent = extent_map.get("%dx%d" % (rect[2], rect[3]))
            if intent and not opened:
                if now >= shop_probe_at:
                    score = sensor.score(rect, extent)
                    desc = "无有效画面" if score is None else "底色 %.2f" % score
                    expired = now - self._shop_intent_at >= 2.5
                    if score is not None and score >= sensor.OPEN:
                        self.bus.shop_scan.emit(revision, "画面确认打开（%s）" % desc, True)
                    elif expired and not self._shop_intent_from_key:
                        self.bus.shop_scan.emit(revision, "画面未确认商店打开（%s）" % desc, False)
                    shop_probe_at = now + (2.0 if expired else 0.35)
            elif opened:
                if shop_watch.ready(now, revision, True, click=ev == "click"):
                    score = sensor.score(rect, extent)
                    verdict = shop_watch.observe(now, score, True)
                    if verdict is not None:
                        self.bus.shop_scan.emit(revision, "画面确认关闭（底色 %.2f）" % score, False)
            # ---------------- 商店面板位置：只在真实商店打开时量一次（全屏截图很贵，不能跟着快捷键反复截）
            if opened != shop_prev:
                shop_prev = opened
                if opened:
                    if extent and measured_game == self.game_no:
                        shop_due, open_frame, close_due = 0.0, None, 0.0
                    else:
                        shop_due, open_frame, close_due = now + 0.5, None, 0.0
                else:
                    shop_due, close_due = 0.0, (now + 0.55 if open_frame is not None else 0.0)
            try:
                if opened and shop_due and now >= shop_due:
                    shop_due = 0.0
                    fr, mask = self.small_frame(rect)
                    open_frame = (fr, mask)
                    ext = layout.shop_extent_array(fr[:, :, 0], fr[:, :, 1], fr[:, :, 2])
                    if ext and any(v is not None for v in ext[:2]):
                        self.bus.layout.emit("shop", layout.widen(ext), False)
                elif close_due and now >= close_due:
                    close_due = 0.0
                    fr, _ = self.small_frame(rect, open_frame[1])
                    ext = layout.shop_extent_diff(open_frame[0], fr)
                    open_frame = None
                    if ext and None not in ext[:2]:
                        measured_game = self.game_no
                        self.bus.layout.emit("shop", layout.widen(ext), True)
            except Exception:  # noqa: BLE001
                self.log("测量商店位置出错：\n%s" % traceback.format_exc())
                open_frame, close_due = None, 0.0
            # 真实商店打开（或正在等待基线）时暂停强化 OCR；出装快捷键单独显示面板时 OCR 继续。
            if not Helper._augment_ocr_allowed(self):
                continue
            snap = self.live
            if snap is None:
                continue
            lvl = snap.get("level")
            # 实测海克斯大乱斗在 3 级（开局）、7 级……弹三选一，之后每 4 级一次：只在这些等级加密识别 25 秒，
            # 其他等级只加密 6 秒（万一规则改了也不会漏太久，平时 5 秒一次的识别仍会认出来）。
            # 18 级五杀乐队会多一次能力强化选择：仅首次实际从低一级升到 18 级时额外快速扫描。
            burst, pentakill18_done = level_up_burst(lvl, last_level, pentakill18_done)
            if burst:
                burst_until = now + burst
            last_level = lvl or last_level
            band = self.aug_crops(rect)[0][0]
            masks = [m for m in (self.side.phys_rect,) if m]
            if cur is not None and not rescan_at:
                if self.settings["overlay_safe"]:
                    # 防闪烁模式：三选一停留期间不持续读屏。选择/刷新都要点击（点击后 0.8 秒会复查），
                    # 只每 6 秒复查一次，防止超时自动选择后面板一直不消失
                    if now - scan_last < 6:
                        continue
                    ref = None
                # 普通模式：每秒看一眼卡片区域的小图有没有明显变化
                elif now - ref_t < 1.0:
                    continue
                if ref is not None:
                    ref_t = now
                    small = vision.grab(vision.crop_rect(rect, band), 64, 12)[:, :, :3].astype(np.int16)
                    if float(np.abs(small - ref).mean()) < 10 and now - scan_last < 8:
                        continue
            else:
                fast = now < burst_until or snap.get("time", 0) < 90 or pend_n > 0
                gap = (2.0 if fast else 5.0) * slow
                if now < scan_last + gap and not (rescan_at and now >= rescan_at):
                    continue
                if not fast and not rescan_at:    # 平时：画面几乎没变就不做 OCR
                    thumb = vision.grab(rect, 48, 27)[:, :, :3].astype(np.int16)
                    still = prev_thumb is not None and float(np.abs(thumb - prev_thumb).mean()) < 1.0
                    prev_thumb = thumb
                    if still and now - scan_last < 20:
                        scan_last = now
                        continue
            hits = []
            n_scan += 1
            t_scan = time.time()
            crops = self.aug_crops(rect)
            for i, (crop, mw, mh) in enumerate(crops):
                lines, w, h = self.ocr.ocr_screen(rect, max_w=mw, crop=crop, min_h=mh, masks=masks)
                if self.ocr.last_error and self.ocr.last_error != getattr(self, "_ocr_err", None):
                    self._ocr_err = self.ocr.last_error
                    self.log("海克斯 OCR 出错：%s" % self.ocr.last_error)
                found = vision.find_augments(self.data, lines, w, h)
                if len(found) in (2, 3):
                    found = vision.recover_missing(self.ocr, self.data, getattr(self.ocr, "last_path", None), found, w, h)
                for x in found:                    # 裁剪图内的比例 → 整个画面的比例
                    x["cx"] = crop[0] + x["cx"] * (crop[2] - crop[0])
                    x["cy"] = crop[1] + x["cy"] * (crop[3] - crop[1])
                if len(found) > len(hits):
                    hits = found
                if i == 0:
                    retry_wide = len(hits) == 2 or (not hits and n_scan % 3 == 0)
                    if not retry_wide or t_scan - last_wide_scan < 4 * slow:
                        break
                    last_wide_scan = t_scan     # 限制大范围 OCR 的频率（横带未读到选项或只认出两项时）
            scan_last = time.time()
            # 自适应：一次识别超过 0.25 秒说明这台机器 CPU 紧张，按比例拉长识别间隔（最多 3 倍），保证不拖累游戏
            cost = (scan_last - t_scan) if not cost else 0.7 * cost + 0.3 * (scan_last - t_scan)
            slow = min(3.0, max(base_slow, cost / 0.25))
            if slow >= 1.5 and not told:
                told = True
                self.log("本机识别一次约 %.2f 秒（%d 线程 CPU），已自动降低识别频率（×%.1f）" % (cost, os.cpu_count() or 0, slow))
            rescans = [t for t in rescans if t > scan_last]
            key = tuple(x["aid"] for x in hits)
            if key and cur and len(key) < len(cur) and set(key).issubset(cur):
                # 同一组卡片偶尔少读几张。保留上一次完整识别，等下一帧重新确认。
                none_n = 0
                pend_key, pend_n = None, 0
                continue
            if key:
                none_n = 0
                pend_n = pend_n + 1 if key == pend_key else 1
                pend_key = key
                if (pend_n >= 2 or len(hits) >= max(3, len(cur or ()))) and key != cur:
                    action = getattr(self, "_offer_click", None)
                    reroll = bool(action and action["zone"] == "reroll" and action["key"] == frozenset(cur or ())
                                  and 0 <= now - action["at"] < 20)
                    if cur and not set(key) & set(cur) and not reroll:
                        # 直接换成了完全不同的一组（连续升级时选完一组马上弹下一组）：先按“上一组已选择”结算，再显示新的
                        self.bus.offer.emit(None)
                    cur = key
                    self.bus.layout.emit("offer", layout.cards_extent(hits), False)   # 实测卡片左右边缘，面板据此避让
                    self.bus.offer.emit(hits)
                if key == cur:
                    self._offer_observed = (frozenset(key), t_scan)
                if key == cur and not self.settings["overlay_safe"]:
                    ref = vision.grab(vision.crop_rect(rect, band), 64, 12)[:, :, :3].astype(np.int16)
                    ref_t = time.time()
            else:
                pend_key, pend_n = None, 0
                none_n += 1
                clicked = self.last_click is not None and time.time() - self.last_click[2] < 5
                zone = self.click_zone(rect, self.last_click) if clicked else None
                # 刚点过卡片（选择/收起）后看不到卡片：立即收起推荐。
                # 点的是“刷新”按钮时卡片有翻转动画、短时间读不出字，不能当作三选一结束（实测会让面板消失 20 秒）
                need = 1 if zone in ("card", "hide") else (3 if zone == "reroll" else 2)   # 点在别处不算
                if cur and none_n >= need:
                    cur, ref, gone_t = None, None, time.time()
                    self.bus.offer.emit(None)

    # ------------------------------------------------------------ 状态更新（主线程）
    def _shop_display_state(self):
        """返回 (是否实际显示, 原因)。只在这里决定可见性：快捷键、手动覆盖、真实商店、锁定的优先级分开。"""
        settings = getattr(self, "settings", {}) or {}
        try:
            panel_enabled = bool(settings["show_shop_panel"])
        except (KeyError, TypeError):
            panel_enabled = True
        if not panel_enabled:
            return False, "出装推荐已关闭"
        if getattr(self, "hidden_all", False):
            return False, "已隐藏全部面板"
        demo = bool(getattr(getattr(self, "args", None), "demo", False))
        if getattr(self, "live", None) is None or not (demo or getattr(self, "_fg", True)):
            return False, "未在对局中"
        if demo and getattr(self, "_shop_demo_override", False):
            return True, "演示"
        control = getattr(self, "control", None)
        if control is not None and control.settings_window.isActiveWindow():
            return False, "设置窗口前置"
        if getattr(self, "chatting", False):
            return False, "聊天输入中"
        if getattr(self, "_shop_escape_suppressed", False):
            return False, "Esc"
        if getattr(self, "_shop_intent", False) or getattr(self, "shop_open", False):
            return True, "商店跟随"
        if getattr(self, "shop_manual", False):
            return True, "手动"
        if getattr(self, "_equip_hotkey_on", False):
            return True, "出装快捷键"
        side = getattr(self, "side", None)
        if side is not None and not getattr(side, "equipment_locked", True):
            return True, "解锁固定"
        return False, ""

    def _sync_shop_visibility(self):
        visible, why = Helper._shop_display_state(self)
        setter = getattr(self, "set_shop", None)
        if setter is not None:
            setter(visible, why)

    def _set_shop_display(self, state, why=""):
        if state == self.shop_state:
            return
        self.shop_state = state
        self.log("出装面板：%s%s" % ("显示" if state else "收起", "（%s）" % why if why else ""))
        self.refresh()

    def _apply_shop_verdict(self, state, why):
        """画面线程的商店判定。打开必须先有 P/金币按钮的打开意图；关闭必须已有可信打开基线。"""
        if state:
            if not (self._shop_intent or self.shop_open):
                return  # 普通画面里的暗色区域不能单独把推荐打开
            if not self.shop_open:
                self.shop_open = True
                self.shop_revision += 1
                self.log("商店已打开（%s）" % why)
                self._sig = None
            Helper._sync_shop_visibility(self)
            return
        if self.shop_open:
            self.shop_open = False
            self._shop_intent = False
            self._shop_intent_at = 0.0
            self.shop_revision += 1
            self.log("商店已关闭（%s），推荐跟随收起" % why)
            self._sig = None
        elif self._shop_intent and not self._shop_intent_from_key:
            # 金币区域可能是误点，未确认打开时撤销该次跟随；P 来源保留到再次按 P/Esc。
            self._shop_intent = False
            self._shop_intent_at = 0.0
            self.shop_revision += 1
            self.log("未确认商店打开（%s），取消本次跟随" % why)
            self._sig = None
        else:
            return
        Helper._sync_shop_visibility(self)

    def _request_shop(self, why, opening=None, *, from_key=False):
        """按键触发保持到再次关店，金币区域触发需要画面确认。"""
        opening = not (self.shop_open or self._shop_intent) if opening is None else bool(opening)
        if opening:
            self._shop_intent = True
            self._shop_intent_at = time.time()
            self._shop_intent_from_key = from_key
            self.shop_open = False
            self.log("请求打开商店（%s），等待画面确认" % why)
        else:
            self.shop_open = False
            self._shop_intent = False
            self._shop_intent_at = 0.0
            self.log("关闭商店（%s），推荐跟随收起" % why)
        self.shop_revision += 1
        self._sig = None
        Helper._sync_shop_visibility(self)

    def set_shop(self, state, why="", *, source="shortcut"):
        if source == "vision":
            self._apply_shop_verdict(bool(state), why)
            return
        if source == "demo":
            if not self.args.demo:
                return
            self._shop_demo_override = bool(state)
        if source == "escape":
            self.shop_manual = False
            self.shop_open = False
            self._shop_intent = False
            self._shop_intent_at = 0.0
            self._shop_until = 0.0
            self._shop_demo_override = False
            self._shop_escape_suppressed = True
            self._equip_hotkey_on = False
            self.shop_revision += 1
            if self.side._mode == "shop":
                self.side.dismiss()  # 同时结束解锁固定显示，避免下一次轮询立即重开
            Helper._sync_shop_visibility(self)
            return
        self._set_shop_display(bool(state), why)

    def on_layout(self, mode, ext, from_diff):
        """画面线程量到的商店面板/三选一卡片左右边缘。"""
        if mode == "shop" and ext and from_diff and None not in ext[:2]:   # 打开前后对比量到的两侧都可信：记下来
            rect = winfx.game_rect()
            if rect:
                saved = dict(self.settings["shop_extent"])
                key = "%dx%d" % (rect[2], rect[3])
                if saved.get(key) != list(ext[:2]):
                    saved[key] = list(ext[:2])
                    self.settings.set("shop_extent", saved)
        if self.side.set_extent(mode, tuple(ext[:2]) if ext else None):
            self.log("%s位置：%s" % ("商店面板" if mode == "shop" else "强化卡片", "未测到" if not ext else
                                    "左 %s 右 %s（占画面宽度）" % tuple("?" if v is None else "%.2f" % v for v in ext[:2])))
            self._sig = None
            self.refresh()

    def on_shop_verdict(self, why, state):
        """其他线程（演示流程）要求设置商店面板状态。"""
        self.set_shop(state, why, source="demo" if why in ("演示", "demo") else "vision")

    def on_shop_scan(self, revision, why, state):
        if revision == self.shop_revision and self.live is not None and winfx.foreground_is_game():
            self.set_shop(state, why, source="vision")

    def on_phase(self, phase):
        if phase in ("ChampSelect", "InProgress"):
            self.previews.stop()
            self._preview_generation += 1
            self._preview_visible = False
        self.phase = phase
        if phase == "ChampSelect":
            self._new_game_pending = True
            self.cs.dismissed = False
            self.cs.details_expanded = False
            self.chosen.clear()
            Helper._clear_confirmed(self)
            self.match_id = None
            self._chosen_loaded_for = None
            self.shop_open, self._shop_intent = False, False
            self._shop_until, self._shop_escape_suppressed = 0.0, False
            self.shop_manual = False
            self.shop_revision += 1
            self._offer_click = None
            self.last_card_click = None
            self.last_click = None
            if self.args.demo:
                self.demo_t0 = None
        else:
            self.cs.hide()
            if phase != "InProgress":
                self.cards = []
        if phase == "InProgress" and self.args.demo:
            self.demo_live = DemoLive(self.data.hero(self.champ_hero)["alias"] if self.champ_hero else "Jinx",
                                      ["1018"])
            self.demo_t0 = time.time()
            threading.Thread(target=self._guard(self.demo_timeline), daemon=True).start()
        Helper._sync_shop_visibility(self)
        self.refresh()

    def on_cards(self, cands):
        mine = [c for c, t in cands if t == "mine"]
        if mine:
            self.champ_hero = str(mine[0])
        self.cards = order_cards(cands, self.data)
        self.cs.set_cards(self.cards)
        self.refresh()

    def note_layout(self):
        """记录这台机器的分辨率/显示器/客户端位置，载入上次量到的商店位置；游戏设置文件在后台线程读。"""
        rect = winfx.game_rect()
        if not rect:
            return
        scr, lg = ui.logical_game(rect)
        saved = self.settings["shop_extent"].get("%dx%d" % (rect[2], rect[3]))
        if saved and "shop" not in self.side.extent:
            self.side.extent["shop"] = tuple(saved)
        notes = ["游戏窗口 %dx%d 位于 (%d,%d)，显示器原点 (%d,%d)，显示缩放 %d%%，共 %d 个显示器，已记住的商店位置 %s" % (
            rect[2], rect[3], rect[0], rect[1], scr["x"], scr["y"], round(scr["dpr"] * 100), len(ui.screens_info()),
            saved or "无")]
        self.layout_notes = notes
        self.log(notes[0])

        def read_cfg():
            cfg = gamecfg.read_game_settings(winfx.game_exe_path())
            line = "游戏设置：" + (" ".join("%s=%s" % kv for kv in cfg.items()) if cfg else "没读到（不影响使用）")
            self.layout_notes.append(line)
            self.log(line[:600])
            if str(cfg.get("WindowMode", "")) == "0":
                # 设置文件写的是“全屏”，但 Win10/11 的全屏优化下面板和画面识别通常照样正常（实测如此），只记日志不弹提示
                self.log("提示：游戏设置为全屏模式；如果对局里看不到面板，请改成“无边框”")
        self.pool.submit(self._guard(read_cfg))

    def on_live(self, snap):
        if snap is None:
            self._live_misses = getattr(self, "_live_misses", 0) + 1
            if self.live is not None and self._live_misses < 3:
                return  # 一次 API 超时不代表对局结束，不清空当前强化界面
        else:
            self._live_misses = 0
        was = self.live
        if snap is not None:
            self.previews.stop()
        if snap and snap.get("mode") in NON_ARAM_MODES and not self.settings["any_mode"]:
            self.bus.status.emit("game", "当前对局不是大乱斗（%s），面板不显示" % snap["mode"], None)
            snap = None
        self.live = snap
        if snap is None:
            if was is not None:
                self.log("对局已结束")
                st = self.ocr.stats
                if st["n"]:
                    self.log("本局画面识别 %d 次，平均每次 截图 %.0f 毫秒 + 识别 %.0f 毫秒" % (
                        st["n"], 1000 * st["cap"] / st["n"], 1000 * st["ocr"] / st["n"]))
                    self.ocr.stats = {"n": 0, "cap": 0.0, "ocr": 0.0}
                self.shop_revision += 1
                self.shop_state, self.shop_manual, self.offer = False, False, None
                self.shop_open, self._shop_intent = False, False
                self._shop_until, self._shop_escape_suppressed = 0.0, False
                self._shop_demo_override = False
                Helper._sync_shop_visibility(self)
            if was is not None or not getattr(self, "_nongame", False):
                self.bus.status.emit("game", "未在对局中", None)
            if was is not None:
                self.refresh()
            return
        if self.game_no == 0 or getattr(self, "_new_game_pending", False) or snap["time"] < self.prev_time - 5:
            self._new_game_pending = False
            self.chosen.clear()
            Helper._clear_confirmed(self)
            if self.game_no > 0:
                # 真换局（含中间丢过 live 的情况）：旧对局 ID 作废，等客户端给新 ID。
                # 首次启动 game_no == 0 时保留客户端已经给出的 ID，便于同一局重启恢复。
                self.match_id = None
            self._chosen_loaded_for = None
            self.shop_open, self._shop_intent = False, False
            self._shop_until, self._shop_escape_suppressed = 0.0, False
            self.shop_manual, self._shop_demo_override = False, False
            self.game_no += 1
            self._gone = None
            self._offer_click = None
            self.last_card_click = None
            self.last_click = None
            self.log("检测到新对局")
            self.note_layout()
        self.prev_time = snap["time"]
        Helper._maybe_restore_chosen(self)
        for name in snap.get("events") or []:   # 记录对局里出现过的事件类型（排查用）
            if name not in self._seen_events:
                self._seen_events.add(name)
                self.log("对局事件类型：%s" % name)
        hid = None
        if snap.get("alias"):
            hid = self.data.hero_by_alias(snap["alias"])
        if not hid and snap.get("champ_name"):
            hid = self.data.hero_by_name(snap["champ_name"])
        hid = hid or self.champ_hero
        if hid != self.hero_id:
            self.hero_id = hid
            self._sig = None
            if hid:
                self.fetch_detail_async(hid)   # 同样先用缓存，旧了再后台更新；到了会刷新面板
        h = self.data.hero(hid) if hid else None
        self.bus.status.emit("game", "对局中 · %s · %d:%02d" % (h["title"] if h else "英雄未识别", snap["time"] // 60,
                                                              snap["time"] % 60), True)
        Helper._sync_shop_visibility(self)
        self.refresh()

    # ------------------------------------------------------------ 已确认强化持久化
    def on_match_id(self, game_id):
        """客户端 session 里的对局 ID（主线程）。只用于恢复本机的已确认强化。"""
        gid = str(game_id or "").strip()
        if not gid or gid in ("0", "None"):
            return
        previous = getattr(self, "match_id", None)
        if previous and previous != gid:
            # 旧 ID → 新 ID：先清理上一局运行态，绝不把旧 chosen 写进新 ID。
            Helper._clear_confirmed(self)
            self.chosen[:] = []
            self._gone = None
            self._offer_click = None
            self._maybe = None
            self.last_card_click = None
            self.offer = None
            self.offer_hidden = False
            self._chosen_loaded_for = None
            self.log("对局 ID 改变：%s → %s，已清理上一局运行态" % (previous, gid))
            self.refresh()
        elif not previous:
            # 同一局里 ID 迟到：当前已确认的卡仍属于这一局，等读盘后合并，不能先写盘。
            self._chosen_loaded_for = None
            self.log("对局标识：%s（本机强化记录按此恢复）" % gid)
        if gid == previous and self._chosen_loaded_for == gid:
            return
        self.match_id = gid
        Helper._maybe_restore_chosen(self)

    def _persist_chosen(self):
        """把点击确认过的强化按区服+对局 ID 原子写入本机；猜测补记的不写入。"""
        gid = getattr(self, "match_id", None)
        if not gid:
            return False
        confirmed = getattr(self, "_chosen_confirmed", set())
        ids = [a for a in self.chosen if a in confirmed and not _is_pending_aid(a)]
        with getattr(self, "_chosen_lock", threading.Lock()):
            ok = save_chosen_record(getattr(self, "runtime_region", self.settings["region"]), gid, ids)
        if ok:
            self.log("已保存 %d 个已确认强化到本机（对局 %s）" % (len(ids), gid))
        else:
            self.log("已确认强化保存失败（对局 %s）" % gid)
        return ok

    def _mark_confirmed(self, aid):
        if _is_pending_aid(aid):
            return
        confirmed = getattr(self, "_chosen_confirmed", None)
        if confirmed is not None:
            confirmed.add(aid)

    def _discard_confirmed(self, aid):
        confirmed = getattr(self, "_chosen_confirmed", None)
        if confirmed is not None:
            confirmed.discard(aid)

    def _clear_confirmed(self):
        confirmed = getattr(self, "_chosen_confirmed", None)
        if confirmed is not None:
            confirmed.clear()

    def _maybe_restore_chosen(self):
        """先按可信 ID+区服读盘，再合并同局等待 ID 期间新确认的卡；不写猜选、不跨局。"""
        gid = getattr(self, "match_id", None)
        if not gid or self.live is None or self._chosen_loaded_for == gid:
            return False
        record = load_chosen_record()
        same_match = bool(record and record["region"] == getattr(self, "runtime_region", self.settings["region"])
                          and record["game_id"] == str(gid))
        restored = record["chosen"] if same_match else []
        confirmed = getattr(self, "_chosen_confirmed", set())
        pending = [a for a in self.chosen if a in confirmed]
        merged = []
        for aid in restored + pending:
            if aid not in merged:
                merged.append(aid)
        self.chosen[:] = merged
        self._chosen_confirmed = set(merged)
        self._chosen_loaded_for = gid
        if same_match and restored:
            self.log("已恢复本机记录的 %d 个已确认强化（对局 %s，区服 %s）%s；"
                     "从未记录或已撤销的卡无法找回" % (
                         len(restored), gid, record["region"],
                         "，并合并 ID 到位前新确认的 %d 个" % len(pending) if pending else ""))
        elif pending:
            self.log("对局 ID 已就绪，保存 ID 到位前确认的 %d 个强化（对局 %s）" % (len(pending), gid))
        if merged:
            Helper._persist_chosen(self)
        self._sig = None
        if self.offer:
            self.refresh()
        return bool(merged)

    def on_offer(self, hits):
        if hits:
            if not self.offer:
                snap = getattr(self, "live", None) or {}
                self.log("识别到 %d 个海克斯选项：%s（%s级，%d:%02d）" % (
                    len(hits), " / ".join(_offer_augment_name(self.data, h["aid"]) for h in hits), snap.get("level", "?"),
                    snap.get("time", 0) // 60, snap.get("time", 0) % 60))
                g = self._gone
                if g and frozenset(h["aid"] for h in hits) == g[0] and time.time() - g[1] < 180:
                    # 同一组强化又出现了：刚才是“收起”三选一去看战场，不是选择。撤销刚才的记录，重新显示推荐
                    if g[2] and g[2] in self.chosen:
                        self.chosen.remove(g[2])
                        Helper._discard_confirmed(self, g[2])
                        Helper._persist_chosen(self)
                        self.log("三选一重新展开，刚才只是收起：已撤销“%s”的选择记录" % _offer_augment_name(self.data, g[2]))
                    self._gone = None
                elif g and len(g) > 3 and g[3] and not _is_pending_aid(g[3]) and not (frozenset(h["aid"] for h in hits) & g[0])                         and time.time() - g[1] < 90 and g[3] not in self.chosen:
                    # 刚才判断为“收起”，但接着出现的是完全不同的一组：说明刚才其实选了。按最后点过的那张卡补记。
                    # 这仍是“消失时”的推断，只参与本局评分，不写入跨启动记录。
                    self.chosen.append(g[3])
                    self.log("三选一换成了新的一组，刚才其实是选择：补记“%s”（未点击确认，不写入跨启动记录）"
                             % _offer_augment_name(self.data, g[3]))
                    self._gone = None
                self.offer_t0 = time.time()
                self._offer_click = None
                self.last_card_click = None
            if [h["aid"] for h in hits] != [h["aid"] for h in self.offer or []]:   # 新的一组选项（含刷新后）：重新显示
                self.offer_hidden = False
                self._offer_gen = getattr(self, "_offer_gen", 0) + 1
                secs = int(self.settings["offer_panel_secs"] or 0)
                if secs > 0:
                    gen = self._offer_gen
                    QTimer.singleShot(secs * 1000, lambda: self.hide_offer_panel(gen))
            self.offer = hits
        else:
            if self.offer:
                aid = self.record_choice()
                self.offer_end = time.time()
                self._gone = (frozenset(h["aid"] for h in self.offer), self.offer_end, aid,
                              None if aid else getattr(self, "_maybe", None))
            self.offer = None
        self.refresh()

    def hide_offer_panel(self, gen):
        """三选一推荐面板显示够久后收起，减少悬浮窗压在游戏画面上的时间（开启动态刷新率时长时间压着容易闪屏）。"""
        if self.offer and gen == getattr(self, "_offer_gen", 0):
            self.offer_hidden = True
            self.log("强化推荐面板已自动收起（Ctrl+Alt+A 可再调出）")
            self._sig = None
            self.refresh()

    def capture_offer_click(self, rect, click):
        """按下时绑定卡片 ID，避免 OCR 延迟或后续战场点击改变选择。"""
        if not self.offer or not rect:
            return
        zone = self.click_zone(rect, click)
        if zone not in ("card", "reroll", "hide"):
            return
        pending = getattr(self, "_offer_click", None)
        if pending and pending["zone"] == "card" and 0 <= click[2] - pending["at"] < 3.5:
            observed = getattr(self, "_offer_observed", None)
            still_visible = bool(observed and observed[0] == pending["key"]
                                 and observed[1] >= pending["at"] + 0.7)
            if not still_visible:
                return  # 等待选择动画结束；卡片/旧按钮所在区域的战场点击均不改写选择
        aid = None
        if zone == "card":
            rel = (click[0] - rect[0]) / rect[2]
            pick = min(self.offer, key=lambda h: abs(h["cx"] - rel))
            if abs(pick["cx"] - rel) >= 0.2:
                return
            aid = pick["aid"]
            self.last_card_click = click
        self._offer_click = {"zone": zone, "aid": aid, "at": click[2],
                             "key": frozenset(h["aid"] for h in self.offer)}

    def record_choice(self):
        """三选一消失：优先使用按下时绑定的卡片，避免后续点击和 OCR 更新干扰。"""
        self._maybe = None
        rect = winfx.game_rect() or winfx.screen_rect()
        action = getattr(self, "_offer_click", None)
        if action is not None:
            if action["at"] < getattr(self, "offer_t0", 0) or not 0 <= time.time() - action["at"] <= 20:
                self.log("本轮没有有效的选择点击，未记录强化")
                return
            if action["zone"] != "card":
                self.log("最后一次强化操作为%s，未记录选择" % ("刷新" if action["zone"] == "reroll" else "收起"))
                return
            aid = action["aid"]
            if _is_pending_aid(aid):
                self.log("该选项识别为“%s”，尚未确认具体强化，未记录选择" % CN_PENDING_NAME)
                return
            if aid not in self.chosen:
                self.chosen.append(aid)
                self.log("已记录选择：" + _offer_augment_name(self.data, aid))
                self.toast.say("已记录选择：%s（可用撤销键撤销）" % _offer_augment_name(self.data, aid), rect, 3000)
            Helper._mark_confirmed(self, aid)
            Helper._persist_chosen(self)
            return aid
        lc = self.last_click
        if not lc or lc[2] < getattr(self, "offer_t0", 0) or not 0 <= time.time() - lc[2] <= 8:
            self.log("没有捕捉到选择点击，未记录（可手动忽略）")
            return
        zone = self.click_zone(rect, lc)
        self._maybe = None
        lcc = getattr(self, "last_card_click", None)
        if zone != "card" and lcc and lcc[2] >= getattr(self, "offer_t0", 0):
            # 先记下“如果其实选了，选的是哪张”：下一次出现的是完全不同的一组时补记（见 on_offer）
            rel = (lcc[0] - rect[0]) / rect[2]
            cand = min(self.offer, key=lambda h: abs(h["cx"] - rel))
            self._maybe = (cand["aid"] if abs(cand["cx"] - rel) < 0.2 and not _is_pending_aid(cand["aid"])
                           else None)
        if zone != "card":
            self.log({"hide": "点的是“收起”按钮：三选一只是收起了，未记录选择（展开后推荐会回来）",
                      "reroll": "点的是刷新按钮，未记录选择"}.get(zone, "最后一次点击不在卡片上，未记录选择"))
            return
        rel = (lc[0] - rect[0]) / rect[2]
        pick = min(self.offer, key=lambda h: abs(h["cx"] - rel))
        if abs(pick["cx"] - rel) < 0.2:
            if _is_pending_aid(pick["aid"]):
                self.log("该选项识别为“%s”，尚未确认具体强化，未记录选择" % CN_PENDING_NAME)
                return None
            if pick["aid"] not in self.chosen:
                self.chosen.append(pick["aid"])
                self.log("已记录选择：" + _offer_augment_name(self.data, pick["aid"]))
                self.toast.say("已记录选择：%s（可用撤销键撤销）" % _offer_augment_name(self.data, pick["aid"]), rect, 3000)
            Helper._mark_confirmed(self, pick["aid"])
            Helper._persist_chosen(self)
            return pick["aid"]
        return None

    # ------------------------------------------------------------ 刷新面板
    def check_foreground(self):
        fg = self.args.demo or winfx.foreground_is_game()
        if fg != self._fg:
            self._fg = fg
            self._sig = None
            Helper._sync_shop_visibility(self)
            self.refresh()

    def _hide_side(self, preserve_lock=False):
        """收起悬浮窗；隐藏全部面板（Ctrl+Alt+H）时保留解锁/拖动状态，恢复后还能继续拖。"""
        locked = self.side.equipment_locked
        self.side.dismiss()
        if preserve_lock and self.side._mode == "shop":
            self.side.equipment_locked = locked
            self.side.lock_button.setText(ui.display_text("解锁" if locked else "锁定"))

    def refresh(self):
        if self.args.demo:
            rect = winfx.screen_rect()
        else:
            rect = winfx.game_rect() or winfx.screen_rect()
        cs_show = self.phase == "ChampSelect" and self.cards and not self.cs.dismissed and not self.hidden_all             and self.settings["show_champ_select"]
        if cs_show and not self.cs.isVisible():
            self.cs.show()
        elif not cs_show and self.cs.isVisible():
            self.cs.hide()
        if getattr(self, "_preview_visible", False) and self.live is None and not self.hidden_all:
            return
        if self.hidden_all or self.live is not None:
            self._preview_visible = False
        if self.hidden_all or self.live is None or not self._fg:
            Helper._hide_side(self, preserve_lock=self.hidden_all)
            self._sig = None
            return
        hid, snap = self.hero_id, self.live
        if (self.shop_state or not self.side.equipment_locked) and self.settings["show_shop_panel"]:
            sig = ("shop", hid, tuple(snap["items"]), int(snap["gold"]) // 100)
            if sig != self._sig:
                self._sig = sig
                self.side.show_shop(hid, snap["items"], int(snap["gold"]), rect)
        elif self.offer and getattr(self, "offer_hidden", False) and not self.overview_manual:
            self._sig = None
            self.side.dismiss()
        elif self.offer and not self.settings["show_offer_panel"] and not self.overview_manual:
            self._sig = None                    # 三选一面板关掉了：仍在后台记录已选强化，只是不显示
            self.side.dismiss()
        elif self.offer:
            ids = [h["aid"] for h in self.offer]
            sig = ("offer", hid, tuple(ids), tuple(self.chosen))
            if sig != self._sig:
                self._sig = sig
                data = (_OfferDataProxy(self.data)
                        if any(_is_pending_aid(a) for a in ids + self.chosen) else self.data)
                self.side.show_offer(hid, advisor.evaluate_offer(data, hid, ids, self.chosen), rect)
        elif self.overview_manual:
            sig = ("ov", hid)
            if sig != self._sig:
                self._sig = sig
                self.side.show_overview(hid, rect)
        else:
            self._sig = None
            self.side.dismiss()

    # ------------------------------------------------------------ 快捷键 / 鼠标
    def poll_keys(self):
        down = {k: winfx.hotkey_down(c) for k, c in self.hk.items()}
        down["_p"], down["_esc"], down["_lb"], down["_enter"] = (
            winfx.key_down(self.vk_shop), winfx.key_down(self.vk_esc), winfx.key_hit(self.vk_lb),
            winfx.key_down(self.vk_enter))
        edge = {k for k, v in down.items() if v and not self.prev_keys.get(k)}
        self.prev_keys = down
        fg = self.args.demo or winfx.foreground_is_game()
        self._fg = fg
        in_game = fg and self.live is not None
        input_ok = in_game and not self.control.settings_window.isActiveWindow()
        now = time.monotonic()
        if self.settings["shop_trigger_mode"] == "press":
            if not input_ok or self.chatting or not self.settings["show_shop_panel"]:
                self._shop_until = 0.0
            if input_ok and not self.chatting and "shop" in edge:
                self._shop_until = now + max(1, int(self.settings["shop_auto_hide_secs"]))
            self._equip_hotkey_on = now < getattr(self, "_shop_until", 0.0)
        else:
            self._equip_hotkey_on = bool(down.get("shop"))
        # Esc 之后要等商店键/出装键/Esc 都松开才允许重新显示，避免按住的键立刻把面板复活。
        if not down.get("shop") and not down.get("_p") and not down.get("_esc"):
            self._shop_escape_suppressed = False
        if input_ok and not edge:
            Helper._sync_shop_visibility(self)
            return
        if not input_ok:
            Helper._sync_shop_visibility(self)
            return
        if "augment" in edge:
            self.overview_manual = not self.overview_manual
            self._sig = None
            self.refresh()
        if "undo" in edge and self.chosen:
            gone = self.chosen.pop()
            Helper._discard_confirmed(self, gone)
            Helper._persist_chosen(self)
            self.toast.say("已撤销：%s" % _offer_augment_name(self.data, gone), winfx.game_rect() or winfx.screen_rect(), 2500)
            self._sig = None
            self.refresh()
        if "manual" in edge and not self.chatting:
            # 原版 Ctrl+Alt+S 的兼容手动覆盖：和 P 跟随、出装快捷键相互独立。
            self.shop_manual = not self.shop_manual
            self._shop_escape_suppressed = False
            self._sig = None
            self.log("手动%s出装面板" % ("显示" if self.shop_manual else "收起"))
        if "hide" in edge:
            self.hidden_all = not self.hidden_all
            self._sig = None
            self.refresh()      # 三选一/速查等非商店面板也要立即隐藏或恢复，不能等下一次 on_live
        if edge & {"bigger", "smaller", "dock_left", "dock_right"}:
            if "bigger" in edge or "smaller" in edge:
                offer_active = self.side.isVisible() and self.side._mode == "offer"
                key = "offer_scale" if offer_active else "ui_scale"
                v = round(min(1.8, max(0.6, float(self.settings[key]) + (0.1 if "bigger" in edge else -0.1))), 2)
                self.settings.set(key, v)
                if offer_active:
                    self.control.sync_offer_zoom(v)
                msg = ("强化推荐大小" if offer_active else "面板大小") + " %d%%" % round(v * 100)
            else:
                self.settings.set("dock_side", "left" if "dock_left" in edge else "right")
                msg = "面板放在画面%s侧" % ("左" if "dock_left" in edge else "右")
            self._sig = None
            self.side._digest = None
            if self.cs.isVisible():
                self.cs.render()
            if self._preview_visible and self.side.isVisible():
                self.side._last()
            self.toast.say(msg, winfx.game_rect() or winfx.screen_rect(), 1800)
        if in_game:
            if "_enter" in edge:
                self.chatting = not self.chatting   # 回车打开/发送聊天
            if "_esc" in edge:
                self.chatting = False
                self.set_shop(False, "Esc", source="escape")
            if "_p" in edge and not any(k in edge for k in self.hk) and not self.chatting:
                # P 是游戏自己的商店键：只切换“跟随意图”，真正的开关仍由画面基线确认。
                self._request_shop("%s 键" % self.settings["shop_key"], from_key=True)
            if "_lb" in edge:
                x, y = winfx.cursor_pos()
                self.last_click = (x, y, time.time())
                rect = winfx.game_rect() or winfx.screen_rect()
                self.capture_offer_click(rect, self.last_click)
                if not self.chatting and not self.offer and not self.shop_open and not self._shop_intent \
                        and self.gold_zone(rect, self.last_click):
                    self._request_shop("金币按钮")
                self.vq.put("click")
        if not down.get("shop") and not down.get("_p") and not down.get("_esc"):
            self._shop_escape_suppressed = False
        if self.settings["shop_trigger_mode"] == "press":
            self._equip_hotkey_on = now < getattr(self, "_shop_until", 0.0)
        Helper._sync_shop_visibility(self)

    def toast_async(self, text, rect):
        self.log(text)
        QTimer.singleShot(0, lambda: self.toast.say(text, rect, 5000))

    def refresh_shop_status(self):
        key = self.settings["hotkeys"]["shop"]
        manual = self.settings["hotkeys"].get("manual")
        text = ("按一下 %s 显示出装，%d 秒后自动隐藏；再次按键重新计时"
                % (key, self.settings["shop_auto_hide_secs"])) if self.settings["shop_trigger_mode"] == "press" \
            else "按住 %s 显示出装，松开隐藏" % key
        if manual:
            text += "；P/金币按钮打开商店时自动跟随，%s 可手动覆盖" % manual
        self.bus.status.emit("shop", text + "；可在设置中更改", True)

    # ------------------------------------------------------------ 环境自检
    def run_selfcheck(self):
        def work():
            try:
                self.bus.checks.emit(selfcheck.check_all(self))
            except Exception:  # noqa: BLE001
                self.log("自检异常：\n%s" % traceback.format_exc())
        threading.Thread(target=work, daemon=True).start()

    def on_checks(self, checks):
        self.last_checks = checks
        bad, warn = self.control.set_checks(checks)
        self.log("自检完成：%d 项失败，%d 项警告" % (bad, warn))
        for item in checks:
            if item["level"] in ("fail", "warn"):
                self.log("%s · %s" % (item["name"], item["detail"]))
        if (bad or warn) and not getattr(self, "_check_notified", False):
            self._check_notified = True
            if self.live is None and not self.args.minimized:
                self.control.show()
            self.tray.showMessage("Hex Helper", "环境自检发现 %d 个问题，请查看控制台" % (bad + warn))

    def open_feedback(self):
        feedback.FeedbackDialog(self, ui.display_text).exec()

    def export_diag(self):
        p = selfcheck.write_diagnostic(self, self.last_checks)
        self.log("诊断文件已生成：%s" % p)
        try:
            os.startfile(os.path.dirname(p))
        except OSError:
            pass

    # ------------------------------------------------------------ 设置动作
    def toggle_side(self):
        self.settings.set("dock_side", "left" if self.settings["dock_side"] == "right" else "right")
        self._sig = None
        self.refresh()
        self.previews.refresh("dock_side")

    def change_scale(self, delta):
        v = round(min(1.6, max(0.8, float(self.settings["ui_scale"]) + delta)), 2)
        self.settings.set("ui_scale", v)
        if self._preview_visible and self.side.isVisible():
            self.side._last()
        self._sig = None
        if self.cs.isVisible():
            self.cs.render()
        self.refresh()
        self.previews.refresh("ui_scale")

    def preview(self):
        """兼容旧入口，只打开出装预览。"""
        self.preview_feature("shop")

    def preview_feature(self, kind):
        self.previews.open(kind)

    # ------------------------------------------------------------ 演示流程（--demo）
    def demo_timeline(self):
        d = self.data
        hid = self.champ_hero
        det = d.ensure_detail(hid)
        silver = [e["augmentId"] for e in det["allAugmentsByRarity"]["silver"]]
        steps = [(3, lambda: self.bus.shopv.emit("演示", not self.shop_state)), (10, lambda: self.bus.shopv.emit("演示", not self.shop_state)),
                 (12, lambda: self.bus.offer.emit([{"aid": str(a), "cx": x, "cy": .45} for a, x in
                                                   zip((silver[0], silver[4], silver[8]), (.3, .5, .7))])),
                 (20, lambda: (setattr(self, "last_click", (int(winfx.screen_rect()[2] * .3), 500, time.time())),
                               self.bus.offer.emit(None))),
                 (23, lambda: self.bus.shopv.emit("演示", not self.shop_state)), (30, lambda: self.bus.shopv.emit("演示", not self.shop_state))]
        t0 = time.time()
        for at, fn in steps:
            while time.time() - t0 < at:
                time.sleep(0.1)
            fn()

    def restart(self):
        """用户显式点“保存并重启”时使用：先正常退出，主循环释放锁后再启动新进程。"""
        self.restart_requested = True
        self.quit()

    def quit(self):
        self.previews.stop()
        self.stop.set()
        self.ocr.stop()
        self.qapp.quit()


def candidates(session, include_team):
    """从选人会话中取出候选英雄：[(championId, 'mine'|'bench'|'team')]，去重保序。"""
    out, seen = [], set()

    def add(cid, tag):
        if cid and cid not in seen:
            seen.add(cid)
            out.append((cid, tag))

    me = session.get("localPlayerCellId")
    team = session.get("myTeam") or []
    for p in team:
        if p.get("cellId") == me:
            add(p.get("championId") or p.get("championPickIntent"), "mine")
    bench = session.get("benchChampions")
    ids = [b.get("championId") for b in bench] if bench is not None else session.get("benchChampionIds") or []
    for cid in ids:
        add(cid, "bench")
    if include_team:
        for p in team:
            if p.get("cellId") != me:
                add(p.get("championId"), "team")
    return out


def order_cards(cands, data):
    def key(c):
        s = data.summary(c[0])
        return s["rank"] if s else 10 ** 6

    ranked = sorted(cands, key=key)
    best = ranked[0][0] if len(ranked) > 1 and data.summary(ranked[0][0]) else None
    return [(cid, tag, cid == best) for cid, tag in ranked]


def needs_region_choice(settings, demo=False):
    """首次真实启动才需要问区服；已记住或演示模式不弹窗，默认值本身不算用户选择。"""
    return not demo and not bool(settings["region_chosen"])


def run():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="不连客户端，模拟一局完整流程")
    ap.add_argument("--minimized", action="store_true", help="启动时不显示控制台窗口")
    ap.add_argument("--refresh", action="store_true", help="启动时更新数据")
    args = ap.parse_args()
    winfx.set_dpi_aware()
    logging.basicConfig(filename=config.LOG_PATH, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(message)s")
    sys.excepthook = lambda *a: logger.error("未处理异常：\n%s", "".join(traceback.format_exception(*a)))
    # 面板只用 CPU 绘制，不创建任何显卡（OpenGL/D3D）上下文：不和游戏抢显卡，也避开各家显卡驱动的兼容问题
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    QApplication.setAttribute(Qt.AA_UseSoftwareOpenGL)
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    lock = QLockFile(os.path.join(config.DATA_DIR, "app.lock"))
    lock.setStaleLockTime(5000)
    if not lock.tryLock(200):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(None, "Hex Helper", "程序已经在运行（看看右下角托盘图标）。")
        return 0
    settings = config.Settings()
    if needs_region_choice(settings, args.demo):
        # 首次真实启动只问一次；旧版本已保存的 CN/TW 已在 Settings 里迁移为“已选择”，不再弹窗。
        from PySide6.QtWidgets import QInputDialog
        picker = QInputDialog()
        picker.setWindowTitle(webutil.VERSION_TITLE)
        picker.setLabelText("选择游戏服务器 ／ 選擇遊戲伺服器\n"
                            "国服使用简体译名；台服使用繁體譯名。之后可在设置页切换。")
        picker.setComboBoxItems(["国服 · 简体中文", "台服 · 繁體中文"])
        picker.setTextValue("台服 · 繁體中文" if settings["region"] == "TW" else "国服 · 简体中文")
        picker.setOkButtonText("启动 ／ 啟動")
        picker.setCancelButtonText("退出")
        if not picker.exec():
            lock.unlock()
            return 0
        settings.set("region", "TW" if picker.textValue().startswith("台服") else "CN")
        settings.set("region_chosen", True)
    ui.configure_region(settings["region"])
    h = Helper(qapp, args)
    if not args.minimized:
        h.control.show()
    h.load_data(force=args.refresh)
    code = qapp.exec()
    lock.unlock()
    if getattr(h, "restart_requested", False):
        # 必须等锁释放后再启动，否则新实例会被单实例锁挡住。
        if config.FROZEN:
            cmd = [sys.executable] + sys.argv[1:]
        else:
            cmd = [sys.executable, os.path.abspath(sys.argv[0])] + sys.argv[1:]
        try:
            subprocess.Popen(cmd, cwd=config.APP_DIR, close_fds=True)
        except OSError as e:
            logger.error("重启失败：%s", e)
    return code
