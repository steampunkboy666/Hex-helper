"""路径与用户设置。exe 同目录下的 data/ 保存缓存、设置和日志，整个文件夹拷走即可携带。"""
import json
import os
import sys

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)  # 打包进 exe 的只读资源


def _data_dir():
    for base in (APP_DIR, os.path.join(os.environ.get("LOCALAPPDATA", APP_DIR), "HexHelper")):
        d = os.path.join(base, "data")
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".w")
            open(probe, "w").close()
            os.remove(probe)
            return d
        except OSError:
            continue
    return APP_DIR


DATA_DIR = _data_dir()
CACHE_DIR = os.path.join(DATA_DIR, "cache")
LOG_PATH = os.path.join(DATA_DIR, "helper.log")

DEFAULTS = {
    "region": "CN",
    "region_chosen": False,      # 用户是否真正选过区服（默认值不算“已选择”，首次启动才问一次）
    "feedback_url": "https://hex-helper-feedback.aram-helper.workers.dev/v1/feedback",
    "equipment_position": None,  # Relative position within available game-window space
    "dock_side": "right",        # 对局内面板停靠在游戏画面的 left / right
    "offer_scale": 1.0,          # 强化推荐面板的独立缩放
    "shop_scale": 1.0,           # 出装推荐面板的独立缩放
    "ui_scale": 1.0,             # 面板缩放
    "panel_opacity": 0.93,
    "overlay_safe": True,        # 防闪烁模式：面板不透明、不用“截屏排除”、三选一期间几乎不读屏幕
                                 #（开启显卡动态刷新率 G-Sync/FreeSync 时，半透明悬浮窗 + 频繁读屏容易闪屏甚至驱动重置）
    "offer_display_mode": "simple",
    "offer_panel_secs": 25,      # 三选一推荐面板显示多少秒后自动收起（0 = 一直显示）；刷新出新选项会重新显示
    "check_update": False,        # 启动时到 GitHub 查一次有没有新版本（只提示，不会自动下载）
    "aug_notes": True,           # 三选一每张强化写明适合的套路、和已选强化的联动、配套出装
    "shop_trigger_mode": "hold",
    "shop_auto_hide_secs": 8,
    "shop_display_mode": "simple",
    "shop_simple_build_count": 3,
    "shop_original_build_count": 3,
    "shop_simple_purchase_status": False,
    "shop_original_purchase_status": True,
    "preset": "standard",        # 面板信息量：standard 标准 / lite 精简（只留最关键的几行）
    "champ_expand_mode": "single",
    "show_champ_select": True,   # 选人时显示英雄推荐卡片
    "show_shop_panel": True,     # 按住出装显示键时显示面板
    "show_offer_panel": True,    # 海克斯三选一时显示推荐面板
    "import_item_set": True,     # 选人时把推荐出装写入客户端的装备推荐页（只增删本程序自己的那一页；控制台可关闭）
    "post_game_report": True,    # 对局结束后弹出战报卡并保存图片（data/reports；控制台可关闭）
    "panel_top": 0.06,           # 对局内面板的竖直范围（占画面高度）：上沿留出比分栏，
    "panel_bottom": 0.58,        # 下沿留出小地图/装备栏/技能栏（小地图最大约占下方 42%，左右放哪边都不会被压到）
    "shop_extent": {},           # 各分辨率下测得的商店面板左右边缘（自动记录，商店被拖动后会自动更新）
    "shop_key": "P",             # 游戏里的“打开商店”键（只读取按键状态；你改过键位时在 settings.json 里改这一项）
    "augment_ocr": True,         # 用系统自带 OCR 识别海克斯三选一
    "include_teammates": False,  # 选人阶段把队友英雄也列出来
    "any_mode": False,           # 非大乱斗也显示
    # 组合键，避免和游戏内按键冲突（游戏里几乎没有 Ctrl+Alt 组合）
    # "shop" 是 PR #3 的按住/按一下出装键；"manual" 保留原版 Ctrl+Alt+S 手动覆盖的兼容性。
    "hotkeys": {"shop": "TAB", "manual": "Ctrl+Alt+S", "augment": "Ctrl+Alt+A", "undo": "Ctrl+Alt+Z",
                "hide": "Ctrl+Alt+H",
                "bigger": "Ctrl+Alt+]", "smaller": "Ctrl+Alt+[", "dock_left": "Ctrl+Alt+,", "dock_right": "Ctrl+Alt+."},
}


class Settings:
    def __init__(self):
        self.path = os.path.join(DATA_DIR, "settings.json")
        self.v = json.loads(json.dumps(DEFAULTS))
        self.loaded = False
        migrated = False
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            self.loaded = True
            if not isinstance(saved, dict):
                saved = {}
            for k, val in saved.items():
                if k == "hotkeys" and isinstance(val, dict):
                    # 旧版把 Ctrl+Alt+S 当作“商店手动开关”。PR #3 把 shop 改成按住/按一下的
                    # 出装键后，这个旧值不能再覆盖新的 TAB 默认值；下面会把它迁移到 manual。
                    legacy_manual = val.get("shop") == "Ctrl+Alt+S"
                    for key, binding in val.items():
                        if key not in self.v["hotkeys"]:
                            continue
                        if key == "shop" and legacy_manual:
                            continue
                        self.v["hotkeys"][key] = binding
                    if "manual" not in val and legacy_manual:
                        self.v["hotkeys"]["manual"] = "Ctrl+Alt+S"
                        migrated = True
                elif k in DEFAULTS:
                    self.v[k] = val
            # 旧版本已经保存过 CN/TW，说明用户选过区服：迁移为“已选择”，不再重复弹窗。
            if "region_chosen" not in saved and saved.get("region") in ("CN", "TW"):
                self.v["region_chosen"] = True
                migrated = True
            for mode in ("simple", "original"):
                key = "shop_" + mode + "_build_count"
                if key not in saved:
                    self.v[key] = 3
        except (OSError, ValueError):
            pass
        if migrated:
            self.save()

    def __getitem__(self, k):
        return self.v[k]

    def set(self, k, val):
        self.v[k] = val
        self.save()

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.v, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
