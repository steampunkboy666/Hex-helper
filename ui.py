"""界面：主题、图片加载、选人窗口、对局内点击穿透侧边面板、控制台窗口与托盘。"""
import hashlib
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QTimer, Signal, QUrl
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRegion, QKeySequence, QDesktopServices)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
                               QPlainTextEdit, QPushButton, QKeySequenceEdit, QScrollArea, QListWidget, QListWidgetItem,
                               QStackedWidget, QLayout, QButtonGroup, QSlider, QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget)

import advisor
import report
import layout
import webutil
import taiwan
import winfx

FONT = "Microsoft YaHei UI"
GOLD, TXT, DIM, GREEN, RED = "#e6c068", "#eef3f6", "#8da3b0", "#5ee0a0", "#ff6b6b"
YELLOW = "#f0b44c"
BG = QColor(8, 16, 24)
RARITY_COL = {0: "#c9d1d8", 1: "#f0c24b", 2: "#ff7ad9"}
TIER_COL = {"0": "#f0c24b", "1": "#f0c24b", "2": "#5ee0a0", "3": "#6cc0ff", "4": "#9aa7b2", "5": "#7a7f87"}
TAG_TEXT = {"mine": "当前", "bench": "板凳", "team": "队友"}


def configure_region(region):
    global display_text, FONT
    display_text = taiwan.traditional if region == "TW" else str
    FONT = "Microsoft JhengHei UI" if region == "TW" else "Microsoft YaHei UI"


display_text = str


class DisplayLabel(QLabel):
    def setText(self, text):
        super().setText(display_text(text))


def tier_text(t):
    value = str(t)
    return "OP" if value == "0" else "T" + value if value in ("1", "2", "3", "4", "5") else "暂无评级"


def pct(x, nd=1):
    return "—" if x is None else "%.*f%%" % (nd, x * 100)


def build_stats(b):
    """出装右侧说明：有场次显示场次，否则显示选取率。"""
    mark = " · 低样本" if b.get("lowSample") else ""
    tail = ("%d 场" % b["playCount"] if b.get("playCount") else "选取率 %s" % pct(b.get("pickRate"))) + mark
    return "胜率 %s" % pct(b.get("winRate")), tail


def esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- 图片加载（磁盘缓存 + 后台下载）
class ImageLoader(QObject):
    loaded = Signal(str)

    def __init__(self, cache_dir):
        super().__init__()
        self.dir = os.path.join(cache_dir, "img")
        os.makedirs(self.dir, exist_ok=True)
        self.pool, self.pending, self.mem = ThreadPoolExecutor(6), set(), {}

    def pixmap(self, url):
        if not url:
            return None
        if url in self.mem:
            return self.mem[url]
        path = os.path.join(self.dir, hashlib.sha1(url.encode()).hexdigest())
        if os.path.exists(path):
            pm = QPixmap(path)
            if not pm.isNull():
                self.mem[url] = pm
                return pm
            os.remove(path)
        if url not in self.pending:
            self.pending.add(url)
            self.pool.submit(self._dl, url, path)
        return None

    def _dl(self, url, path):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": webutil.UA})
            with urllib.request.urlopen(req, timeout=15) as r, open(path + ".part", "wb") as f:
                f.write(r.read())
            os.replace(path + ".part", path)
            self.loaded.emit(url)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.pending.discard(url)


class Ctx:
    """界面上下文：数据、图片、缩放。auto 为随分辨率自动计算的缩放（每个窗口各用一个 Ctx）。"""

    def __init__(self, data, loader, settings):
        self.data, self.loader, self.settings = data, loader, settings
        self.auto = 1.0

    panel_scale = 1.0

    def S(self, x):
        return max(1, round(x * float(self.settings["ui_scale"]) * self.auto * self.panel_scale))


def screens_info():
    """所有显示器（主屏在前）：原点为物理像素，w/h 为逻辑尺寸，dpr 为显示缩放，avail 为去掉任务栏的可用区域。"""
    out = []
    primary = QGuiApplication.primaryScreen()
    for s in [primary] + [x for x in QGuiApplication.screens() if x is not primary]:
        g, a = s.geometry(), s.availableGeometry()
        out.append({"x": g.x(), "y": g.y(), "w": g.width(), "h": g.height(), "dpr": s.devicePixelRatio(),
                    "avail": (a.x(), a.y(), a.width(), a.height())})
    return out


def logical_game(rect):
    """游戏窗口（物理像素）→ (所在屏幕, 该屏幕逻辑坐标下的 (l,t,w,h))。多显示器、不同显示缩放下都正确。"""
    s = layout.pick_screen(rect, screens_info())
    return s, layout.to_logical(rect, s)


def auto_scale(logical_h):
    """以 2560x1440（100% 缩放）为基准：1080p 约 0.84、4K 约 1.27；用平缓曲线，小屏也保证字看得清。"""
    return max(0.8, min(1.6, (max(480, logical_h) / 1440.0) ** 0.6))


# ---------------------------------------------------------------- 基础控件
def lab(text, size=12, color=TXT, bold=False, wrap=False, width=None, align=None):
    w = DisplayLabel(display_text(text))
    w.setStyleSheet("color:%s;font-family:'%s';font-size:%dpx;font-weight:%s;background:transparent;" % (
        color, FONT, size, "bold" if bold else "normal"))
    w.setTextFormat(Qt.RichText)
    w.setWordWrap(wrap)
    if width:
        w.setFixedWidth(width)
    if align:
        w.setAlignment(align)
    return w


class PixLabel(QWidget):
    """圆角图片：cover 填充；可加边框/变暗/角标。"""

    def __init__(self, ctx, url, w, h, radius=6, border=None, dim=False, badge=None, anchor=0.5):
        super().__init__()
        self.ctx, self.url, self.radius, self.border, self.dim, self.badge, self.anchor = \
            ctx, url, radius, border, dim, badge, anchor
        self.setFixedSize(w, h)
        ctx.loader.loaded.connect(self._on_loaded)

    def _on_loaded(self, url):
        if url == self.url:
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor(20, 34, 44))
        pm = self.ctx.loader.pixmap(self.url)
        if pm:
            sc = pm.scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
            sc.setDevicePixelRatio(self.devicePixelRatioF())
            off = (sc.height() / self.devicePixelRatioF() - self.height()) * self.anchor
            p.drawPixmap(0, int(-off), sc)
        if self.dim:
            p.fillRect(self.rect(), QColor(0, 0, 0, 150))
        p.setClipping(False)
        if self.border:
            p.setPen(QPen(QColor(self.border), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, self.radius, self.radius)
        if self.badge:
            d = max(14, self.width() // 3)
            p.setBrush(QColor(self.badge[1]))
            p.setPen(Qt.NoPen)
            p.drawEllipse(self.width() - d - 1, self.height() - d - 1, d, d)
            p.setPen(QColor("#06121a"))
            f = QFont(FONT, 1)
            f.setPixelSize(int(d * 0.72))
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(self.width() - d - 1, self.height() - d - 1, d, d), Qt.AlignCenter, self.badge[0])


class Banner(QWidget):
    """英雄卡片顶部：原画横幅 + 渐变 + 名字/梯队/排名。"""

    def __init__(self, ctx, hero, summ, tag, best, total, w, h):
        super().__init__()
        self.ctx, self.hero, self.summ, self.tag, self.best, self.total = ctx, hero, summ, tag, best, total
        self.setFixedSize(w, h)
        ctx.loader.loaded.connect(self._on_loaded)  # 绑定方法：卡片销毁时 Qt 会自动断开（lambda 不会，导致报错）

    def _on_loaded(self, url):
        if self.hero and url in (self.hero.get("splash"), self.hero.get("loading")):
            self.update()

    def paintEvent(self, _):
        S = self.ctx.S
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor(16, 28, 38))
        hero = self.hero
        pm = self.ctx.loader.pixmap(hero.get("splash") or hero.get("loading")) if hero else None
        if pm:
            sc = pm.scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            sc.setDevicePixelRatio(self.devicePixelRatioF())
            p.drawPixmap(0, int(-(sc.height() / self.devicePixelRatioF() - self.height()) * 0.18), sc)
        g = QLinearGradient(0, 0, self.width(), 0)
        g.setColorAt(0, QColor(8, 16, 24, 235))
        g.setColorAt(0.55, QColor(8, 16, 24, 150))
        g.setColorAt(1, QColor(8, 16, 24, 70))
        p.fillRect(self.rect(), g)
        title = hero["title"] if hero else "英雄"
        f = QFont(FONT)
        f.setPixelSize(S(19))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(TXT))
        p.drawText(S(12), S(32), title)
        f.setPixelSize(S(11))
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(GOLD if self.best else DIM))
        p.drawText(S(12), S(52), "%s · %s%s" % (hero["name"] if hero else "", TAG_TEXT[self.tag],
                                                "   ★ 优先选" if self.best else ""))
        if self.summ:
            col = QColor(TIER_COL.get(self.summ["tier"], DIM))
            bw, bh = S(46), S(26)
            r = QRectF(self.width() - bw - S(12), S(12), bw, bh)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(r, 6, 6)
            f.setPixelSize(S(15))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#0a1620"))
            p.drawText(r, Qt.AlignCenter, tier_text(self.summ["tier"]))
            f.setPixelSize(S(10))
            f.setBold(False)
            p.setFont(f)
            p.setPen(QColor("#c8d4dc"))
            p.drawText(QRectF(self.width() - S(120), S(42), S(108), S(16)), Qt.AlignRight,
                       "强度 %d/%d" % (self.summ["rank"], self.total))
        p.setClipping(False)
        p.setPen(QPen(QColor(GOLD if self.best else "#2c4a5a"), 2 if self.best else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)


class _Ctx0:
    """section_title 只用到 S()，控制台窗口不缩放。"""
    S = staticmethod(lambda x: x)


Ctx0 = _Ctx0()


def section_title(ctx, text):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, ctx.S(8), 0, ctx.S(2))
    lay.setSpacing(ctx.S(6))
    bar = QFrame()
    bar.setFixedSize(ctx.S(3), ctx.S(12))
    bar.setStyleSheet("background:%s;border-radius:1px;" % GOLD)
    lay.addWidget(bar)
    lay.addWidget(lab(text, ctx.S(11), GOLD, True))
    lay.addStretch()
    return w


def build_row(ctx, items, info_html, icon=40, name_w=60, show_prices=True, info_width=None, item_stats=False):
    """一行出装：图标+名称（含状态/价格）+右侧说明。items: [{name,icon,state,left}]"""
    S = ctx.S
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, S(2), 0, S(2))
    lay.setSpacing(S(4))
    for it in items:
        st = it.get("state")
        col = QWidget()
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(S(1))
        border = GOLD if st == "afford" else None
        badge = ("✓", GREEN) if st == "owned" else None
        cl.addWidget(PixLabel(ctx, it.get("icon"), S(icon), S(icon), 6, border, st == "owned", badge), 0, Qt.AlignHCenter)
        nm = lab(esc(it.get("name", "")), S(10), DIM if st == "owned" else TXT, wrap=True, width=S(name_w),
                 align=Qt.AlignHCenter | Qt.AlignTop)
        if item_stats:
            nm.setMinimumHeight(S(28))
        cl.addWidget(nm)
        if item_stats:
            rate = lab("%.1f%%" % (it["winRate"] * 100), S(11), GREEN if it["winRate"] >= .5 else RED,
                       True, align=Qt.AlignHCenter)
            rate.setObjectName("itemWinRate")
            games = lab("%s 场%s" % (format(it["games"], ','), " · 低样本" if it.get("lowSample") else ""),
                        S(9), YELLOW if it.get("lowSample") else DIM, align=Qt.AlignHCenter)
            games.setObjectName("itemGames")
            cl.addWidget(rate)
            cl.addWidget(games)
        if show_prices and st in ("afford", "todo"):
            cl.addWidget(lab("可购买" if st == "afford" else "还差 %d" % it.get("gap", it.get("left", 0)), S(10),
                             GREEN if st == "afford" else DIM, st == "afford", align=Qt.AlignHCenter), 0, Qt.AlignHCenter)
        lay.addWidget(col, 0 if info_html else 1, Qt.AlignTop)
    if not info_html:
        return w
    info = lab(info_html, S(11), DIM, wrap=info_width is not None,
               width=S(info_width) if info_width is not None else None)
    info.setObjectName("buildInfo")
    lay.addWidget(info, 1, Qt.AlignVCenter)
    return w


def aug_line(ctx, rows):
    return "&nbsp;&nbsp;".join(
        "%s <span style='color:%s'>%s</span>%s" % (
            esc(x["name"]), DIM,
            "%.0f%%" % (x["wr"] * 100) if x["wr"] is not None else tier_text(x["tier"]),
            "（低样本）" if x.get("low_sample") else "") for x in rows)


