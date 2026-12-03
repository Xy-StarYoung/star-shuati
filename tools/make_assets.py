# -*- coding: utf-8 -*-
"""生成应用图标与首页插画（纯 Qt 绘制，不依赖任何外部素材）。

用法（在仓库根目录）::

    python tools/make_assets.py

产出（app/assets/）::

    icon.ico          多尺寸 Windows 图标（16/20/24/32/40/48/64/128/256）
    icon_256.png      256px 透明底图标，备用
    logo_avatar.png   96px 圆角头像，侧栏与关于页用
    home_art.jpg      512px 首页插画卡（想换成自己的图，直接覆盖这个文件即可）

图形语言：深蓝到紫的渐变底 + 白色五角星，和应用主色 (#2f6fed / #8b5cf6) 一致。
所有尺寸都在高分辨率画布上绘制后平滑缩小，16px 也不糊。
"""
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QGuiApplication, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRadialGradient)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
BASE = 1024          # 绘制基准边长
_APP = None          # QGuiApplication 实例，必须在整个进程内存活
BLUE = "#2f6fed"
PURPLE = "#8b5cf6"
NAVY = "#131a33"


def star_path(cx: float, cy: float, outer: float, inner_ratio: float = 0.382) -> QPainterPath:
    """五角星路径：外接半径 outer，内接半径 outer * inner_ratio。"""
    import math

    path = QPainterPath()
    for i in range(10):
        radius = outer if i % 2 == 0 else outer * inner_ratio
        angle = -math.pi / 2 + i * math.pi / 5
        point = QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
        if i == 0:
            path.moveTo(point)
        else:
            path.lineTo(point)
    path.closeSubpath()
    return path


def draw_emblem(p: QPainter, side: float, radius_ratio: float, with_glow: bool) -> None:
    """在 side×side 画布上画渐变圆角底 + 白星。"""
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    rect = QRectF(0, 0, side, side)
    grad = QLinearGradient(0, 0, side, side)
    grad.setColorAt(0.0, QColor(BLUE))
    grad.setColorAt(0.55, QColor("#5b6ff0"))
    grad.setColorAt(1.0, QColor(PURPLE))

    path = QPainterPath()
    path.addRoundedRect(rect, side * radius_ratio, side * radius_ratio)
    p.fillPath(path, grad)

    if with_glow:
        glow = QRadialGradient(side * 0.34, side * 0.28, side * 0.62)
        glow.setColorAt(0.0, QColor(255, 255, 255, 70))
        glow.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(path, glow)

    # 白星：居中略偏上，视觉重心更稳
    star = star_path(side * 0.5, side * 0.515, side * 0.295)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 242))
    p.drawPath(star)

    # 极淡内描边：让浅色图标在白色背景上也有轮廓
    if with_glow:
        pen = QPen(QColor(0, 0, 0, 26))
        pen.setWidthF(max(1.0, side * 0.006))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        inset = pen.widthF() / 2
        p.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                          side * radius_ratio, side * radius_ratio)


def render_icon(side: int) -> QImage:
    img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    draw_emblem(p, BASE, 0.225, True)
    p.end()
    return img.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def write_ico(images, path: Path) -> None:
    """把多张 PNG 打包成 ICO（Vista 起原生支持 PNG 条目）。"""
    blobs = []
    for img in images:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        blobs.append(bytes(buf.data()))
        buf.close()

    count = len(blobs)
    header = struct.pack("<HHH", 0, 1, count)          # reserved, type=icon, count
    offset = 6 + 16 * count
    directory, payload = b"", b""
    for img, blob in zip(images, blobs):
        w = 0 if img.width() >= 256 else img.width()
        h = 0 if img.height() >= 256 else img.height()
        directory += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset)
        payload += blob
        offset += len(blob)
    path.write_bytes(header + directory + payload)


def render_home_art(side: int = 512) -> QImage:
    img = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(NAVY))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)

    bg = QLinearGradient(0, 0, side, side)
    bg.setColorAt(0.0, QColor("#141c38"))
    bg.setColorAt(0.5, QColor("#1d2650"))
    bg.setColorAt(1.0, QColor("#2a1f52"))
    p.fillRect(0, 0, side, side, bg)

    glow = QRadialGradient(side * 0.5, side * 0.46, side * 0.62)
    glow.setColorAt(0.0, QColor(99, 132, 255, 120))
    glow.setColorAt(0.55, QColor(99, 132, 255, 28))
    glow.setColorAt(1.0, QColor(99, 132, 255, 0))
    p.fillRect(0, 0, side, side, glow)

    # 固定种子的"星点"，保证每次生成结果一致
    import random
    rnd = random.Random(20261203)
    p.setPen(Qt.NoPen)
    for _ in range(150):
        x, y = rnd.uniform(0, side), rnd.uniform(0, side)
        r = rnd.choice((0.8, 1.0, 1.4, 2.0))
        alpha = rnd.randint(40, 190)
        p.setBrush(QColor(255, 255, 255, alpha))
        p.drawEllipse(QPointF(x, y), r, r)

    # 中央大星 + 外圈细环
    p.setBrush(QColor(255, 255, 255, 236))
    p.drawPath(star_path(side * 0.5, side * 0.5, side * 0.24))
    ring = QPen(QColor(255, 255, 255, 46))
    ring.setWidthF(side * 0.006)
    p.setPen(ring)
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(side * 0.5, side * 0.5), side * 0.33, side * 0.33)

    # 四角小星点缀（四角星形，比圆点更有"星"的味道）
    for cx, cy, rr, alpha in ((0.19, 0.22, 0.030, 150), (0.82, 0.30, 0.020, 110),
                              (0.26, 0.79, 0.018, 100), (0.77, 0.74, 0.026, 130)):
        p.setBrush(QColor(255, 255, 255, alpha))
        p.setPen(Qt.NoPen)
        p.drawPath(star_path(side * cx, side * cy, side * rr, 0.30))
    p.end()
    return img


def main() -> None:
    global _APP
    _APP = QGuiApplication([])        # QPainter 需要 GUI 应用实例（offscreen 即可）；
    # 必须挂在模块级，函数返回被回收后绘制会崩
    OUT.mkdir(parents=True, exist_ok=True)

    images = [render_icon(s) for s in SIZES]
    write_ico(images, OUT / "icon.ico")
    render_icon(256).save(str(OUT / "icon_256.png"), "PNG")

    avatar = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    avatar.fill(Qt.transparent)
    p = QPainter(avatar)
    draw_emblem(p, BASE, 0.30, True)
    p.end()
    avatar.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(
        str(OUT / "logo_avatar.png"), "PNG")

    render_home_art().save(str(OUT / "home_art.jpg"), "JPG", 92)

    for name in ("icon.ico", "icon_256.png", "logo_avatar.png", "home_art.jpg"):
        path = OUT / name
        print(f"{name:18s} {path.stat().st_size / 1024:7.1f} KB")
    print("done ->", OUT)


if __name__ == "__main__":
    main()
