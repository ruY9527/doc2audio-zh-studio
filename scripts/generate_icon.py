"""生成应用图标：靛蓝圆角方形 + 文档页 + 声波。

输出（三端共用一套矢量绘制逻辑，避免图标风格在不同平台漂移）：

- ``assets/app.ico``：多尺寸（16/32/48/64/128/256），供任务栏、桌面快捷方式、
  Inno Setup 安装向导与 exe 图标使用；
- ``assets/app.png``：256×256，供启动过渡页、关于弹窗、Linux 窗口与网页 favicon；
- ``assets/app.icns``：macOS 专用多分辨率图标集（`.app` / `.dmg` 里用它）。

.icns 直接由 Pillow 写 ``format="ICNS"``，因此在 Windows / Linux 上也能生成，
不需要 macOS 的 ``iconutil``。

用法：``python scripts/generate_icon.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"

#: 图标尺寸集合（Windows 图标规范）
SIZES = (16, 32, 48, 64, 128, 256)

#: macOS ICNS 支持的尺寸（Pillow 只接受这几个值作为单图存的尺寸）
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)

#: 主色（与前端 --primary 一致）
PRIMARY = (37, 99, 235)
PRIMARY_LIGHT = (79, 142, 247)
WHITE = (255, 255, 255)
PAPER = (255, 255, 255)
PAPER_SHADE = (219, 234, 254)


def _rounded_rect(draw, box, radius: int, fill) -> None:
    """在 ``box`` 内画圆角矩形。"""
    x0, y0, x1, y1 = box
    radius = max(0, min(radius, (x1 - x0) // 2, (y1 - y0) // 2))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill)


def _vertical_gradient(size: int, top: tuple, bottom: tuple):
    """生成对角渐变色块，让圆角背景不显得死板。"""
    from PIL import Image

    grad = Image.new("RGB", (size, size))
    pixels = grad.load()
    for y in range(size):
        # 简单的线性混合
        t = y / max(1, size - 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        for x in range(size):
            pixels[x, y] = (r, g, b)
    return grad


def render_icon(size: int = 256):
    """渲染单尺寸 RGBA 图标。"""
    from PIL import Image, ImageDraw

    scale = size / 256.0

    def s(v: float) -> int:
        return int(round(v * scale))

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # 1) 圆角方形渐变底
    bg = _vertical_gradient(size, PRIMARY_LIGHT, PRIMARY).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=s(56), fill=255)
    canvas.paste(bg, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)

    # 2) 文档页（白色，右上角折角）
    doc_left, doc_top, doc_right, doc_bottom = s(62), s(54), s(150), s(202)
    fold = s(26)
    paper = [
        (doc_left, doc_top),
        (doc_right - fold, doc_top),
        (doc_right, doc_top + fold),
        (doc_right, doc_bottom),
        (doc_left, doc_bottom),
    ]
    draw.polygon(paper, fill=PAPER)
    # 折角阴影
    draw.polygon(
        [(doc_right - fold, doc_top), (doc_right, doc_top + fold), (doc_right - fold, doc_top + fold)],
        fill=PAPER_SHADE,
    )

    # 3) 文档上的文字线（细横线，暗示“文档”）
    line_color = (191, 214, 250)
    for y, width in ((s(92), s(52)), (s(112), s(52)), (s(132), s(32))):
        draw.rounded_rectangle(
            [doc_left + s(13), y, doc_left + s(13) + width, y + s(7)],
            radius=s(3),
            fill=line_color,
        )

    # 4) 声波（三条竖条，落在文档右侧，形成“读出来”的含义）
    bar_w = s(15)
    gap = s(9)
    bar_x0 = s(162)
    wave_specs = (
        (s(104), s(48)),
        (s(86), s(84)),
        (s(112), s(32)),
    )
    for i, (top, height) in enumerate(wave_specs):
        x = bar_x0 + i * (bar_w + gap)
        draw.rounded_rectangle(
            [x, top, x + bar_w, top + height],
            radius=bar_w // 2,
            fill=WHITE,
        )

    return canvas


def build(
    sizes=SIZES, out_dir: Path = ASSETS_DIR, icns_size: int = 512
) -> "tuple[Path, Path, Path]":
    """生成 ``app.ico`` / ``app.png`` / ``app.icns``，返回三个路径。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    ico_path = out_dir / "app.ico"
    png_path = out_dir / "app.png"
    icns_path = out_dir / "app.icns"

    images = [render_icon(size) for size in sizes]
    largest = images[-1] if images else render_icon(256)
    largest.save(png_path, format="PNG")

    # PIL 写 ico 时用 sizes 参数从最大图重采样，质量最稳
    largest.save(ico_path, format="ICO", sizes=[(s, s) for s in sizes])

    build_icns(icns_path, icns_size)
    return ico_path, png_path, icns_path


def build_icns(target: Path, size: int = 512) -> Path:
    """写出 macOS ``.icns``。

    Pillow 允许直接以 ``format="ICNS"`` 保存，尺寸必须是 ICNS 规范支持的
    值；这里默认 512，等同于 Retina 下 256pt 的清晰度，也兼顾体积。
    """
    if size not in ICNS_SIZES:
        size = 512
    icon = render_icon(size)
    target.parent.mkdir(parents=True, exist_ok=True)
    icon.save(target, format="ICNS")
    return target


def main() -> int:
    try:
        from PIL import Image  # noqa: F401
    except Exception:
        print("[FAIL] 需要 Pillow：python -m pip install pillow")
        return 1

    ico, png, icns = build()
    print(f"[PASS] 图标已生成：{ico}（{ico.stat().st_size} 字节）")
    print(f"[PASS] 预览图已生成：{png}（{png.stat().st_size} 字节）")
    print(f"[PASS] macOS 图标已生成：{icns}（{icns.stat().st_size} 字节）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
