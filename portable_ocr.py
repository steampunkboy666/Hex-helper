"""离线中文 OCR。只在选定区服的系统识别引擎不可用时加载。

和系统 OCR（Windows.Media.Ocr）走同一条识别链路：输入是整条标题横带或单张标题小图，
输出是“每一行 [ (文字, x, y, w, h), ... ]”。这里只做三件事：按画面亮度决定极性、
把 Tesseract 的词框按行归并（同一行里横向间隔过大就当成两张卡片），
以及容忍个别版本输出的坏词框。

版面模式保持 SINGLE_BLOCK：实测同一批标题在 SPARSE_TEXT 下会整张漏掉（例如
1920 宽的合成四选一少读一张），而 SINGLE_BLOCK 下四张都能读出，靠下面的间隔切分
就能把卡片分开。"""
import os
from pathlib import Path

from PIL import Image, ImageOps

import config


def _otsu_threshold(hist, total):
    """Otsu 阈值；画面几乎单色时返回 None。"""
    if not total:
        return None
    sum_all = sum(i * h for i, h in enumerate(hist))
    weight_b, sum_b, best, threshold = 0, 0.0, -1.0, None
    for t, h in enumerate(hist):
        weight_b += h
        if not weight_b:
            continue
        weight_f = total - weight_b
        if not weight_f:
            break
        sum_b += t * h
        mean_b = sum_b / weight_b
        mean_f = (sum_all - sum_b) / weight_f
        var = weight_b * weight_f * (mean_b - mean_f) ** 2
        if var > best:
            best, threshold = var, t
    return threshold


def _invert_needed(image):
    """Tesseract 偏好白底黑字：把画面分成明暗两簇，字通常是面积更小的那一类。
    少数派偏亮（暗卡/暗底上的亮字）就整体反相；画面几乎单色时退回按均值判断。"""
    hist = image.histogram()
    total = sum(hist)
    if not total:
        return False
    threshold = _otsu_threshold(hist, total)
    if threshold is None:
        return False
    dark = sum(hist[:threshold + 1])
    bright = total - dark
    if min(dark, bright) < total * 0.002:      # 几乎没有对比：按整体明暗兜底
        mean = sum(i * h for i, h in enumerate(hist)) / total
        return mean < 128
    return bright < dark


def _line_gap(image_height, image_width):
    """同一行里两个词框的横向间隔超过这个值就当成两张卡片（而不是一个标题里的空格）。"""
    return max(2 * image_height, image_width * 0.035)


class PortableOCR:
    def __init__(self, language):
        # 控制 OpenMP 线程数，避免在低配置电脑上与游戏争用 CPU。
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
        import tesserocr

        self.lib = tesserocr
        model = "chi_tra" if language == "zh-Hant-TW" else "chi_sim"
        self.path = str(Path(config.RES_DIR) / "assets" / "tessdata")
        self.api = tesserocr.PyTessBaseAPI(
            path=self.path, lang=model, psm=tesserocr.PSM.SINGLE_BLOCK,
        )
        self.language = language

    def read(self, path):
        with Image.open(path) as src:
            image = ImageOps.grayscale(src)
        # 标题通常是深色卡片上的亮字；单卡补认传入的是白底黑字。按直方图判断比 1x1 均值稳。
        if _invert_needed(image):
            image = ImageOps.invert(image)
        self.api.SetImage(image)
        lines = []
        for record in self.api.GetTSVText(0).splitlines():
            fields = record.split("\t", 11)
            if len(fields) != 12 or fields[0] != "5":
                continue
            if not fields[11].strip():
                continue
            try:
                x, y, w, h = (int(v) for v in fields[6:10])
            except ValueError:                 # 个别引擎版本会输出空/非数字框，跳过即可
                continue
            key = tuple(fields[1:5])
            previous = lines[-1][1][-1] if lines else None
            separated = bool(previous) and x - previous[1] - previous[3] > _line_gap(
                max(h, previous[4]), max(image.width, 1))
            if not lines or lines[-1][0] != key or separated:
                lines.append((key, []))
            lines[-1][1].append((fields[11], x, y, w, h))
        return [words for _, words in lines]

    def close(self):
        try:
            self.api.End()
        except Exception:  # noqa: BLE001  引擎已释放时不要再抛给画面线程
            pass