# ---------------------------------------------------------------- 选人阶段的英雄卡片
def age_text(ts, now=None):
    """时间戳 → “刚刚 / 25 分钟前 / 3 小时前 / 2 天前（11-07 21:30）”。"""
    if not ts:
        return "未知时间"
    secs = max(0, (now or time.time()) - ts)
    if secs < 120:
        rel = "刚刚"
    elif secs < 3600:
        rel = "%d 分钟前" % (secs // 60)
    elif secs < 86400:
        rel = "%d 小时前" % (secs // 3600)
    else:
        rel = "%d 天前" % (secs // 86400)
    return "%s（%s）" % (rel, time.strftime("%m-%d %H:%M", time.localtime(ts)))


def freshness(ctx, hid, short=False):
    """卡片上的“数据更新于 …”：绿色 = 12 小时内联网拿到的；黄色 = 更早的缓存；正在联网时标“更新中…”。"""
    d = ctx.data
    det = d.detail_cached(hid)
    ts = det["fetched_at"] if det else d.meta.get("fetched_at")
    busy = str(hid) in d.refreshing or "meta" in d.refreshing
    stale = (det is not None and d.detail_stale(hid)) or d.meta_stale()
    col = YELLOW if stale else GREEN
    text = age_text(ts)
    if short:
        text = text.split("（")[0]
    tail = " · <span style='color:%s'>更新中…</span>" % GOLD if busy else (" · 旧数据" if stale else "")
    return lab("<span style='color:%s'>● 数据更新于 %s</span>%s" % (col, text, tail), ctx.S(10 if short else 11), DIM)


class HeroCard(QFrame):
    def __init__(self, ctx, hid, tag, best, compact, summary_only=False, details_only=False):
        super().__init__()
        S, d = ctx.S, ctx.data
        hero, summ = d.hero(hid), d.summary(hid)
        self.setFixedWidth(S(346))
        self.setStyleSheet("HeroCard{background:rgba(14,26,36,255);border:1px solid %s;border-radius:10px;}" %
                           ("#a8863e" if best else "#25404f"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S(8), S(8), S(8), S(8))
        lay.setSpacing(S(2))
        if not details_only:
            lay.addWidget(Banner(ctx, hero, summ, tag, best, d.meta["total"], S(330), S(72)))
            if summ and summ["winRate"] is not None:
                if summ.get("games"):
                    text = ("%.1f万场" % (summ["games"] / 1e4)) if summ["games"] >= 10000 \
                        else ("%s 场" % format(summ["games"], ','))
                    games = " &nbsp; " + text + (" · 低样本" if summ.get("lowSample") else "")
                else:
                    games = ""
                lay.addWidget(lab("胜率 <b style='color:%s'>%.1f%%</b> &nbsp; 选取率 %s%s" % (
                    GREEN if summ["winRate"] >= 0.5 else RED, summ["winRate"] * 100, pct(summ.get("pickRate"), 2), games),
                    S(12), TXT))
            elif summ:
                lay.addWidget(lab("梯队 %s · 排名 %d（当前数据源 op.gg 不提供胜率）" % (tier_text(summ["tier"]), summ["rank"]),
                                  S(12), DIM))
            else:
                lay.addWidget(lab("暂无该英雄的统计数据", S(12), DIM))
        if summary_only:
            return
        det = d.detail_cached(hid)
        if not det:
            lay.addWidget(lab("正在获取出装与强化数据…", S(11), DIM))
            return
        lay.addWidget(freshness(ctx, hid))
        top = d.top_items(hid, 3)
        if top:
            lay.addWidget(section_title(ctx, "胜率最高的 3 件装备（不含鞋子）"))
            lay.addWidget(build_row(ctx, [{"name": i["name"], "icon": i["icon"]} for i in top], "<br>".join(
                "%.1f%% · %d场%s" % (i["winRate"] * 100, i["games"], " · 低样本" if i.get("lowSample") else "")
                for i in top)))
        old_src = det.get("build_source") == "douhun"
        lay.addWidget(section_title(ctx, "核心三件套（不含鞋子）" + ("（旧数据：douhunwiki.cn）" if old_src else "")))
        for b in d.builds(hid, 2 if compact else 3):
            items = [{"name": i["name"], "icon": i["icon"]} for i in b["items"]]
            wr, tail = build_stats(b)
            lay.addWidget(build_row(ctx, items, "%s<br><span style='color:%s'>%s</span><br>%s" % (
                esc(b.get("label", "")), GREEN if (b.get("winRate") or 0) >= .5 else DIM, wr, tail)))
        if not d.builds(hid, 1):
            lay.addWidget(lab("暂无出装数据（数据源暂不可用）", S(11), DIM))
        lay.addWidget(section_title(ctx, "推荐海克斯强化（该英雄胜率）"))
        n = 4 if compact else 5
        for key, name, rid in (("silver", "白银", 0), ("gold", "黄金", 1), ("prismatic", "棱彩", 2)):
            rows = [advisor.rate_augment(d, hid, e["augmentId"]) for e in det["augmentsByRarity"].get(key, [])[:n]]
            rows = [r for r in rows if r]
            if rows:
                lay.addWidget(lab("<b style='color:%s'>%s</b>&nbsp; %s" % (RARITY_COL[rid], name, aug_line(ctx, rows)),
                                  S(11), TXT, wrap=True))


class HeroRow(QFrame):
    """紧凑的一行：头像、梯队、胜率/排名、除鞋外胜率最高的 3 件装备、各稀有度最强的强化。客户端旁边空间小时使用。"""

    def __init__(self, ctx, hid, tag, best, summary_only=False, expand_button=None):
        super().__init__()
        S, d = ctx.S, ctx.data
        hero, summ = d.hero(hid), d.summary(hid)
        if summary_only:
            self.setMinimumWidth(S(300))
        else:
            self.setFixedWidth(S(320))
        self.setStyleSheet("HeroRow{background:rgba(14,26,36,255);border:1px solid %s;border-radius:8px;}" %
                           ("#a8863e" if best else "#25404f"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(S(6), S(5), S(6), S(5))
        lay.setSpacing(S(6))
        badge = (tier_text(summ["tier"]), TIER_COL.get(summ["tier"], DIM)) if summ else None
        lay.addWidget(PixLabel(ctx, hero["avatar"] if hero else None, S(46), S(46), 8, GOLD if best else None,
                               badge=badge), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(S(1))
        if summ and summ["winRate"] is not None:
            stat = "<span style='color:%s'>%.1f%%</span> · 第%d" % (GREEN if summ["winRate"] >= .5 else RED,
                                                                  summ["winRate"] * 100, summ["rank"])
        elif summ:
            stat = "排名 %d" % summ["rank"]
        else:
            stat = "无数据"
        col.addWidget(lab("<b>%s</b> <span style='color:%s'>%s%s</span> &nbsp;%s" % (
            esc(hero["title"] if hero else hid), GOLD if best else DIM, TAG_TEXT[tag], " ★" if best else "", stat),
            S(12), TXT))
        if summary_only:
            if expand_button is not None:
                col.itemAt(0).widget().setWordWrap(True)
                col.itemAt(0).widget().setMaximumWidth(S(175))
            lay.addLayout(col, 1)
            if expand_button is not None:
                lay.addWidget(expand_button)
            return
        det = d.detail_cached(hid)
        if not det:
            col.addWidget(lab("正在获取数据…", S(10), DIM))
        else:
            col.addWidget(freshness(ctx, hid, short=True))
            row = QHBoxLayout()
            row.setSpacing(S(2))
            for it in d.top_items(hid, 3):
                pl = PixLabel(ctx, it["icon"], S(22), S(22), 4)
                pl.setToolTip("%s 胜率 %.1f%%（%d 场%s）" % (
                    it["name"], it["winRate"] * 100, it["games"], "，低样本" if it.get("lowSample") else ""))
                row.addWidget(pl)
            row.addWidget(lab("除鞋胜率前三", S(9), DIM), 1)
            col.addLayout(row)
            augs = [rows[0] for _, rows in advisor.best_augments(d, hid, 1) if rows]
            col.addWidget(lab(" · ".join("<span style='color:%s'>%s</span>" % (RARITY_COL[a["rarity"]], esc(a["name"]))
                                         for a in augs), S(10), TXT, wrap=True, width=S(250)))
        lay.addLayout(col, 1)


class ChampSelectWindow(QWidget):
    """选人阶段：可拖动的悬浮窗，一排排英雄卡片。"""
    quit_requested = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.cards, self.collapsed, self.dismissed, self._drag = ctx, [], False, False, None
        self.details_expanded = False
        self.expanded_hero = None
        self.report = None   # 由主程序设置：把摆放结果写进日志，方便排查“挡住客户端”之类的问题
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QLayout.SetFixedSize)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("cs")
        self.frame.setStyleSheet("#cs{background:rgba(8,16,24,242);border:1px solid #a8863e;border-radius:12px;}")
        outer.addWidget(self.frame)
        self.lay = QVBoxLayout(self.frame)
        self.lay.setContentsMargins(10, 8, 10, 10)
        self.lay.setSpacing(6)
        self.head = QWidget()
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(4, 0, 4, 0)
        self.title = lab("选人参考", 13, TXT, True)
        self.info = lab("", 10, DIM)
        self.info.setWordWrap(True)
        hl.addWidget(self.title)
        hl.addStretch()
        for text, fn in (("收起", self.toggle), ("关闭", self.dismiss)):
            b = QPushButton(display_text(text))
            if text == "收起":
                self.collapse_button = b
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton{color:%s;background:rgba(255,255,255,0.06);border:none;border-radius:5px;"
                            "padding:3px 10px;font-family:'%s';font-size:11px;}QPushButton:hover{color:%s;"
                            "background:rgba(255,255,255,0.14);}" % (DIM, FONT, TXT))
            b.clicked.connect(fn)
            hl.addWidget(b)
        self.lay.addWidget(self.head)
        self.lay.addWidget(self.info)
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.lay.addWidget(self.body)

    def set_cards(self, cards):
        old_mine = next((c[0] for c in self.cards if c[1] == "mine"), None)
        new_mine = next((c[0] for c in cards if c[1] == "mine"), None)
        if self.details_expanded and self.expanded_hero == old_mine and new_mine:
            self.expanded_hero = new_mine
        elif self.expanded_hero not in {c[0] for c in cards}:
            self.details_expanded = False
            self.expanded_hero = None
        self.cards = cards
        self.render()

    def toggle_recommendations(self, hid=None):
        if hid is None:
            hid = next((c[0] for c in self.cards if c[1] == "mine"), None)
        self.details_expanded = not (self.details_expanded and self.expanded_hero == hid)
        self.expanded_hero = hid if self.details_expanded else None
        self.render()

    def recommendation_button(self, hid):
        expanded = self.details_expanded and self.expanded_hero == hid
        button = QPushButton(display_text("收起推荐" if expanded else "展开推荐"))
        button.setStyleSheet("QPushButton{background:#17303e;color:#e6c068;border:1px solid #34505e;border-radius:6px;padding:6px;}QPushButton:hover{background:#254553;}")
        button.clicked.connect(lambda checked=False, hero=hid: self.toggle_recommendations(hero))
        self.recommendation_buttons[hid] = button
        return button

    def recommendation_scroll(self, card, screen_height):
        cid, tag, best = card
        scroll = QScrollArea()
        scroll.setObjectName("heroRecommendations")
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(int(min(self.ctx.S(300), screen_height * 0.30)))
        scroll.setWidget(HeroCard(self.ctx, cid, tag, best, False, details_only=True))
        self.details_scroll = scroll
        return scroll

    def render(self):
        """Show all recommendation cards or a compact list with one expanded hero."""
        ctx, d = self.ctx, self.ctx.data
        screens = screens_info()
        cl = winfx.client_rect()
        scr = layout.pick_screen(cl, screens) if cl else screens[0]
        self._cl, self._avail = cl, scr["avail"]
        sx, sy, sw, sh = scr["avail"]
        ctx.auto = auto_scale(sh) * 0.85
        if cl:
            l, t, cw, ch = layout.to_logical(cl, scr)
        else:
            l, t, cw, ch = sx + sw / 2, sy, 0, sh
        width = ctx.S(346) + 22
        if l - sx >= width + 6:
            place, rx, ry, rw, rh = "left", sx, sy, l - sx - 6, sh
        elif sx + sw - (l + cw) >= width + 6:
            place, rx, ry, rw, rh = "right", l + cw + 6, sy, sx + sw - l - cw - 6, sh
        else:
            place, rx, ry, rw, rh = "overlay", l + 8, t + 48, width, sh
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if ctx.settings["champ_expand_mode"] == "all":
            self.recommendation_buttons = {}
            container = QWidget()
            cards_layout = QVBoxLayout(container)
            cards_layout.setContentsMargins(0, 0, 0, 0)
            cards_layout.setSpacing(8)
            ordered = [c for c in self.cards if c[1] == "mine"] + [c for c in self.cards if c[1] != "mine"]
            for cid, tag, best in ordered:
                cards_layout.addWidget(HeroCard(ctx, cid, tag, best, False))
            all_scroll = QScrollArea()
            all_scroll.setObjectName("allHeroRecommendations")
            all_scroll.setWidgetResizable(True)
            all_scroll.setFrameShape(QFrame.NoFrame)
            all_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            all_scroll.setWidget(container)
            all_scroll.setFixedHeight(int(min(container.sizeHint().height() + 4, sh * 0.76)))
            self.grid.addWidget(all_scroll, 0, 0)
        else:
            row = 0
            self.recommendation_buttons = {}
            mine = next((card for card in self.cards if card[1] == "mine"), None)
            if mine:
                cid, tag, best = mine
                current = QWidget()
                current.setObjectName("currentHero")
                current_layout = QVBoxLayout(current)
                current_layout.setContentsMargins(0, 0, 0, 0)
                current_layout.setSpacing(5)
                current_layout.addWidget(HeroCard(ctx, cid, tag, best, True, summary_only=True))
                self.expand_button = self.recommendation_button(cid)
                current_layout.addWidget(self.expand_button)
                self.grid.addWidget(current, row, 0)
                row += 1
                if self.details_expanded and self.expanded_hero == cid:
                    self.grid.addWidget(self.recommendation_scroll(mine, sh), row, 0)
                    row += 1
            others = [card for card in self.cards if card[1] != "mine"]
            if others:
                self.grid.addWidget(lab("可选英雄 · 按强度排序", ctx.S(11), DIM), row, 0)
                row += 1
                bench = QWidget()
                bench_layout = QVBoxLayout(bench)
                bench_layout.setContentsMargins(0, 0, 0, 0)
                bench_layout.setSpacing(4)
                for cid, tag, best in others:
                    button = self.recommendation_button(cid)
                    bench_layout.addWidget(HeroRow(ctx, cid, tag, best, summary_only=True, expand_button=button))
                    if self.details_expanded and self.expanded_hero == cid:
                        bench_layout.addWidget(self.recommendation_scroll((cid, tag, best), sh))
                bench_scroll = QScrollArea()
                bench_scroll.setObjectName("benchStrength")
                bench_scroll.setWidgetResizable(True)
                bench_scroll.setFrameShape(QFrame.NoFrame)
                bench_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                bench_scroll.setWidget(bench)
                bench_scroll.setFixedHeight(int(min(bench.sizeHint().height() + 4, sh * (0.30 if self.details_expanded and mine and self.expanded_hero == mine[0] else 0.62 if self.details_expanded else 0.48))))
                self.grid.addWidget(bench_scroll, row, 0)
                if self.details_expanded and (not mine or self.expanded_hero != mine[0]):
                    QTimer.singleShot(0, bench_scroll, lambda scroll=bench_scroll, target=self.details_scroll: scroll.ensureWidgetVisible(target, 0, 8))
        self.info.setText("%s 版 · %s" % (d.meta.get("version"), d.source_label()))
        for scroll in self.body.findChildren(QScrollArea):
            scroll.setStyleSheet("QScrollArea{background:#081018;border:none;}"
                                "QScrollArea>QWidget>QWidget{background:#081018;}"
                                "QScrollBar:vertical{background:#112631;width:7px;margin:0;}"
                                "QScrollBar::handle:vertical{background:#34505e;border-radius:3px;min-height:22px;}"
                                "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
                                "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:none;}")
        self._place = (place, rx, ry, rw, rh, t, l)
        self.relayout()

    def follow_client(self):
        """客户端被移动/改变大小后，窗口跟着重新摆放（用户手动拖过则不动）。"""
        if getattr(self, "_moved", False) or not self.isVisible():
            return
        cl = winfx.client_rect()
        old = getattr(self, "_cl", None)
        if (cl is None) != (old is None) or (cl and old and max(abs(a - b) for a, b in zip(cl, old)) > 12):
            self.render()

    def relayout(self):
        self.collapse_button.setText(display_text("展开" if self.collapsed else "收起"))
        self.body.setVisible(not self.collapsed)
        self.adjustSize()
        if getattr(self, "_moved", False) or not getattr(self, "_place", None):
            return
        place, rx, ry, rw, rh, ct, cx = self._place
        W, H = self.width(), self.height()
        if place == "left":      # 右边缘贴住客户端左边缘，顶部与客户端对齐
            x, y = rx + rw - W, (ct if ct is not None else ry)
        elif place == "top":     # 下边缘贴住客户端上边缘，左侧与客户端对齐
            x, y = (cx if cx is not None else rx), ry + rh - H
        else:
            x, y = rx, (ct if ct is not None and place == "right" else ry)
        ax, ay, aw, ah = getattr(self, "_avail", None) or screens_info()[0]["avail"]
        x = min(max(ax, x), ax + aw - W)
        y = min(max(ay, y), ay + ah - H)
        self.move(int(x), int(y))

    def toggle(self):
        self.collapsed = not self.collapsed
        self.relayout()

    def dismiss(self):
        self.dismissed = True
        self.hide()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, _):
        self._drag = None


# ---------------------------------------------------------------- 对局内侧边面板（点击穿透）
class PanelFrame(QFrame):
    """面板底板：自己画圆角半透明底和金边（离屏渲染时样式表背景不可靠）。"""

    def __init__(self, alpha, opaque=False):
        super().__init__()
        self.alpha, self.opaque = alpha, opaque

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.opaque:  # 不透明：四角也填满底色，窗口不需要逐像素透明
            p.fillRect(self.rect(), QColor(8, 16, 24))
        p.setBrush(QColor(8, 16, 24, 255 if self.opaque else self.alpha))
        p.setPen(QPen(QColor(230, 192, 104, 150), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)


class SidePanel(QWidget):
    equipment_lock_changed = Signal()
    """停靠在游戏画面一侧；不抢焦点、鼠标穿透。

    性能要点（游戏里闪屏/掉帧的根源在这里）：内容在屏幕外的控件树里排版，渲染成一张图后，
    悬浮窗只负责把这张图画出来。窗口创建一次、位置/尺寸不变就不动它，内容没变就不重绘，
    因此不会出现“销毁重建控件 → 闪一下”，也不会反复 SetWindowPos 置顶。"""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus |
                            Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        # 防闪烁模式下面板是不透明的普通窗口：逐像素透明的分层窗口盖在游戏上，
        # 在开启动态刷新率（G-Sync/FreeSync）时更容易让显卡在两种显示方式之间来回切换而闪屏
        self.safe = bool(ctx.settings["overlay_safe"])
        if not self.safe:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.frame, self._pm, self._digest, self._rect, self._pos = None, None, None, None, None
        self.preview_sink = None
        self._styled = False
        self._offer_compact = False
        self._fit, self._last, self._refit, self._mode = 1.0, None, False, "shop"
        self.extent, self._side, self._dpr = {}, "right", 1.0   # 实测的商店/卡片左右边缘；当前停靠侧；显示缩放
        self._scr, self._lg = screens_info()[0], (0, 0, 1920, 1080)
        self.phys_rect = None  # 面板在屏幕上的物理像素区域，画面识别时涂黑它
        self.equipment_locked = True
        self._drag_offset = None
        self.lock_button = QPushButton(display_text("解锁"), self)
        self.lock_button.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.lock_button.setAttribute(Qt.WA_ShowWithoutActivating)
        self.lock_button.setFixedSize(44, 24)
        self.lock_button.setFocusPolicy(Qt.NoFocus)
        self.lock_button.setStyleSheet("QPushButton{background:#17303e;color:#e6c068;border:1px solid #7c693d;border-radius:5px;font-family:'%s';font-size:11px;}QPushButton:hover{background:#294553;}" % FONT)
        self.lock_button.clicked.connect(self.toggle_equipment_lock)
        self._later = QTimer(self, singleShot=True, interval=150)
        self._later.timeout.connect(self._present)
        ctx.loader.loaded.connect(self._image_loaded)

    def _image_loaded(self, _url):
        if self.isVisible() or self.preview_sink:
            self._later.start()

    def set_safe_mode(self, enabled):
        """重建原生句柄以切换透明背景，保留锁定状态与已保存的位置。"""
        enabled = bool(enabled)
        if enabled == self.safe:
            return
        visible = self.isVisible()
        self._later.stop()
        self.lock_button.hide()
        self.hide()
        self.destroy()  # Qt 不保证已创建窗口直接切换透明属性；重新创建原生窗口
        self.safe = enabled
        self.setAttribute(Qt.WA_TranslucentBackground, not enabled)
        self.setAttribute(Qt.WA_NoSystemBackground, not enabled)
        self._styled = False
        self._digest = self._pm = None
        if visible and self._last:
            self._last()

    def _equipment_input(self):
        transparent = self._mode != "shop" or self.equipment_locked
        if bool(self.windowFlags() & Qt.WindowTransparentForInput) != transparent:
            self.setWindowFlag(Qt.WindowTransparentForInput, transparent)
            self._styled = False
        self.setCursor(Qt.ArrowCursor if transparent else Qt.SizeAllCursor)

    def toggle_equipment_lock(self):
        if self._mode != "shop":
            return
        if not self.equipment_locked:
            self.save_equipment_position()
        self.equipment_locked = not self.equipment_locked
        self._drag_offset = None
        self.lock_button.setText(display_text("解锁" if self.equipment_locked else "锁定"))
        self._equipment_input()
        self._digest = None
        self._present()
        self.equipment_lock_changed.emit()

    def _sync_lock_button(self):
        if self._mode != "shop" or not self.isVisible():
            self.lock_button.hide()
            return
        S = self.ctx.S
        self.lock_button.setFixedSize(max(42, S(44)), max(24, S(23)))
        self.lock_button.move(self.x() + self.width() - self.lock_button.width() - S(8), self.y() + S(8))
        self.lock_button.show()
        winfx.overlay_style(int(self.lock_button.winId()), click_through=False, exclude_capture=not self.safe)

    def move_equipment(self, pos):
        l, t, w, h = self._lg
        x = max(l, min(pos.x(), l + max(0, w - self.width())))
        y = max(t, min(pos.y(), t + max(0, h - self.height())))
        self._pos = (round(x), round(y))
        self.move(*self._pos)
        self.phys_rect = tuple(round(v) for v in layout.to_native((x, y, self.width(), self.height()), self._scr))
        self._sync_lock_button()

    def save_equipment_position(self):
        l, t, w, h = self._lg
        self.ctx.settings.set("equipment_position", [round(max(0, min(1, (self.x() - l) / max(1, w - self.width()))), 6),
                                                     round(max(0, min(1, (self.y() - t) / max(1, h - self.height()))), 6)])

    def mousePressEvent(self, event):
        if self._mode == "shop" and not self.equipment_locked and event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move_equipment(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None and event.button() == Qt.LeftButton:
            self._drag_offset = None
            self.save_equipment_position()
            event.accept()

    # 面板放大 1.3 倍，但宽度不超过“画面边缘到游戏界面之间的空白”。商店/三选一的左右边缘优先用实测值
    # （不同机器上商店可能被拖动过、界面缩放不同）；没测到时用默认值：三选一卡片外框约距画面中心 0.56 倍画面高度，
    # 商店面板约 0.52 倍（实测 2560x1440，界面按高度缩放）。
    BASE_W, BIGGER, MARGIN = 372, 1.3, 12
    CLEAR = {"offer": 0.56, "shop": 0.68, "ov": 0.53}

    def set_extent(self, mode, ext):
        """画面线程量到的左右边缘（占画面宽度的比例，某一侧可为 None）。变化明显时返回 True。"""
        old = self.extent.get(mode)
        if old and ext:   # 某一侧这次没量到就沿用上次的
            ext = tuple(n if n is not None else o for n, o in zip(ext, old))
        self.extent[mode] = ext
        if old is None or ext is None:
            return old != ext
        return any((a is None) != (b is None) or (a is not None and abs(a - b) > 0.012) for a, b in zip(old, ext))

    def _fresh(self, rect, mode="shop"):
        if self.frame is not None:
            self.frame.deleteLater()
        if not self._refit:
            self._fit = 1.0
            self._offer_compact = False
        self._mode = mode
        if mode != "shop":
            self.equipment_locked = True
            self._drag_offset = None
            self.lock_button.setText(display_text("解锁"))
            self.lock_button.hide()
        self._equipment_input()
        scr, (l, t, w, h) = logical_game(rect)
        self._scr, self._lg = scr, (l, t, w, h)
        self._dpr = scr["dpr"]
        ext = (None, None) if mode == "shop" else self.extent.get(mode) or (None, None)
        half = self.CLEAR[mode] * h / w
        # 实测值只用来“扩大”避让范围（商店被拖动/界面缩放更大时），不用来缩小：
        # 面板很暗时前后对比可能只看出一部分，量小了会让面板压到商店上；量大了最多让面板窄一点。
        xl = min(ext[0], 0.5 - half) if ext[0] is not None else 0.5 - half
        xr = max(ext[1], 0.5 + half) if ext[1] is not None else 0.5 + half
        free = {"left": xl * w - self.MARGIN, "right": (1 - xr) * w - self.MARGIN}
        scale_key = {"offer": "offer_scale", "shop": "shop_scale"}.get(mode)
        self.ctx.panel_scale = float(self.ctx.settings[scale_key]) if scale_key else 1.0
        global_scale = float(self.ctx.settings["ui_scale"])
        ui = global_scale * self.ctx.panel_scale
        want = auto_scale(h) * self.BIGGER
        base_width = 300 if mode == "shop" and self.ctx.settings["shop_display_mode"] != "original" else self.BASE_W
        wanted_w = base_width * ui * want
        pref = self.ctx.settings["dock_side"]
        other = "left" if pref == "right" else "right"
        # 偏好的一侧放得下就用它；放不下就换到空白更大的一侧（比如商店被拖到了偏好的那一侧）
        # Held equipment has no shop geometry to avoid: honor the user's side.
        # Tolerate subpixel differences for other modes so symmetric space cannot flip sides.
        side = pref if mode == "shop" or free[pref] >= 0.8 * wanted_w or free[pref] >= free[other] - 1.0 else other
        self._side = side
        if mode == "offer" and free[side] > 0:
            # 字体和面板宽度各自受空间限制，窗口已用满一侧时避免字号反复放大再缩小。
            k = min(want, max(0.65, free[side] / base_width) / ui)
        elif mode == "shop":
            # 以原有停靠尺寸为 100%，独立缩放只受游戏边界和可用高度约束。
            normal = max(0.55, min(want, free[side] / (self.BASE_W * global_scale)))
            k = min(normal, max(1, w - 2 * self.MARGIN) / (base_width * ui))
        else:
            k = max(0.55, min(want, free[side] / (base_width * ui))) if free[side] > 0 else 0.55
        self.ctx.auto = k * self._fit
        S = self.ctx.S
        a = int(255 * float(self.ctx.settings["panel_opacity"]))
        self.frame = PanelFrame(a, self.safe)  # 无父控件、不显示：只用来排版和渲染
        if mode == "offer" and free[side] > 0:
            # 缩小文字以适应高度时，保留可用宽度，避免说明被挤成更多行。
            width = max(1, min(round(base_width * ui * k), int(free[side])))
        else:
            width = S(base_width)
        self.frame.setFixedWidth(width)
        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(S(12), S(10), S(12), S(10))
        lay.setSpacing(S(3))
        return lay

    def paintEvent(self, _):
        if self._pm is not None:
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawPixmap(0, 0, self._pm)

    def _present(self):
        """把排好版的内容渲染成图；与上一张一致就什么都不做。"""
        if self.frame is None or self._rect is None:
            return
        fr = self.frame
        fr.layout().activate()
        fr.resize(fr.width(), self._frame_height())
        dpr = self._dpr
        pm = QPixmap(int(fr.width() * dpr), int(fr.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(8, 16, 24) if self.safe else Qt.transparent)
        fr.render(pm, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)  # 不画窗口底色：圆角外保持透明
        digest = hashlib.md5(bytes(pm.toImage().constBits())).digest() + bytes(self._side, "ascii") + repr((self._lg, self.ctx.settings["equipment_position"] if self._mode == "shop" else None)).encode("ascii")
        if digest == self._digest and (self.isVisible() or self.preview_sink):
            return
        self._digest, self._pm = digest, pm
        if self.preview_sink:
            self.preview_sink(pm)
            return
        size = fr.size()
        if self.size() != size:
            self.setFixedSize(size)
        l, t, w, h = self._lg   # 游戏窗口在其所在屏幕上的逻辑坐标
        # 水平贴着游戏画面的左/右边缘；竖直方向固定在“比分栏下方”，不往下压到小地图/装备栏
        top = float(self.ctx.settings["panel_top"])
        x = l + w - size.width() - self.MARGIN if self._side == "right" else l + self.MARGIN
        y = t + h * top
        saved = self.ctx.settings["equipment_position"]
        if self._mode == "shop":
            if self._drag_offset is not None:
                x, y = self.x(), self.y()
            elif isinstance(saved, (list, tuple)) and len(saved) == 2 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in saved):
                x = l + max(0, w - size.width()) * saved[0]
                y = t + max(0, h - size.height()) * saved[1]
            x = max(l, min(x, l + max(0, w - size.width())))
            y = max(t, min(y, t + max(0, h - size.height())))
        pos = (int(x), int(y))
        if pos != self._pos:
            self._pos = pos
            self.move(*pos)
        if not self.isVisible():
            if not self._styled:
                # 普通模式：不出现在截屏里（本程序截图时也会再涂黑一次）。防闪烁模式不用这个特殊显示属性，只靠涂黑
                winfx.overlay_style(int(self.winId()), click_through=self._mode != "shop" or self.equipment_locked, exclude_capture=not self.safe)
                self._styled = True
            self.show()
            winfx.raise_topmost(int(self.winId()))
        nat = layout.to_native((pos[0], pos[1], size.width(), size.height()), self._scr)
        self.phys_rect = tuple(int(v) for v in nat)
        self.update()
        self._sync_lock_button()

    def dismiss(self):
        self._later.stop()  # 取消已排队的图片重绘，避免隐藏后被 _present 再次显示
        if not self.equipment_locked:
            self.save_equipment_position()
        self.equipment_locked = True
        self._drag_offset = None
        self.lock_button.setText(display_text("解锁"))
        self.lock_button.hide()
        self._equipment_input()
        if self.isVisible():
            self.hide()
        self._digest, self.phys_rect = None, None

    def header(self, lay, hid, title, sub):
        S, d = self.ctx.S, self.ctx.data
        hero = d.hero(hid) if hid else None
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, S(2))
        rl.setSpacing(S(8))
        rl.addWidget(PixLabel(self.ctx, hero["avatar"] if hero else None, S(40), S(40), 8, GOLD))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(lab(title, S(15), TXT, True))
        col.addWidget(lab(sub, S(11), DIM))
        rl.addLayout(col, 1)
        if self._mode == "shop":
            rl.addSpacing(self.lock_button.width() + S(8))
        lay.addWidget(row)

    # -- 商店
    def show_shop(self, hid, owned, gold, game_rect):
        self._last = lambda: self.show_shop(hid, owned, gold, game_rect)
        ctx, d, S = self.ctx, self.ctx.data, self.ctx.S
        original = ctx.settings["shop_display_mode"] == "original"
        mode = "original" if original else "simple"
        prefix = "shop_" + mode + "_"
        count = 1 if ctx.settings[prefix + "build_count"] == 1 else 3
        purchase = bool(ctx.settings[prefix + "purchase_status"])
        lay = self._fresh(game_rect)
        hero, summ = d.hero(hid) if hid else None, d.summary(hid) if hid else None
        sub = ("%s · 胜率 %s" % (tier_text(summ["tier"]), pct(summ["winRate"]))) if summ and summ["winRate"] is not None else "数据 %s 版" % d.meta.get("version")
        if purchase:
            sub += " &nbsp;|&nbsp; 金币 %d" % gold
        self.header(lay, hid, "推荐出装 · %s" % (hero["title"] if hero else "未识别英雄"), sub)
        def prepare(rows):
            result = [dict(item, gap=max(0, item["left"] - gold)) for item in rows]
            if not purchase:
                for item in result:
                    item.pop("state", None)
            return result
        if not hid or not d.detail_cached(hid):
            lay.addWidget(lab("正在获取英雄数据…", S(12), DIM))
        else:
            top = advisor.top_items_model(d, hid, owned, gold)
            if top:
                lay.addWidget(section_title(ctx, "胜率最高的 3 件装备（不含鞋子）"))
                items = prepare(top)
                if original:
                    info = "<br>".join("<span style='color:%s'>%s</span> %.1f%% · %d场%s" % (
                        GREEN if i["winRate"] >= .5 else RED, esc(i["name"]), i["winRate"] * 100, i["games"],
                        " · 低样本" if i.get("lowSample") else "") for i in top)
                    lay.addWidget(build_row(ctx, items, info, icon=44, name_w=60, show_prices=purchase, info_width=128))
                else:
                    lay.addWidget(build_row(ctx, items, "", icon=44, name_w=80, show_prices=purchase, item_stats=True))
            lay.addWidget(section_title(ctx, "核心三件套（不含鞋子）"))
            for build in advisor.shop_model(d, hid, owned, gold, count):
                items = prepare(build["items"])
                wr, tail = build_stats({"winRate": build["winRate"], "playCount": build["play"], "pickRate": build["pick"]})
                info = "<span style='color:%s'>%s</span><br>%s" % (GREEN if (build["winRate"] or 0) >= .5 else DIM, wr, tail)
                if original:
                    info = esc(build["label"] + (" · " + d.source_label(build["source"]) if build.get("source") else "")) + "<br>" + info
                if purchase:
                    info += "<br>" + ("全部已购" if build["left"] == 0 else "还需 %d 金币" % build["left"])
                lay.addWidget(build_row(ctx, items, info, icon=44, name_w=60 if original else 56,
                                        show_prices=purchase, info_width=128 if original else 80))
        if original:
            item_stats = ((d.detail_cached(hid) or {}).get("itemStats") or {}) if hid else {}
            source = "单件装备：%s" % d.source_label(item_stats["source"]) if item_stats.get("source") else "暂无单件装备统计"
            legend = "绿色√ 已拥有 · 金边 当前买得起 · " if purchase else ""
            lay.addWidget(lab(legend + source, S(10), DIM, wrap=True))
        self._place(game_rect)

    # -- 海克斯
    def show_offer(self, hid, ev, game_rect):
        if self.ctx.settings["offer_display_mode"] == "detailed":
            from detailed_offer import render_offer
            return render_offer(self, hid, ev, game_rect)
        self._last = lambda: self.show_offer(hid, ev, game_rect)
        ctx, d, S = self.ctx, self.ctx.data, self.ctx.S
        lay = self._fresh(game_rect, "offer")
        hero = d.hero(hid) if hid else None
        detail = d.detail_cached(hid) or {}
        source = detail.get("aug_source")
        label = d.source_label(source) if source else "暂无统计"
        if source == "opgg":
            label += " 梯队"
        self.header(lay, hid, "海克斯强化 · %s" % (hero["title"] if hero else "未识别英雄"),
                    "本次评分已选 %d 个 &nbsp;|&nbsp; 强化数据 %s" % (len(ev["chosen"]), esc(label)))
        self._offer_build_reference = next(iter(d.builds(hid, 1)), None) if hid and ctx.settings["aug_notes"] else None
        self._n_opts = len(ev["options"])
        for i, option in enumerate(ev["options"]):
            lay.addWidget(self._option(option, i + 1))
        if ev["chosen"]:
            chosen = QWidget()
            chips = QGridLayout(chosen)
            chips.setContentsMargins(0, S(5), 0, 0)
            chips.setHorizontalSpacing(S(12))
            for i, item in enumerate(ev["chosen"]):
                chip = QWidget()
                row = QHBoxLayout(chip)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(S(5))
                row.addWidget(PixLabel(ctx, item.get("icon"), S(22), S(22), 4))
                row.addWidget(lab("已选 · " + esc(item["name"]), S(10), DIM, wrap=True), 1)
                chips.addWidget(chip, i // 2, i % 2)
            lay.addWidget(chosen)
        self._place(game_rect)

    def _option(self, o, idx):
        ctx, S = self.ctx, self.ctx.S
        box = QFrame()
        box.setObjectName("opt")
        best = o.get("best")
        box.setStyleSheet("#opt{background:%s;border:1px solid %s;border-radius:9px;}" % (
            "rgba(230,192,104,0.09)" if best else "rgba(255,255,255,0.035)", GOLD if best else "#25404f"))
        outer = QVBoxLayout(box)
        compact = bool(self._offer_compact)
        outer.setContentsMargins(S(8 if compact else 12), S(6 if compact else 10),
                                 S(8 if compact else 12), S(6 if compact else 10))
        outer.setSpacing(S(4 if compact else 8))
        header = QHBoxLayout()
        header.setSpacing(S(8))
        pos = {1: "左", 2: "中", 3: "右"}[idx] if self._n_opts == 3 else "第%d张" % idx
        header.addWidget(lab(pos, S(11), DIM), 0, Qt.AlignVCenter)
        icon_size = S(24 if compact else 30)
        header.addWidget(PixLabel(ctx, o.get("icon"), icon_size, icon_size, 6, RARITY_COL[o["rarity"]]))
        header.addWidget(lab("<b>%s</b> <span style='color:%s'>%s</span>" % (
            esc(o["name"]), RARITY_COL[o["rarity"]], o["rname"]), S(13), TXT, wrap=True), 1)
        badge = "★ 首选" if best else "第%d选" % o["order"] if o.get("order") else "暂无排名"
        header.addWidget(lab(badge, S(12), GOLD if best else DIM, best))
        outer.addLayout(header)
        metrics = QHBoxLayout()
        metrics.setSpacing(S(8 if compact else 14))
        metrics.addWidget(lab(tier_text(o.get("tier")), S(18), TIER_COL.get(o.get("tier"), DIM), True))
        winrate = "%.1f%%" % (o["wr"] * 100) if o.get("wr") is not None else "—"
        metrics.addWidget(lab("<span style='font-size:%dpx;color:%s'>胜率</span> <b>%s</b>" % (S(10), DIM, winrate), S(18), GREEN if (o.get("wr") or 0) >= .5 else DIM))
        score = "%.1f" % (o["final"] * 100) if o.get("final") is not None else "—"
        metrics.addWidget(lab("<span style='font-size:%dpx;color:%s'>综合</span> <b>%s</b>" % (S(10), DIM, score), S(18), TXT))
        metrics.addStretch()
        outer.addLayout(metrics)
        if o.get("source") != "hero":
            outer.addWidget(lab("暂无该英雄统计 · 不参与推荐排序", S(10), DIM, wrap=True))
        if o.get("low_sample"):
            count = "仅 %s 场" % format(o["play"], ',') if o.get("play") is not None else "样本不足"
            outer.addWidget(lab("<span style='color:%s'>低样本</span>（%s），保留原始统计但不优先推荐" % (YELLOW, count),
                                S(10), DIM, wrap=True))
        if not compact:
            divider = QFrame()
            divider.setFrameShape(QFrame.HLine)
            divider.setStyleSheet("color:#29404a;")
            outer.addWidget(divider)
        advice = QVBoxLayout()
        advice.setSpacing(S(1 if compact else 4))
        def line(title, text, color=TXT):
            advice.addWidget(lab("<span style='color:%s'>%s</span>　%s" % (DIM, title, text), S(11), color, wrap=True))
        note = o.get("note") if ctx.settings["aug_notes"] else None
        fc = {"高": GREEN, "中": GOLD, "一般": DIM}.get(o.get("fit"), DIM)
        styles = " / ".join(esc(x) for x in note["styles"]) if note and note["styles"] else "通用"
        line("套路推断" if o.get("source") != "hero" else "套路", "<b style='color:%s'>%s</b> · 适配%s" % (GOLD, styles, o["fit"]))
        ci = o.get("combo_info")
        if ci:
            need = [x for x in ci["others"] if x not in ci["have"]]
            line("组合", ("已选 " + "、".join(esc(x) for x in ci["have"]) + "；" if ci["have"] else "") +
                 ("再拿 " + " ＋ ".join(esc(x) for x in need) if need else "已凑齐"), GOLD)
            line("统计", "完整组合胜率 <b>%.1f%%</b> · %d场" % (ci["winRate"] * 100, ci["games"]), GREEN)
            if ci.get("lowSample"):
                line("统计", "组合样本较少，保留原始数据但不优先推荐", YELLOW)
        if note:
            for text in note["links"]:
                line("联动", esc(text))
            if note["warn"]:
                line("注意", esc(note["warn"]), YELLOW)
            build = note.get("build")
            if build and build.get("items"):
                line("出装", esc(build["label"]) + (" · 胜率%.0f%%" % (build["winRate"] * 100) if build.get("winRate") else "") + "：" + " → ".join(esc(x) for x in build["items"]))
            else:
                if note.get("nobuild"):
                    line("出装说明", "该英雄较少走对应路线，可参考常规出装")
                reference = getattr(self, "_offer_build_reference", None)
                if reference:
                    line("常规出装参考", " → ".join(esc(item["name"]) for item in reference["items"]))
                else:
                    line("出装参考", "暂无完整出装数据", DIM)
        else:
            line("适配", esc(o["fit_reason"]), fc)
        if o.get("follow") and compact:
            choices = ("<span style='color:%s'>%s%s</span>" % (
                RARITY_COL[item["rarity"]], esc(item["name"]),
                ("（组合）" if item.get("combo_mate") else "") + ("（低样本）" if item.get("low_sample") else "")
            ) for item in o["follow"])
            line("后续搭配", " · ".join(choices), DIM)
        elif o.get("follow"):
            advice.addWidget(lab("后续搭配", S(10), DIM))
            follow = QHBoxLayout()
            follow.setSpacing(S(10))
            used = 0
            chip_room = self.frame.width() - S(48)
            for item in o["follow"]:
                chip = QWidget()
                cell = QHBoxLayout(chip)
                cell.setContentsMargins(0, 0, 0, 0)
                cell.setSpacing(S(4))
                cell.addWidget(PixLabel(ctx, item.get("icon"), S(20), S(20), 4))
                cell.addWidget(lab(esc(item["name"]) + (" · 组合" if item.get("combo_mate") else "") +
                                   (" · 低样本" if item.get("low_sample") else ""), S(10), RARITY_COL[item["rarity"]]))
                width = chip.sizeHint().width()
                if used and used + S(10) + width > chip_room:
                    follow.addStretch()
                    advice.addLayout(follow)
                    follow = QHBoxLayout()
                    follow.setSpacing(S(10))
                    used = 0
                follow.addWidget(chip)
                used += width + (S(10) if used else 0)
            follow.addStretch()
            advice.addLayout(follow)
        outer.addLayout(advice)
        return box

    def show_overview(self, hid, game_rect):
        self._last = lambda: self.show_overview(hid, game_rect)
        ctx, d, S = self.ctx, self.ctx.data, self.ctx.S
        lay = self._fresh(game_rect, "ov")
        hero = d.hero(hid) if hid else None
        self.header(lay, hid, "强化速查 · %s" % (hero["title"] if hero else "未识别英雄"), "该英雄各稀有度胜率最高的海克斯")
        for name, rows in advisor.best_augments(d, hid, 5):
            if rows:
                rid = rows[0]["rarity"]
                lay.addWidget(lab("<b style='color:%s'>%s</b>" % (RARITY_COL[rid], name), S(12)))
                lay.addWidget(lab(aug_line(ctx, rows), S(11), TXT, wrap=True))
        self._place(game_rect)

    def _frame_height(self):
        lay = self.frame.layout()
        if self._mode == "offer":
            height = lay.heightForWidth(self.frame.width())
            if height >= 0:
                return height
        return lay.sizeHint().height()

    def _place(self, rect):
        self._rect = rect
        fr = self.frame
        fr.layout().activate()
        h = self._frame_height()
        room = (float(self.ctx.settings["panel_bottom"]) - float(self.ctx.settings["panel_top"])) * self._lg[3]
        offer_mode = self._mode == "offer"
        if h > room and self._last:
            if offer_mode and not self._offer_compact:
                self._offer_compact = True
            elif self._fit > (0.25 if offer_mode else 0.55):
                ratio = room / h
                self._fit *= max(0.55, min(0.96, ratio) if offer_mode else ratio)
            else:
                self._present()
                return
            self._refit = True
            try:
                self._last()
            finally:
                self._refit = False
            return
        self._present()


# ---------------------------------------------------------------- 赛后战报
class Bar(QWidget):
    """横条：按比例填充。"""

    def __init__(self, frac, color, w, h):
        super().__init__()
        self.frac, self.color = max(0.0, min(1.0, frac)), color
        self.setFixedSize(w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(QRectF(self.rect()), 3, 3)
        if self.frac > 0:
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(QRectF(0, 0, max(4, self.width() * self.frac), self.height()), 3, 3)


def report_card(ctx, rep):
    """战报卡片（一张可以保存/分享的图）。"""
    d = ctx.data
    fr = PanelFrame(255, True)
    fr.setFixedWidth(620)
    lay = QVBoxLayout(fr)
    lay.setContentsMargins(18, 14, 18, 12)
    lay.setSpacing(4)
    res = {True: ("胜利", GREEN), False: ("失败", RED), None: ("对局结束", DIM)}[rep["win"]]
    mins, secs = divmod(rep["length"], 60)
    lay.addWidget(lab("<span style='color:%s'>%s</span> &nbsp;<span style='color:%s;font-size:12px'>%s · 时长 %d:%02d</span>" % (
        res[1], res[0], DIM, time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["time"])), mins, secs), 20, TXT, True))
    lay.addWidget(lab(esc(report.verdict(rep)), 16, GOLD, True))
    every = [r for t in rep["teams"] for r in t["players"]]
    mx = max([r["dmg"] for r in every] + [1])
    for t in rep["teams"]:
        lay.addWidget(section_title(Ctx0, "%s · %s" % ("我方" if t["mine"] else "敌方", "胜利" if t["win"] else "失败")))
        for r in t["players"]:
            row = QFrame()
            row.setObjectName("prow")
            if r["local"]:
                row.setStyleSheet("#prow{background:rgba(230,192,104,0.13);border-radius:6px;}")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(4, 2, 4, 2)
            rl.setSpacing(8)
            hero = d.hero(r["cid"]) if r["cid"] else None
            rl.addWidget(PixLabel(ctx, hero["avatar"] if hero else None, 30, 30, 6,
                                  GOLD if r.get("badge") == "MVP" else None))
            rl.addWidget(lab("<b>%s</b><br><span style='color:%s;font-size:10px'>%s</span>" % (
                esc(hero["title"] if hero else "?"), DIM, esc(r["name"])), 12, GOLD if r["local"] else TXT, width=104))
            rl.addWidget(lab("%d / <span style='color:%s'>%d</span> / %d" % (r["k"], RED, r["d"], r["a"]), 12, TXT,
                             width=74))
            dmg = QVBoxLayout()
            dmg.setSpacing(1)
            dmg.addWidget(lab("输出 %s" % format(int(r["dmg"]), ","), 10, DIM))
            dmg.addWidget(Bar(r["dmg"] / mx, "#e6c068" if t["mine"] else "#7c95a6", 120, 6))
            rl.addLayout(dmg)
            tags = ([r["badge"]] if r.get("badge") else []) + r.get("titles", [])
            rl.addWidget(lab(" ".join("<span style='color:%s'>%s</span>" % (
                GOLD if x in ("MVP", "虽败犹荣") else GREEN, esc(x)) for x in tags), 11, TXT, wrap=True), 1)
            rl.addWidget(lab("<b>%.0f</b>" % r["score"], 16, GOLD if r.get("badge") else TXT,
                             align=Qt.AlignRight | Qt.AlignVCenter, width=40))
            lay.addWidget(row)
    lay.addWidget(lab("大腿分 = 输出 40% + 参团 25% + 承伤 15% + 治疗/护盾队友 10% + 少死 10%（本局 10 人之间比较）"
                      " · Hex Helper", 10, DIM, wrap=True))
    return fr


class ReportWindow(QWidget):
    """对局结束后弹出的战报窗口：卡片 + 复制图片 / 打开所在文件夹。"""

    def __init__(self, ctx, rep, path):
        super().__init__()
        self.setWindowTitle("Hex Helper · 本局战报")
        self.setWindowIcon(make_icon())
        self.setStyleSheet("ReportWindow{background:#0c1a24;}"
                           "QPushButton{background:#17303e;color:%s;border:1px solid #2c4a5a;border-radius:6px;"
                           "padding:6px 12px;font-family:'%s';}"
                           "QPushButton:hover{background:#1f4152;border-color:%s;}" % (TXT, FONT, GOLD))
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.card, self.path, self.pm = report_card(ctx, rep), path, None
        lay = QVBoxLayout(self)
        lay.addWidget(self.card)
        row = QHBoxLayout()
        self.note = lab("", 11, DIM, wrap=True)
        row.addWidget(self.note, 1)
        for text, fn in (("复制图片", self.copy), ("打开所在文件夹", self.open_dir)):
            b = QPushButton(display_text(text))
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)

    def save(self):
        """图标陆续加载完后再截图保存。"""
        self.card.layout().activate()
        self.pm = self.card.grab()
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            ok = self.pm.save(self.path)
        except OSError:
            ok = False
        self.note.setText("已保存：%s" % esc(self.path) if ok else "图片保存失败")
        return ok

    def copy(self):
        QGuiApplication.clipboard().setPixmap(self.pm or self.card.grab())
        self.note.setText("已复制，可以直接粘贴到 QQ / 微信")

    def open_dir(self):
        os.startfile(os.path.dirname(self.path))  # noqa: S606


# ---------------------------------------------------------------- 控制台窗口与托盘
def make_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    import math
    path = QPainterPath()
    for i in range(6):
        a = math.radians(60 * i - 30)
        pt = QPoint(int(32 + 29 * math.cos(a)), int(32 + 29 * math.sin(a)))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    g = QLinearGradient(0, 0, 64, 64)
    g.setColorAt(0, QColor("#f3d98b"))
    g.setColorAt(1, QColor("#b08a3a"))
    p.setBrush(QBrush(g))
    p.setPen(QPen(QColor("#5c4518"), 2))
    p.drawPath(path)
    f = QFont(FONT)
    f.setPixelSize(30)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#10202a"))
    p.drawText(pm.rect(), Qt.AlignCenter, "海")
    p.end()
    return QIcon(pm)


class SettingSwitch(QCheckBox):
    """Paint a switch while retaining the native checkbox's input and state."""

    def __init__(self, label):
        super().__init__()
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedSize(40, 24)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        checked = self.isChecked()
        painter.setPen(QPen(QColor("#f1c574" if checked or self.hasFocus() else "#476075"), 1))
        painter.setBrush(QColor("#f1c574" if checked else "#142432"))
        painter.drawRoundedRect(QRectF(1, 2, 38, 20), 10, 10)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#282015" if checked else "#a1b5c4"))
        painter.drawEllipse(QRectF(21 if checked else 5, 5, 14, 14))

    def hitButton(self, position):
        return self.rect().contains(position)


class ControlWindow(QWidget):
    toggle_side = Signal()
    scale_changed = Signal(float)
    preview = Signal()
    preview_requested = Signal(str)
    preview_dismissed = Signal()
    float_preview_requested = Signal(str)
    refresh_data = Signal()
    run_check = Signal()
    export_diag = Signal()
    report_bug = Signal()
    quit_requested = Signal()
    restart_requested = Signal()
    setting_changed = Signal(str, object)
    PREVIEW_PAGES = {"shop": 2, "offer3": 3, "offer4": 3}

    def __init__(self, settings, hotkeys):
        super().__init__()
        self.setWindowTitle(display_text(webutil.VERSION_TITLE))
        self.setWindowIcon(make_icon())
        self.setMinimumSize(760, 520)
        bounds = self.screen().availableGeometry()
        self.resize(min(1176, bounds.width() - 24), min(732, bounds.height() - 48))
        self.setStyleSheet("""
            QWidget {background:#0c1520;color:#edf3f9;font-family:'%s';font-size:13px;}
            QLabel,QCheckBox {background:transparent;}
            QFrame#controlRail,QFrame#previewRail {background:#0a111b;}
            QFrame#controlRail {border-right:1px solid #2a4052;}
            QFrame#previewRail {border-left:1px solid #2a4052;}
            QFrame#settingsCard {background:#101e2b;border:1px solid #2a4052;border-radius:11px;}
            QPushButton {background:#132432;border:1px solid #2a4052;border-radius:7px;padding:7px 12px;}
            QPushButton:hover {background:#1b3140;border-color:#ba9559;}
            QPushButton:focus,QComboBox:focus,QSpinBox:focus,QKeySequenceEdit:focus {border-color:#f1c574;}
            QPushButton#primary,QPushButton:checked {background:#2b2419;color:#f1c574;border-color:#9e7742;font-weight:bold;}
            QPushButton#tray {border:none;background:transparent;color:#a1b5c4;}
            QPushButton:disabled {color:#718699;}
            QListWidget {background:#0a111b;border:none;outline:none;}
            QListWidget::item {padding:9px 10px;margin:2px 0;border:1px solid transparent;border-radius:7px;color:#b1c4d3;}
            QListWidget::item:hover {background:#142432;}
            QListWidget::item:selected {background:#2b2419;color:#f1c574;border-color:#6e5634;font-weight:bold;}
            QScrollArea {border:none;}
            QPlainTextEdit {background:#0a111b;border:1px solid #2a4052;border-radius:7px;padding:8px;}
            QComboBox,QSpinBox,QKeySequenceEdit {background:#122231;border:1px solid #344c61;border-radius:6px;padding:5px 7px;}
            QComboBox QAbstractItemView {background:#132432;selection-background-color:#2b2419;selection-color:#f1c574;}
            QSlider::groove:horizontal {height:5px;background:#293e51;border-radius:2px;}
            QSlider::sub-page:horizontal {background:#ac824d;border-radius:2px;}
            QSlider::handle:horizontal {width:12px;margin:-5px 0;background:#f1c574;border:1px solid #f1c574;border-radius:6px;}
            QSlider:focus::handle:horizontal {border-color:#ffffff;}
            QCheckBox {spacing:8px;padding:3px 0;}
            QScrollBar:vertical {background:#101e2b;width:8px;}
            QScrollBar::handle:vertical {background:#38536a;min-height:20px;border-radius:4px;}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
        """ % FONT)
        self._status = {}
        self._inline_kind = None
        self._preview_pixmap = None
        self.settings_window = self  # Existing controller callers now address this single window.
        self._build_settings(settings, hotkeys)
        self._home_values = dict(settings.v)
        self._build_home()
        self.setting_changed.connect(self._home_setting_changed)
        self._refresh_home()

        self.navigation.setCurrentRow(0)

    def _build_preview_rail(self, outer):
        self.preview_rail = QFrame()
        self.preview_rail.setObjectName("previewRail")
        self.preview_rail.setFixedWidth(322)
        layout = QVBoxLayout(self.preview_rail)
        layout.setContentsMargins(16, 27, 14, 16)
        layout.setSpacing(11)
        header = QHBoxLayout()
        header.addWidget(lab("推荐面板预览", 14, TXT, True), 1)
        header.addWidget(lab("示例数据", 10, DIM))
        layout.addLayout(header)
        self.preview_caption = lab("", 12, DIM, wrap=True)
        layout.addWidget(self.preview_caption)
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        canvas = QWidget()
        canvas.setStyleSheet("background:#0a111b;")
        body = QVBoxLayout(canvas)
        body.setContentsMargins(0, 0, 9, 0)
        body.setAlignment(Qt.AlignTop)
        self.preview_image = QLabel()
        self.preview_image.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.preview_image.setAccessibleName(display_text("推荐面板示例"))
        body.addWidget(self.preview_image)
        self.preview_scroll.setWidget(canvas)
        layout.addWidget(self.preview_scroll, 1)
        actions = QHBoxLayout()
        self.preview_float = QPushButton(display_text("浮窗预览"))
        self.preview_float.clicked.connect(lambda: self.float_preview_requested.emit(self._inline_kind))
        actions.addWidget(self.preview_float)
        self.preview_close = QPushButton(display_text("结束预览"))
        self.preview_close.clicked.connect(self.preview_dismissed.emit)
        actions.addWidget(self.preview_close)
        layout.addLayout(actions)
        outer.addWidget(self.preview_rail)
        self.clear_inline_preview()
        self.preview_rail.hide()

    def can_inline_preview(self, kind):
        return self.isVisible() and self.width() >= 1060 and self.PREVIEW_PAGES.get(kind) == self.stack.currentIndex()

    def begin_inline_preview(self, kind):
        self._inline_kind = kind
        self.preview_caption.setText("正在准备预览数据…")
        self.preview_scroll.show()
        self.preview_float.show()
        self.preview_close.show()

    def clear_inline_preview(self):
        self._inline_kind = None
        self._preview_pixmap = None
        self.preview_image.clear()
        self.preview_scroll.hide()
        self.preview_float.hide()
        self.preview_close.hide()
        tip = "点击「预览出装推荐」查看面板。" if self.stack.currentIndex() == 2 else "点击「预览三选一」或「预览四选一」查看面板。"
        self.preview_caption.setText(tip)

    def show_inline_preview(self, pixmap):
        self._preview_pixmap = pixmap
        self.preview_caption.setText("")
        self._fit_inline_preview()

    def _fit_inline_preview(self):
        pixmap = self._preview_pixmap
        if pixmap is not None:
            cap = max(1, self.preview_scroll.viewport().width() - 10)
            if pixmap.deviceIndependentSize().width() > cap:
                dpr = pixmap.devicePixelRatio()
                pixmap = pixmap.scaledToWidth(round(cap * dpr), Qt.SmoothTransformation)
                pixmap.setDevicePixelRatio(dpr)
            self.preview_image.setPixmap(pixmap)

    def _sync_preview_rail(self):
        show = self.width() >= 1060 and self.stack.currentIndex() in self.PREVIEW_PAGES.values()
        self.preview_rail.setVisible(show)
        if self._inline_kind and self.PREVIEW_PAGES.get(self._inline_kind) != self.stack.currentIndex():
            self.preview_dismissed.emit()
        elif self._inline_kind and not show:
            self.float_preview_requested.emit(self._inline_kind)
        if not self._inline_kind:
            self.clear_inline_preview()
        elif show:
            QTimer.singleShot(0, self._fit_inline_preview)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "preview_rail"):
            self._sync_preview_rail()

    def sync_offer_zoom(self, scale):
        for control in (self.offer_zoom, self.offer_zoom_slider):
            blocked = control.blockSignals(True)
            control.setValue(round(scale * 100))
            control.blockSignals(blocked)

    def _build_home(self):
        home = QVBoxLayout(self.home_page)
        home.setContentsMargins(28, 24, 28, 18)
        home.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        heading.addWidget(lab("首页", 24, TXT, True))
        heading.addWidget(lab("查看运行概况，按自己的习惯设置功能。", 11, DIM, wrap=True))
        home.addLayout(heading)

        card = QFrame()
        card.setObjectName("homeStatus")
        card.setStyleSheet("QFrame#homeStatus{background:#101e2b;border:1px solid #2a4052;border-radius:11px;}"
                          "QFrame#homeStatus QLabel{background:transparent;border:none;}")
        status = QVBoxLayout(card)
        status.setContentsMargins(16, 14, 16, 14)
        status.setSpacing(8)
        status.addWidget(lab("运行概况", 11, DIM))
        row = QHBoxLayout()
        self.home_ready = lab("正在准备助手…", 17, TXT, True, wrap=True)
        row.addWidget(self.home_ready, 1)
        self.home_diagnostics = QPushButton(display_text("查看诊断"))
        self.home_diagnostics.clicked.connect(lambda: self.navigation.setCurrentRow(6))
        self.home_diagnostics.hide()
        row.addWidget(self.home_diagnostics)
        status.addLayout(row)
        self.home_client = lab("客户端　等待连接", 11, DIM, wrap=True)
        self.home_game = lab("游戏　　未在对局中", 11, DIM, wrap=True)
        status.addWidget(self.home_client)
        status.addWidget(self.home_game)
        home.addWidget(card)

        guide = QFrame()
        guide.setObjectName("setupGuide")
        guide.setStyleSheet("QFrame#setupGuide{background:#2b2419;border:1px solid #6e5634;border-radius:11px;}"
                           "QFrame#setupGuide QLabel{background:transparent;border:none;}")
        guide_layout = QHBoxLayout(guide)
        guide_layout.setContentsMargins(16, 14, 16, 14)
        copy = QVBoxLayout()
        copy.setSpacing(5)
        copy.addWidget(lab("首次使用，先设置好再进游戏", 13, GOLD, True, wrap=True))
        self.home_setup_note = lab("请逐项检查下方功能，选择显示样式和快捷键，并在对应页面预览效果。设置会自动保存。", 11, DIM, wrap=True)
        copy.addWidget(self.home_setup_note)
        guide_layout.addLayout(copy, 1)
        self.home_setup_button = QPushButton(display_text("开始设置"))
        self.home_setup_button.setObjectName("primary")
        self.home_setup_button.clicked.connect(self.open_settings)
        guide_layout.addWidget(self.home_setup_button)
        home.addWidget(guide)

        home.addWidget(lab("功能状态", 14, TXT, True))
        grid = QGridLayout()
        grid.setSpacing(10)
        self.home_feature_buttons = {}
        self.home_feature_states = {}
        self.home_feature_hints = {}
        for i, (key, title, page) in enumerate((("show_champ_select", "选人参考", 1),
                ("show_shop_panel", "出装推荐", 2), ("show_offer_panel", "海克斯推荐", 3),
                ("post_game_report", "赛后战报", 4))):
            button = QPushButton()
            button.setMinimumHeight(90)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(display_text(title + "设置"))
            button.setStyleSheet("QPushButton{background:#101e2b;border:1px solid #2a4052;border-radius:10px;padding:0;}"
                                "QPushButton:hover{background:#172a3a;border-color:#ba9559;}")
            box = QVBoxLayout(button)
            box.setContentsMargins(14, 12, 14, 12)
            box.setSpacing(7)
            top = QHBoxLayout()
            top.addWidget(lab(title, 13, TXT, True), 1)
            state = lab("", 10)
            top.addWidget(state)
            box.addLayout(top)
            hint = lab("", 10, DIM, wrap=True)
            box.addWidget(hint)
            for label in button.findChildren(QLabel):
                label.setAttribute(Qt.WA_TransparentForMouseEvents)
                label.setStyleSheet(label.styleSheet() + ";background:transparent;border:none;")
            button.clicked.connect(lambda checked=False, index=page: self.navigation.setCurrentRow(index))
            grid.addWidget(button, i // 2, i % 2)
            self.home_feature_buttons[key] = button
            self.home_feature_states[key] = state
            self.home_feature_hints[key] = hint
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        home.addLayout(grid)
        home.addStretch(1)
        self.home_credits = lab(
            "作者：steampunk boy　·　"
            "<a style='color:%s' href='https://github.com/steampunkboy666/Hex-helper'>项目仓库</a>" % GOLD,
            10, DIM, wrap=True)
        self.home_credits.setOpenExternalLinks(True)
        self.home_credits.setTextInteractionFlags(Qt.TextBrowserInteraction)
        home.addWidget(self.home_credits)
        footer = QHBoxLayout()
        footer.addWidget(lab("保持程序运行，即可在选人和对局中使用。", 10, DIM, wrap=True), 1)
        tray = QPushButton(display_text("最小化到托盘"))
        tray.setObjectName("tray")
        tray.clicked.connect(self.hide_to_tray)
        footer.addWidget(tray)
        home.addLayout(footer)

    def _home_setting_changed(self, key, value):
        self._home_values[key] = value
        self._refresh_home()

    def refresh_home_settings(self, settings):
        self._home_values.update(settings.v)
        self._refresh_home()

    def _refresh_home_features(self):
        values = self._home_values
        for key, label in self.home_feature_states.items():
            enabled = bool(values[key])
            label.setText(display_text("● 已开启" if enabled else "○ 已关闭"))
            label.setStyleSheet("color:%s;background:transparent;border:none;" % (GREEN if enabled else DIM))
        champ = "全部展开" if values["champ_expand_mode"] == "all" else "一次仅展开一个"
        champ += " · 包含队友" if values["include_teammates"] else " · 当前与板凳英雄"
        mode = values["shop_display_mode"]
        shop = "%s · %d 套推荐<br>%s %s 显示" % (
            "详细版" if mode == "original" else "简洁版", values["shop_" + mode + "_build_count"],
            "按一下" if values["shop_trigger_mode"] == "press" else "按住", esc(values["hotkeys"]["shop"]))
        offer = "详细版" if values["offer_display_mode"] == "detailed" else "简洁版"
        offer += " · 自动识别强化" if values["augment_ocr"] else " · 强化识别已关闭"
        for key, hint in (("show_champ_select", champ), ("show_shop_panel", shop),
                          ("show_offer_panel", offer), ("post_game_report", "对局结束后展示表现并保存战报图片")):
            self.home_feature_hints[key].setText(display_text(hint))

    def open_settings(self):
        self.navigation.setCurrentRow(1)
        self.show()
        self.raise_()
        self.activateWindow()

    def hide_to_tray(self):
        self.hide()

    def _shortcut_feedback(self, message):
        for label in self.shortcut_messages:
            label.setText(message)

    def _refresh_home(self):
        self._refresh_home_features()
        needs_ocr = bool(self._home_values["augment_ocr"] and self._home_values["show_offer_panel"])
        # Full diagnostic strings stay in settings; the home shows only actionable state.
        failures = [(k, t) for k, (t, ok) in self._status.items()
                    if (k == "data" or (k == "ocr" and needs_ocr)) and ok is False]
        self.home_diagnostics.setVisible(bool(failures))
        if failures:
            names = {"data": "数据加载异常", "ocr": "强化识别异常"}
            message = " / ".join(names[k] for k, _ in failures)
            self.home_ready.setText(display_text("● " + message))
            self.home_ready.setStyleSheet("color:%s;background:transparent;font-size:17px;font-weight:bold;" % RED)
            self.home_ready.setToolTip(display_text("前往诊断与反馈查看详情"))
        else:
            data_text, data_ok = self._status.get("data", ("", None))
            data_ready = data_ok is True or (data_ok is None and "版" in data_text)
            ready = data_ready and (not needs_ocr or self._status.get("ocr", ("", None))[1] is True)
            self.home_ready.setText(display_text("● 助手已就绪" if ready else "● 正在准备助手…"))
            self.home_ready.setStyleSheet("color:%s;background:transparent;font-size:17px;font-weight:bold;" % (GREEN if ready else GOLD))
            self.home_ready.setToolTip("")
        text, ok = self._status.get("client", ("", None))
        client = "已连接" if ok is True else "连接异常" if ok is False else "等待连接"
        self.home_client.setText(display_text("客户端　" + client))
        self.home_game.setText(display_text("游戏　　" + self._status.get("game", ("未在对局中", None))[0]))

    def _build_settings(self, settings, hotkeys):
        import config
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("controlRail")
        sidebar.setFixedWidth(185)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(13, 22, 13, 16)
        side.setSpacing(10)
        brand = QHBoxLayout()
        brand.setSpacing(8)
        badge = QLabel()
        badge.setPixmap(make_icon().pixmap(34, 34))
        brand.addWidget(badge)
        identity = QVBoxLayout()
        identity.setSpacing(2)
        identity.addWidget(lab("Hex Helper", 16, TXT, True))
        identity.addWidget(lab("海克斯大乱斗助手", 10, DIM))
        brand.addLayout(identity, 1)
        side.addLayout(brand)
        side.addSpacing(9)
        self.navigation = QListWidget()
        for glyph, title in zip("⌂♟◇✦▥⚙⊕ⓘ", ("首页", "选人参考", "出装推荐", "海克斯推荐", "赛后战报", "通用设置", "诊断与反馈", "关于")):
            mark = QPixmap(18, 18)
            mark.fill(Qt.transparent)
            painter = QPainter(mark)
            painter.setFont(QFont("Segoe UI Symbol", 10))
            painter.setPen(QColor("#f1c574"))
            painter.drawText(mark.rect(), Qt.AlignCenter, glyph)
            painter.end()
            self.navigation.addItem(QListWidgetItem(QIcon(mark), display_text(title)))
        side.addWidget(self.navigation, 1)
        side.addWidget(lab(webutil.VERSION_TITLE.removeprefix("Hex Helper "), 10, DIM))
        quit_button = QPushButton(display_text("退出程序"))
        quit_button.clicked.connect(self.quit_requested.emit)
        side.addWidget(quit_button)
        outer.addWidget(sidebar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.navigation.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.home_page = QWidget()
        home_scroll = QScrollArea()
        home_scroll.setWidgetResizable(True)
        home_scroll.setFrameShape(QFrame.NoFrame)
        home_scroll.setWidget(self.home_page)
        self.stack.addWidget(home_scroll)
        self.page_layouts = {}
        subtitles = {
            "选人参考": "比较当前英雄与板凳英雄的强度，按需展开推荐。",
            "出装推荐": "选择显示样式、推荐套数与快捷键触发方式。",
            "海克斯推荐": "强化选择时显示推荐，按英雄统计和已选强化计算。",
            "赛后战报": "对局结束后展示表现，并保存战报图片。",
            "通用设置": "管理各面板共用的显示方式与操作。",
            "诊断与反馈": "查看数据与连接状态，排查运行问题。",
            "关于": "版本、作者与使用许可。"}
        for title, subtitle in subtitles.items():
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            content = QWidget()
            lay = QVBoxLayout(content)
            lay.setContentsMargins(24, 25, 24, 22)
            lay.setSpacing(12)
            lay.setAlignment(Qt.AlignTop)
            lay.addWidget(lab(title, 27, TXT, True))
            lay.addWidget(lab(subtitle, 12, DIM, wrap=True))
            scroll.setWidget(content)
            self.stack.addWidget(scroll)
            self.page_layouts[title] = lay
        self._build_preview_rail(outer)
        self.stack.currentChanged.connect(self._sync_preview_rail)
        current_group = {}

        def content(page):
            return current_group.get(page, self.page_layouts[page])

        def group(page, title=None):
            card = QFrame()
            card.setObjectName("settingsCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(15, 13, 15, 13)
            lay.setSpacing(8)
            if title:
                lay.addWidget(lab(title, 14, GOLD, True))
            self.page_layouts[page].addWidget(card)
            current_group[page] = lay
            return lay

        def setting_row(lay, title, control):
            row = QHBoxLayout()
            label = lab(title, 12, TXT, wrap=True)
            label.setBuddy(control)
            control.setAccessibleName(display_text(title))
            row.addWidget(label, 1)
            row.addWidget(control)
            lay.addLayout(row)

        def zoom_row(lay, key, title):
            row = QHBoxLayout()
            row.addWidget(lab(title, 12, TXT, wrap=True), 1)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(60, 180)
            slider.setSingleStep(10)
            slider.setPageStep(20)
            slider.setFixedWidth(138)
            slider.setAccessibleName(display_text(title))
            slider.setTracking(False)
            spin = QSpinBox()
            spin.setRange(60, 180)
            spin.setSuffix("%")
            spin.setSingleStep(10)
            spin.setAccessibleName(display_text(title + "百分比"))
            spin.setValue(round(settings[key] * 100))
            slider.setValue(spin.value())
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda value: self.setting_changed.emit(key, value / 100))
            row.addWidget(slider)
            row.addWidget(spin)
            lay.addLayout(row)
            return spin, slider

        self.preview_buttons = {}
        def preview_row(page, entries):
            row = QHBoxLayout()
            for key, title in entries:
                b = QPushButton(display_text(title))
                b.clicked.connect(lambda checked=False, k=key: self.preview_requested.emit(k))
                row.addWidget(b)
                self.preview_buttons.setdefault(key, b)
            content(page).addLayout(row)
        group("选人参考", "推荐显示")
        preview_row("选人参考", (("champ", "预览选人参考"),))
        group("赛后战报", "战报显示")
        preview_row("赛后战报", (("report", "预览战报"),))
        self.option_checks = {}
        self.shortcut_editors = {}
        self.shortcut_messages = []
        self._saved_hotkeys = dict(hotkeys)
        def option(page, key, text):
            check = SettingSwitch(display_text(text))
            check.setChecked(bool(settings[key]))
            check.toggled.connect(lambda value, k=key: self.setting_changed.emit(k, value))
            setting_row(content(page), text, check)
            self.option_checks[key] = check
        def note(page, text):
            content(page).addWidget(lab(text, 11, DIM, wrap=True))
        def button(page, text, callback):
            b = QPushButton(display_text(text))
            b.clicked.connect(callback)
            content(page).addWidget(b)
        def shortcuts(page, entries):
            lay = group(page, "快捷键")
            for key, title in entries:
                row = QHBoxLayout()
                row.addWidget(lab(title, 12, TXT), 1)
                edit = QKeySequenceEdit(QKeySequence(hotkeys[key]))
                edit.setMaximumSequenceLength(1)
                edit.setFinishingKeyCombinations([])
                row.addWidget(edit)
                lay.addLayout(row)
                self.shortcut_editors[key] = edit
            label = lab("录入后点击保存；会检查所有功能之间的按键冲突。", 11, DIM, wrap=True)
            self.shortcut_messages.append(label)
            lay.addWidget(label)
            row = QHBoxLayout()
            for text, callback in (("保存快捷键", self.save_shortcuts), ("恢复全部默认快捷键", self.reset_shortcuts)):
                b = QPushButton(display_text(text))
                b.clicked.connect(callback)
                row.addWidget(b)
            lay.addLayout(row)
        option("选人参考", "show_champ_select", "显示选人参考")
        option("选人参考", "include_teammates", "同时显示队友英雄")
        lay = content("选人参考")
        lay.addWidget(section_title(Ctx0, "推荐展开方式"))
        self.champ_expand_group = QButtonGroup(self)
        self.champ_expand_group.setExclusive(True)
        self.champ_single_button = QPushButton(display_text("一次仅展开一个"))
        self.champ_all_button = QPushButton(display_text("全部展开"))
        row = QHBoxLayout()
        for button_ in (self.champ_single_button, self.champ_all_button):
            button_.setCheckable(True)
            button_.setStyleSheet("QPushButton{padding:9px 18px;}QPushButton:checked{background:#e6c068;color:#101c24;border-color:#e6c068;font-weight:bold;}")
            self.champ_expand_group.addButton(button_)
            row.addWidget(button_)
        all_expanded = settings["champ_expand_mode"] == "all"
        self.champ_single_button.setChecked(not all_expanded)
        self.champ_all_button.setChecked(all_expanded)
        self.champ_single_button.clicked.connect(lambda: self.setting_changed.emit("champ_expand_mode", "single"))
        self.champ_all_button.clicked.connect(lambda: self.setting_changed.emit("champ_expand_mode", "all"))
        lay.addLayout(row)
        note("选人参考", "当前英雄固定置顶，其他英雄按强度排序。<br>一次仅展开一个：点击英雄查看推荐，展开其他英雄时自动收起上一个。<br>全部展开：直接显示所有英雄的装备和强化推荐，可滚动查看。")
        lay = group("出装推荐", "面板显示")
        option("出装推荐", "show_shop_panel", "启用出装推荐")
        self.shop_zoom, self.shop_zoom_slider = zoom_row(lay, "shop_scale", "出装面板大小")
        self.shop_mode_combo = QComboBox()
        self.shop_mode_combo.addItem(display_text("简洁版"), "simple")
        self.shop_mode_combo.addItem(display_text("详细版"), "original")
        self.shop_mode_combo.setCurrentIndex(1 if settings["shop_display_mode"] == "original" else 0)
        setting_row(lay, "显示版本", self.shop_mode_combo)
        preview_row("出装推荐", (("shop", "预览出装推荐"),))
        lay = group("出装推荐", "推荐内容")
        self.shop_mode_title = lab("", 13, GOLD, True)
        lay.addWidget(self.shop_mode_title)
        self.shop_count_combo = QComboBox()
        self.shop_count_combo.addItem(display_text("3 套"), 3)
        self.shop_count_combo.addItem(display_text("1 套"), 1)
        setting_row(lay, "推荐核心出装数量", self.shop_count_combo)
        self.shop_purchase_check = SettingSwitch(display_text("显示购买状态"))
        setting_row(lay, "显示购买状态（已拥有、可购买、金币与差价）", self.shop_purchase_check)
        note("出装推荐", "两种显示版本分别保存套数与购买状态。装备和金币由实际对局自动读取。")
        shop_preferences = {"shop_" + mode + "_" + key: settings["shop_" + mode + "_" + key]
                            for mode in ("simple", "original") for key in ("build_count", "purchase_status")}
        def load_shop_options():
            mode = self.shop_mode_combo.currentData()
            self.shop_mode_title.setText(display_text(("简洁版" if mode == "simple" else "详细版") + "的显示设置"))
            self.shop_count_combo.blockSignals(True)
            self.shop_purchase_check.blockSignals(True)
            self.shop_count_combo.setCurrentIndex(self.shop_count_combo.findData(1 if shop_preferences["shop_" + mode + "_build_count"] == 1 else 3))
            self.shop_purchase_check.setChecked(bool(shop_preferences["shop_" + mode + "_purchase_status"]))
            self.shop_count_combo.blockSignals(False)
            self.shop_purchase_check.blockSignals(False)
        def change_shop_mode(index):
            load_shop_options()
            self.setting_changed.emit("shop_display_mode", self.shop_mode_combo.currentData())
        def change_shop_option(key, value):
            setting = "shop_" + self.shop_mode_combo.currentData() + "_" + key
            shop_preferences[setting] = value
            self.setting_changed.emit(setting, value)
        load_shop_options()
        self.shop_mode_combo.currentIndexChanged.connect(change_shop_mode)
        self.shop_count_combo.currentIndexChanged.connect(lambda i: change_shop_option("build_count", self.shop_count_combo.itemData(i)))
        self.shop_purchase_check.toggled.connect(lambda value: change_shop_option("purchase_status", value))
        option("出装推荐", "import_item_set", "选人时将推荐配装导入客户端")
        preview_row("出装推荐", (("itemset", "预览配装导入内容"),))
        note("出装推荐", "导入仅更新 Hex Helper 创建的配装页。默认 Tab 会同时打开游戏记分板，可在下方更换显示键。")
        lay = group("出装推荐", "快捷键触发方式")
        row = QHBoxLayout()
        self.shop_trigger_group = QButtonGroup(self)
        self.shop_trigger_group.setExclusive(True)
        self.shop_hold_button = QPushButton(display_text("按住显示"))
        self.shop_press_button = QPushButton(display_text("按一下显示"))
        for b in (self.shop_hold_button, self.shop_press_button):
            b.setCheckable(True)
            b.setStyleSheet("QPushButton{padding:9px 18px;}QPushButton:checked{background:#e6c068;color:#101c24;border-color:#e6c068;font-weight:bold;}")
            self.shop_trigger_group.addButton(b)
            row.addWidget(b)
        press = settings["shop_trigger_mode"] == "press"
        self.shop_press_button.setChecked(press)
        self.shop_hold_button.setChecked(not press)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.shop_timeout_label = lab("自动隐藏时间", 12, TXT)
        row.addWidget(self.shop_timeout_label, 1)
        self.shop_timeout_spin = QSpinBox()
        self.shop_timeout_spin.setStyleSheet("QSpinBox:disabled{color:#52616a;background:#101b23;border-color:#20313b;}"
                                            "QSpinBox::up-button:disabled,QSpinBox::down-button:disabled{background:#101b23;}")
        self.shop_timeout_spin.setRange(1, 60)
        self.shop_timeout_spin.setSuffix(display_text(" 秒"))
        self.shop_timeout_spin.setValue(int(settings["shop_auto_hide_secs"]))
        self.shop_timeout_spin.setEnabled(press)
        self.shop_timeout_label.setEnabled(press)
        self.shop_timeout_label.setStyleSheet("color:%s;" % (TXT if press else "#52616a"))
        row.addWidget(self.shop_timeout_spin)
        lay.addLayout(row)
        def choose_trigger(mode):
            self.shop_timeout_spin.setEnabled(mode == "press")
            self.shop_timeout_label.setEnabled(mode == "press")
            self.shop_timeout_label.setStyleSheet("color:%s;" % (TXT if mode == "press" else "#52616a"))
            self.setting_changed.emit("shop_trigger_mode", mode)
        self.shop_hold_button.clicked.connect(lambda: choose_trigger("hold"))
        self.shop_press_button.clicked.connect(lambda: choose_trigger("press"))
        self.shop_timeout_spin.valueChanged.connect(lambda value: self.setting_changed.emit("shop_auto_hide_secs", value))
        note("出装推荐", "按住显示：松开即隐藏。按一下显示：到时自动隐藏，再按一次重新计时。解锁时保持显示，锁定后恢复所选方式。")
        shortcuts("出装推荐", (("shop", "出装显示快捷键"), ("manual", "手动显示／收起（兼容旧版）")))
        note("出装推荐", "点击面板右上角“解锁”后，面板持续显示，可拖动整个面板；再次锁定后恢复所选快捷键方式。"
                        "<br>P 或鼠标点金币打开游戏商店时，推荐会自动跟随商店；Esc 立即收起。")
        button("出装推荐", "重置出装面板位置", lambda: self.setting_changed.emit("equipment_position", None))
        lay = group("海克斯推荐", "面板显示")
        option("海克斯推荐", "show_offer_panel", "显示强化推荐面板")
        self.offer_zoom, self.offer_zoom_slider = zoom_row(lay, "offer_scale", "推荐面板大小")
        self.offer_mode_combo = QComboBox()
        self.offer_mode_combo.addItem(display_text("简洁版"), "simple")
        self.offer_mode_combo.addItem(display_text("详细版"), "detailed")
        self.offer_mode_combo.setCurrentIndex(1 if settings["offer_display_mode"] == "detailed" else 0)
        self.offer_mode_combo.currentIndexChanged.connect(lambda index: self.setting_changed.emit("offer_display_mode", self.offer_mode_combo.itemData(index)))
        setting_row(lay, "显示版本", self.offer_mode_combo)
        note("海克斯推荐", "简洁版使用分层卡片；详细版提供评分拆解和说明。")
        lay = group("海克斯推荐", "搭配与说明")
        option("海克斯推荐", "aug_notes", "显示套路、联动与配套出装说明")
        offer_timeout = QSpinBox()
        offer_timeout.setRange(0, 180)
        offer_timeout.setSingleStep(5)
        offer_timeout.setSuffix(display_text(" 秒"))
        offer_timeout.setSpecialValueText(display_text("持续显示"))
        offer_timeout.setValue(int(settings["offer_panel_secs"]))
        offer_timeout.valueChanged.connect(lambda value: self.setting_changed.emit("offer_panel_secs", value))
        setting_row(lay, "自动收起时间", offer_timeout)
        preview_row("海克斯推荐", (("offer3", "预览三选一"), ("offer4", "预览四选一"), ("overview", "预览强化速查")))
        shortcuts("海克斯推荐", (("augment", "强化速查"), ("undo", "撤销上次强化记录")))
        note("海克斯推荐", "面板里的“已选”就是本次评分实际使用的强化。只保存点击确认过的记录，按对局 ID 和区服区分；"
                          "从未记录或已经撤销的强化无法找回。")
        note("海克斯推荐", "综合分＝单项基础分＋组合加分＋关键词联动分，不是预测胜率。完整组合胜率是历史统计，不代表当前选项的获胜概率。")
        option("赛后战报", "post_game_report", "对局结束后显示并保存战报")
        note("赛后战报", "客户端提供结算数据后，展示参团、伤害、承伤和治疗等表现。")
        report_dir = os.path.join(config.DATA_DIR, "reports")
        note("赛后战报", "保存位置：" + esc(report_dir))
        def open_reports():
            os.makedirs(report_dir, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(report_dir))
        button("赛后战报", "打开战报文件夹", open_reports)
        lay = group("通用设置", "面板显示")
        option("通用设置", "overlay_safe", "防闪烁模式（推荐开启）")
        note("通用设置", "开启：使用不透明背景，减少部分显卡和动态刷新率环境下的闪烁。<br>关闭：使用半透明背景。切换立即生效；若出现闪烁，请重新开启。")
        lay = group("通用设置", "游戏区服")
        row = QHBoxLayout()
        row.addWidget(lab("当前区服", 12, TXT), 1)
        self.region_combo = QComboBox()
        self.region_combo.addItem(display_text("国服 · 简体中文"), "CN")
        self.region_combo.addItem(display_text("台服 · 繁體中文"), "TW")
        self.region_combo.setCurrentIndex(1 if settings["region"] == "TW" else 0)
        row.addWidget(self.region_combo)
        lay.addLayout(row)
        note("通用设置", "国服：使用国服官方简体译名，系统 OCR 识别简体中文。"
                        "<br>台服：使用台服官方繁體譯名，系统 OCR 识别繁體中文；胜率沿用数据站共用样本。"
                        "<br>切换后会先保存选择；数据源、译名和 OCR 需要重启程序才会按新区服加载。")
        self.region_combo.currentIndexChanged.connect(
            lambda index: self.setting_changed.emit("region", self.region_combo.itemData(index)))
        button("通用设置", "保存并重启程序", lambda: self.restart_requested.emit())
        lay = group("通用设置", "更新与操作")
        option("通用设置", "check_update", "启动时提示正式版更新")
        note("通用设置", "检查的是作者 steampunk boy 的正式版发布页；只显示提示链接，不会自动下载或安装。")
        button("通用设置", "面板换边", self.toggle_side.emit)
        row = QHBoxLayout()
        for text, delta in (("面板缩小", -0.1), ("面板放大", 0.1)):
            b = QPushButton(display_text(text))
            b.clicked.connect(lambda checked=False, value=delta: self.scale_changed.emit(value))
            row.addWidget(b)
        lay.addLayout(row)
        shortcuts("通用设置", (("hide", "隐藏／显示全部面板"), ("bigger", "放大面板"), ("smaller", "缩小面板"), ("dock_left", "面板放左边"), ("dock_right", "面板放右边")))
        self.shortcut_message = self.shortcut_messages[0]
        lay = group("诊断与反馈", "连接状态")
        self.rows = {}
        for key, title in (("data", "数据"), ("client", "客户端"), ("game", "游戏"), ("shop", "出装显示"), ("ocr", "海克斯识别")):
            row = QHBoxLayout()
            row.addWidget(lab(title, 12, DIM, width=84))
            label = lab("等待检测…", 12, TXT, wrap=True)
            self.rows[key] = label
            row.addWidget(label, 1)
            lay.addLayout(row)
        button("诊断与反馈", "刷新推荐数据", self.refresh_data.emit)
        lay = group("诊断与反馈", "环境自检")
        self.check_box = QVBoxLayout()
        self.check_box.addWidget(lab("正在自检…", 12, DIM))
        lay.addLayout(self.check_box)
        row = QHBoxLayout()
        for text, callback in (("重新自检", self.run_check.emit), ("导出诊断", self.export_diag.emit), ("反馈问题", self.report_bug.emit)):
            b = QPushButton(display_text(text))
            b.clicked.connect(callback)
            row.addWidget(b)
        lay.addLayout(row)
        lay = group("诊断与反馈", "运行日志")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        self.log.setMinimumHeight(150)
        lay.addWidget(self.log)
        group("关于", "版本与许可")
        note("关于", webutil.VERSION_TITLE)
        note("关于", "作者：steampunk boy。感谢参与界面、打包和强化记录改进的贡献者。")
        about = lab("<a href='https://github.com/steampunkboy666/Hex-helper'>查看原项目 GitHub</a>", 12, GOLD)
        about.setOpenExternalLinks(True)
        content("关于").addWidget(about)
        note("关于", "许可 CC BY-NC-ND 4.0：可署名后非商业性原样分享，未经作者书面授权不得发布或分发修改版。")
        self.update_lab = lab("", 12, GOLD, wrap=True)
        self.update_lab.setOpenExternalLinks(True)
        self.update_lab.hide()
        content("关于").addWidget(self.update_lab)

    def save_shortcuts(self):
        bindings, seen = {}, set()
        for key, editor in self.shortcut_editors.items():
            sequence = editor.keySequence()
            text = sequence.toString(QKeySequence.PortableText).upper()
            codes = winfx.parse_hotkey(text)
            if sequence.count() != 1 or not codes or len(set(codes)) != len(codes) or all(c in (0x10, 0x11, 0x12) for c in codes):
                self._shortcut_feedback(display_text("快捷键无效：请使用字母、数字、F1–F24、Tab 或常用组合键。"))
                return
            identity = tuple(sorted(codes))
            if any(set(identity) <= set(other) or set(other) <= set(identity) for other in seen):
                self._shortcut_feedback(display_text("快捷键冲突，请避免相同按键或互相包含的组合键。"))
                return
            seen.add(identity)
            bindings[key] = text
        self._saved_hotkeys = bindings
        self.setting_changed.emit("hotkeys", bindings)
        self._shortcut_feedback(display_text("快捷键已保存，立即生效。"))

    def reset_shortcuts(self):
        import config
        for key, editor in self.shortcut_editors.items():
            editor.setKeySequence(QKeySequence(config.DEFAULTS["hotkeys"][key]))
        self.save_shortcuts()

    def set_checks(self, checks):
        while self.check_box.count():
            w = self.check_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        col = {"ok": GREEN, "warn": GOLD, "fail": RED, "info": DIM}
        for c in checks:
            html = "<span style='color:%s'>●</span> <b>%s</b>　%s" % (col[c["level"]], esc(c["name"]), esc(c["detail"]).replace(chr(92), chr(92) + chr(0x200b)))  # 允许在路径反斜杠处换行
            if c["fix"] and c["level"] in ("warn", "fail"):
                html += "<br><span style='color:%s'>　→ %s</span>" % (col[c["level"]], esc(c["fix"]))
            self.check_box.addWidget(lab(html, 12, TXT, wrap=True))
        bad = sum(1 for c in checks if c["level"] == "fail")
        warn = sum(1 for c in checks if c["level"] == "warn")
        return bad, warn

    def set_status(self, key, text, ok=None):
        if key == "update":   # text 形如 "v1.2|https://github.com/.../releases/tag/v1.2"
            tag, _, url = text.partition("|")
            self.update_lab.setText("发现新版本 %s，<a style='color:%s' href='%s'>点这里到 GitHub 下载</a>" % (
                esc(tag), GOLD, esc(url)))
            self.update_lab.show()
            return
        self._status[key] = (text, ok)
        self._refresh_home()
        col = {True: GREEN, False: RED, None: TXT}[ok]
        self.rows[key].setText("<span style='color:%s'>●</span> %s" % (col, esc(text)) if ok is not None else esc(text))

    def add_log(self, line):
        self.log.appendPlainText(line)

    def closeEvent(self, e):  # 关闭窗口只是收到托盘，程序继续运行
        e.ignore()
        self.hide_to_tray()


class Tray(QSystemTrayIcon):
    def __init__(self, control, app_quit):
        super().__init__(make_icon())
        self.setToolTip("Hex Helper · 海克斯大乱斗助手")
        menu = QMenu()
        menu.addAction("打开控制台", lambda: (control.show(), control.raise_(), control.activateWindow()))
        menu.addSeparator()
        menu.addAction("退出", app_quit)
        self.setContextMenu(menu)
        self.activated.connect(lambda r: (control.show(), control.raise_()) if r == QSystemTrayIcon.Trigger else None)
        self._menu = menu
