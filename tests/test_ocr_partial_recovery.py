# -*- coding: utf-8 -*-
"""海克斯识别部分漏读的回归测试（不依赖 data/、网络或游戏）。

覆盖这次修掉的可复现问题：
- OCR 把紧邻的两张短标题合成一行/一个词时，两字名全丢（“台风法师”）；
- 4~5 字标题只错一个字时整张被漏掉；
- 模糊匹配在行尾截断窗口上越界，抛 IndexError 直接杀掉画面线程（表现为“再也不弹”）；
- 三张/四张等距拟合在只有两张时把 4 张猜成 3 张，补认永远不触发；
- 金卡/银卡亮底、暗字、低分辨率发灰的字被固定 120/150 阈值整块切掉；
- 台服「純粹 - 法師」的短标题补认；
- 离线 OCR 的极性判断/版面模式/词框归并（用假 tesserocr 模块验证，不需要真引擎）。

运行：
    F:/python/python1/python.exe tests/test_ocr_partial_recovery.py
可选的真实 OCR（本机装了系统 OCR 时）：
    set HEX_OCR_REAL=1 && F:/python/python1/python.exe tests/test_ocr_partial_recovery.py
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vision
from data_source import norm


class FakeData:
    """最小强化名录：只提供 vision 用到的三个查询。"""

    def __init__(self, pairs, region="CN", rarity=None):
        self.region = region
        self._names = {norm(name): aid for aid, name in pairs}
        self._by_id = dict(pairs)
        self._rarity = dict(rarity or {})

    def augment_names(self):
        return self._names

    def augment(self, aid):
        if aid not in self._by_id:
            return None
        return {"rarity": self._rarity.get(aid, 0)}

    def augment_name(self, aid):
        return self._by_id.get(aid, "#%s" % aid)


# 真实官方名（都来自仓库现有测试/实机截图回归，不引入第三方译名）。
CN = FakeData([("typhoon", "台风"), ("dark", "暗影疾奔"), ("mountain", "山脉龙魂"),
               ("escape", "逃跑计划"), ("sacrifice", "升级：献祭"), ("magic", "魔法转物理")])
CN4 = FakeData([("escape", "逃跑计划"), ("sacrifice", "升级：献祭"),
                ("magic", "魔法转物理"), ("mountain", "山脉龙魂")])
TW = FakeData([("2018", "純粹 - 法師"), ("2087", "大法師"), ("t1", "泰坦的決意"),
               ("t2", "劍舞之心"), ("tw-mage", "法师")],
              region="TW", rarity={"2018": 0, "2087": 2, "t1": 0, "t2": 0})
# 合并行几何用纯合成短名（不是任何区服的译名），避免把测试数据当成真实 ID。
SHORT = FakeData([("a", "甲乙"), ("b", "丙丁"), ("c", "逃跑计划")])


def hits(*positions, cy=0.5):
    return [{"aid": str(i), "cx": x, "cy": cy} for i, x in enumerate(positions, 1)]


def workdir():
    """测试用可写目录：优先用系统临时目录；受限环境（沙箱/只读临时目录）退回仓库内
    gitignore 的 tests/out。用 os.makedirs 而不是 mkdtemp，避免 0o700 临时目录在
    某些 Windows 沙箱里无法写入。"""
    for maker in (_system_tempdir, _repo_tempdir):
        try:
            directory = maker()
        except OSError:
            continue
        try:
            probe = os.path.join(directory, ".write-probe")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("x")
            os.remove(probe)
            return directory
        except OSError:
            shutil.rmtree(directory, ignore_errors=True)
    raise unittest.SkipTest("没有可写的临时目录")


def _system_tempdir():
    return tempfile.mkdtemp(prefix="ocr_")


def _repo_tempdir():
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    os.makedirs(base, exist_ok=True)
    directory = os.path.join(base, "case_%d_%d" % (os.getpid(), time.time_ns()))
    os.makedirs(directory)
    return directory


class FindAugmentsTest(unittest.TestCase):
    def test_separate_lines(self):
        lines = [[("台风", 200, 100, 68, 40)], [("山脉龙魂", 500, 100, 136, 40)],
                 [("暗影疾奔", 800, 100, 136, 40)]]
        got = vision.find_augments(CN, lines, 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["typhoon", "mountain", "dark"])
        self.assertLess(got[0]["cx"], got[1]["cx"])
        self.assertLess(got[1]["cx"], got[2]["cx"])

    def test_merged_short_names_in_one_word(self):
        # Windows OCR 会把紧邻的两张短标题并成一个词（词框包含中间的卡片间隔），
        # 原来两字名只认“整行等于名称”，这一行两张都会漏掉。
        got = vision.find_augments(SHORT, [[("甲乙丙丁", 100, 100, 800, 40)]], 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["a", "b"])
        self.assertLess(got[0]["cx"], got[1]["cx"])
        self.assertGreater(got[1]["cx"] - got[0]["cx"], 0.08)

    def test_merged_two_short_names_as_two_words(self):
        got = vision.find_augments(SHORT, [[("甲乙", 100, 100, 120, 40),
                                            ("丙丁", 600, 100, 120, 40)]], 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["a", "b"])

    def test_merged_short_and_long_title(self):
        got = vision.find_augments(SHORT, [[("甲乙逃跑计划", 100, 100, 900, 40)]], 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["a", "c"])
        self.assertLess(got[0]["cx"], got[1]["cx"])

    def test_merged_four_titles_in_one_line(self):
        line = [[("逃跑计划升级：献祭魔法转物理山脉龙魂", 100, 100, 1600, 40)]]
        got = vision.find_augments(CN4, line, 1800, 200)
        self.assertEqual([h["aid"] for h in got], ["escape", "sacrifice", "magic", "mountain"])
        self.assertEqual(len({round(h["cx"], 3) for h in got}), 4)
        self.assertEqual([h["cx"] for h in got], sorted(h["cx"] for h in got))

    def test_two_char_names_inside_a_longer_title_are_not_double_counted(self):
        # 目录里只有两字名“法师”时，“大法師”不能拆成“大”+“法师”。
        got = vision.find_augments(TW, [[("大法師", 500, 100, 100, 40)]], 1000, 200)
        self.assertEqual(got, [])

    def test_truncated_fuzzy_window_does_not_crash(self):
        # 旧代码在行尾用 n-1 个字匹配后把 used[pos:pos+n] 全标 True，越界 IndexError，
        # 画面线程直接死掉，用户看到的是“三选一再也不弹”。
        lines = [[("魔法转物", 100, 100, 200, 40)], [("逃跑计划", 600, 100, 200, 40)]]
        got = vision.find_augments(CN, lines, 1000, 200)      # 不允许抛异常
        self.assertEqual([h["aid"] for h in got], ["magic", "escape"])

    def test_one_char_off_five_char_title(self):
        lines = [[("魔法转物王", 100, 100, 200, 40)], [("逃跑计划", 600, 100, 200, 40)],
                 [("山脉龙魂", 900, 100, 200, 40)]]
        got = vision.find_augments(CN, lines, 1200, 200)
        self.assertEqual([h["aid"] for h in got], ["magic", "escape", "mountain"])

    def test_unknown_translation_is_not_invented(self):
        lines = [[("第三方译名：台风之力", 100, 100, 300, 40)], [("逃跑计划", 600, 100, 200, 40)]]
        self.assertEqual(vision.find_augments(CN, lines, 1000, 200), [])

    def test_description_line_does_not_become_an_offer(self):
        lines = [[("台风法师在战斗中会造成额外伤害", 100, 100, 1200, 40)]]
        self.assertEqual(vision.find_augments(CN, lines, 1400, 200), [])

    def test_single_title_is_not_an_offer(self):
        self.assertEqual(vision.find_augments(CN, [[("台风", 200, 100, 68, 40)]], 1000, 200), [])

    def test_taiwan_mage_short_title(self):
        lines = [[("泰坦的決意", 100, 100, 200, 40)], [("法師", 500, 100, 80, 40)],
                 [("劍舞之心", 800, 100, 200, 40)]]
        got = vision.find_augments(TW, lines, 1200, 200)
        self.assertEqual([h["aid"] for h in got], ["t1", "2018", "t2"])

    def test_four_choice_kept(self):
        lines = [[(name, 100 + i * 350, 100, 200, 40)]
                 for i, (aid, name) in enumerate(CN4._by_id.items())]
        got = vision.find_augments(CN4, lines, 1600, 200)
        self.assertEqual(len(got), 4)


class FitCandidatesTest(unittest.TestCase):
    def test_three_cards(self):
        for left, center, right in ((0.27, 0.50, 0.73), (0.38, 0.50, 0.62)):
            for present, expected in (((left, right), center), ((left, center), right),
                                      ((center, right), left)):
                (missing,) = vision.missing_title_centers(hits(*present))
                self.assertAlmostEqual(missing, expected)
            self.assertEqual(vision.missing_title_centers(hits(left, center, right)), [])

    def test_four_cards(self):
        four = (0.14, 0.38, 0.62, 0.86)
        for missing, expected in enumerate(four):
            (found,) = vision.missing_title_centers(hits(*(p for i, p in enumerate(four) if i != missing)))
            self.assertAlmostEqual(found, expected)

    def test_four_card_hypothesis_survives_two_detections(self):
        # 只认出四选一的两张时，等距拟合有两种解释（3 张/4 张）。公开函数按更少的缺卡返回
        # 三张的解释，但 recover_missing 必须还能看到四张的候选，否则永远补不齐。
        cands = vision._fit_candidates([0.14, 0.86])
        four = next((c for _, count, c in cands if count == 4), None)
        self.assertIsNotNone(four)
        self.assertEqual(len(four), 2)
        self.assertAlmostEqual(four[0], 0.38)
        self.assertAlmostEqual(four[1], 0.62)
        self.assertEqual(len(vision.missing_title_centers(hits(0.14, 0.86))), 1)

        cands = vision._fit_candidates([0.38, 0.62])
        four = next((c for _, count, c in cands if count == 4), None)
        self.assertIsNotNone(four)
        self.assertAlmostEqual(four[0], 0.14)
        self.assertAlmostEqual(four[1], 0.86)

    def test_too_close_hits_have_no_lattice(self):
        self.assertEqual(vision.missing_title_centers(hits(0.47, 0.53)), [])
        self.assertEqual(vision._fit_candidates([0.47, 0.53]), [])

    def test_candidates_are_deduplicated(self):
        cands = vision._fit_candidates([0.3723, 0.628])
        keys = [(count, tuple(round(c, 2) for c in centers)) for _, count, centers in cands]
        self.assertEqual(len(keys), len(set(keys)))


class TitleVariantsTest(unittest.TestCase):
    """颜色/字体漏读：不管暗卡亮字、亮卡暗字还是金卡，都要有一个白底黑字的候选。"""

    @staticmethod
    def card(bg, fg):
        image = Image.new("L", (240, 64), bg)
        draw = ImageDraw.Draw(image)
        for i in range(4):                     # 四笔“字”，只关心明暗分布
            draw.rectangle((26 + i * 50, 16, 62 + i * 50, 48), fill=fg)
        return image

    def assert_readable(self, bg, fg):
        variants = vision._title_variants(self.card(bg, fg))
        self.assertGreaterEqual(len(variants), 3)
        for variant in variants:
            hist = variant.histogram()
            total = sum(hist)
            white = sum(hist[200:]) / total
            black = sum(hist[:60]) / total
            if white > 0.6 and 0.005 < black < 0.45:   # 白底、有黑字
                return
        self.fail("没有可读的白底黑字候选：bg=%s fg=%s" % (bg, fg))

    def test_dark_card_light_text(self):
        self.assert_readable(24, 240)

    def test_gold_card_dark_text(self):
        self.assert_readable(200, 20)

    def test_gold_card_light_text(self):
        self.assert_readable(190, 255)

    def test_dim_low_contrast_text(self):
        self.assert_readable(45, 105)

    def test_otsu_thresholds(self):
        image = Image.new("L", (60, 40))
        image.putdata([10 + (i % 30) if i < 1200 else 200 + (i % 40) for i in range(2400)])
        threshold = vision._otsu_threshold(image)
        self.assertTrue(20 < threshold < 200, threshold)
        self.assertEqual(vision._otsu_threshold(Image.new("L", (10, 10), 100)), 128)


class FakeOCR:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def recognize(self, path, timeout=10):
        self.calls += 1
        text = self.replies[min(self.calls - 1, len(self.replies) - 1)] if self.replies else ""
        return [[(text, 0, 0, 10, 10)]] if text else []


class RecoverMissingTest(unittest.TestCase):
    def setUp(self):
        self.dir = workdir()
        self.path = os.path.join(self.dir, "band.png")
        Image.new("L", (1000, 200), 30).save(self.path)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_three_card_middle_recovered_at_center(self):
        ocr = FakeOCR(["升级：献祭"])
        got = vision.recover_missing(ocr, CN, self.path, hits(0.27, 0.73), 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["1", "sacrifice", "2"])
        self.assertAlmostEqual(got[1]["cx"], 0.5)

    def test_four_card_outer_two_tries_the_four_card_hypothesis(self):
        # 只认出四选一的两张外侧卡时，三张的解释会把缺卡放在中间的空隙（读不出字），
        # 必须再试四张的候选，才能把两张补回来。
        ocr = FakeOCR([""] * 6 + ["升级：献祭", "魔法转物理"])
        got = vision.recover_missing(ocr, CN4, self.path, hits(0.14, 0.86), 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["1", "sacrifice", "magic", "2"])
        self.assertLessEqual(ocr.calls, 14)

    def test_four_card_left_two(self):
        ocr = FakeOCR(["魔法转物理", "山脉龙魂"])
        got = vision.recover_missing(ocr, CN4, self.path, hits(0.14, 0.38), 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["1", "2", "magic", "mountain"])

    def test_unknown_text_never_becomes_an_id(self):
        ocr = FakeOCR(["未知的第三方译名"])
        got = vision.recover_missing(ocr, CN, self.path, hits(0.27, 0.73), 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["1", "2"])
        self.assertLessEqual(ocr.calls, 14)

    def test_short_title_one_char_off_is_recovered(self):
        ocr = FakeOCR(["台虱"])
        got = vision.recover_missing(ocr, CN, self.path, hits(0.27, 0.73), 1000, 200)
        self.assertIn("typhoon", [h["aid"] for h in got])

    def test_complete_row_is_not_touched(self):
        ocr = FakeOCR(["逃跑计划"])
        original = hits(0.27, 0.5, 0.73)
        self.assertIs(vision.recover_missing(ocr, CN, self.path, original, 1000, 200), original)
        self.assertEqual(ocr.calls, 0)

    def test_four_hits_are_returned_unchanged(self):
        ocr = FakeOCR(["逃跑计划"])
        original = hits(0.14, 0.38, 0.62, 0.86)
        self.assertIs(vision.recover_missing(ocr, CN, self.path, original, 1000, 200), original)
        self.assertEqual(ocr.calls, 0)

    def test_missing_file_returns_hits(self):
        ocr = FakeOCR(["升级：献祭"])
        original = hits(0.27, 0.73)
        self.assertEqual(vision.recover_missing(ocr, CN, os.path.join(self.dir, "nope.png"),
                                                original, 1000, 200), original)

    def test_taiwan_mage_recovery(self):
        ocr = FakeOCR(["法師"])
        original = [{"aid": "t1", "cx": 0.27, "cy": 0.5}, {"aid": "t2", "cx": 0.73, "cy": 0.5}]
        got = vision.recover_missing(ocr, TW, self.path, original, 1000, 200)
        self.assertEqual([h["aid"] for h in got], ["t1", "2018", "t2"])


class OcrWorkerCompatTest(unittest.TestCase):
    def setUp(self):
        self.dir = workdir()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_ocr_screen_signature_and_last_scan(self):
        worker = vision.OcrWorker(self.dir)
        worker.ready = True
        with patch.object(vision, "save_png", return_value=(1920, 320)) as save, \
                patch.object(worker, "recognize", return_value=[[("台风", 1, 2, 3, 4)]]) as recognize:
            lines, w, h = worker.ocr_screen((0, 0, 1920, 1080), max_w=1920,
                                            crop=(0.03, 0.28, 0.97, 0.56), min_h=320, masks=())
        self.assertEqual((w, h), (1920, 320))
        self.assertEqual(lines, [[("台风", 1, 2, 3, 4)]])
        self.assertEqual(recognize.call_count, 1)
        self.assertEqual(save.call_args.args[4], 320)          # min_h 必须是位置参数原样传下去
        self.assertEqual(worker.stats["n"], 1)
        with open(os.path.join(self.dir, "last_scan.txt"), encoding="utf-8") as f:
            self.assertIn("台风", f.read())

    def test_unwritable_capture_returns_empty(self):
        worker = vision.OcrWorker(self.dir)
        worker.ready = True
        with patch.object(vision, "save_png", side_effect=OSError("locked")), \
                patch.object(worker, "recognize") as recognize:
            self.assertEqual(worker.ocr_screen((0, 0, 100, 100)), ([], 0, 0))
        recognize.assert_not_called()

    def test_stop_without_engine_is_safe(self):
        worker = vision.OcrWorker(self.dir)
        worker.stop()
        self.assertFalse(worker.ready)


class PortableOcrTest(unittest.TestCase):
    """用假的 tesserocr 模块验证离线路径的极性/版面模式/词框归并，不需要真引擎。"""

    def setUp(self):
        self.dir = workdir()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(sys.modules.pop, "tesserocr", None)

    def install_stub(self, tsv, fail_second_end=False):
        module = type(sys)("tesserocr")

        class PSM:
            SINGLE_BLOCK = 6
            SPARSE_TEXT = 11

        class API:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                self.psm = kwargs.get("psm")
                self.image = None
                self.ends = 0

            def SetPageSegMode(self, psm):
                self.psm = psm

            def SetImage(self, image):
                self.image = image

            def GetTSVText(self, page=0):
                return tsv

            def End(self):
                self.ends += 1
                if fail_second_end and self.ends > 1:
                    raise ValueError("already ended")

        module.PSM = PSM
        module.PyTessBaseAPI = API
        sys.modules["tesserocr"] = module
        return module

    def make_image(self, width, height, bg=30, glyph=False):
        path = os.path.join(self.dir, "shot.png")
        image = Image.new("L", (width, height), bg)
        if glyph:                              # 有亮字的画面才有明暗两簇，才能判断极性
            ImageDraw.Draw(image).rectangle((width // 4, height // 3,
                                             3 * width // 4, 2 * height // 3), fill=235)
        image.save(path)
        return path

    def test_line_grouping_and_gap_split(self):
        tsv = "\n".join((
            "5\t1\t1\t1\t1\t1\t100\t40\t60\t20\t96.0\t台风",
            "5\t1\t1\t1\t1\t2\t600\t40\t60\t20\t96.0\t法师",
            "5\t1\t1\t1\t2\t1\t100\t150\t80\t20\t96.0\t山脉",
            "5\t1\t1\t1\t2\t2\t140\t150\t80\t20\t96.0\t龙魂",
            "5\t1\t1\t1\t2\t3\tbad\t150\t80\t20\t96.0\t坏行",
        ))
        stub = self.install_stub(tsv)
        from portable_ocr import PortableOCR
        engine = PortableOCR("zh-Hans-CN")
        lines = engine.read(self.make_image(1000, 200, bg=20, glyph=True))
        self.assertEqual([[w[0] for w in line] for line in lines],
                         [["台风"], ["法师"], ["山脉", "龙魂"]])
        self.assertEqual(engine.api.psm, stub.PSM.SINGLE_BLOCK)
        # 深色底亮字：识别前应反相成浅底，否则 Tesseract 会整块当背景。
        self.assertGreater(engine.api.image.getpixel((0, 0)), 200)
        engine.close()
        engine.close()                          # 重复 close 不允许抛给画面线程

    def test_single_card_uses_single_block(self):
        self.install_stub("5\t1\t1\t1\t1\t1\t100\t40\t60\t20\t96.0\t台风")
        from portable_ocr import PortableOCR
        engine = PortableOCR("zh-Hans-CN")
        lines = engine.read(self.make_image(300, 120))
        self.assertEqual(engine.api.psm, 6)
        self.assertEqual([[w[0] for w in line] for line in lines], [["台风"]])
        engine.close()

    def test_close_tolerates_engine_error(self):
        self.install_stub("", fail_second_end=True)
        from portable_ocr import PortableOCR
        engine = PortableOCR("zh-Hans-CN")
        engine.close()
        engine.close()


@unittest.skipUnless(os.environ.get("HEX_OCR_REAL") == "1", "设置 HEX_OCR_REAL=1 才跑真实 OCR")
class RealOcrTest(unittest.TestCase):
    """可选：用仓库里的实机横带截图跑真正的系统 OCR（本机没装中文 OCR 时自动跳过）。"""

    def test_real_band_short_title_recovered(self):
        directory = workdir()
        engine = vision.OcrWorker(directory)
        self.addCleanup(shutil.rmtree, directory, True)
        if not engine.start():
            engine.stop()
            self.skipTest("本机没有可用的中文 OCR：%s" % engine.error)
        try:
            source = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "fixtures", "real_band_taifeng.png")
            path = os.path.join(directory, "band.png")   # 补认会在图旁写 title.png，别写进 fixtures
            shutil.copyfile(source, path)
            band = FakeData([("dark", "暗影疾奔"), ("mountain", "山脉龙魂"), ("typhoon", "台风")])
            lines = engine.recognize(path)
            found = vision.find_augments(band, lines, 2048, 367)
            # 实机横带里第三个短标题“台风”常被系统 OCR 漏掉；离线引擎可能直接读全。
            self.assertGreaterEqual(len(found), 2, [h["aid"] for h in found])
            recovered = vision.recover_missing(engine, band, path, found, 2048, 367)
            self.assertEqual([h["aid"] for h in recovered], ["dark", "mountain", "typhoon"])
        finally:
            engine.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
