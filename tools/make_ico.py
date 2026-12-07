"""从 assets/icon.png 生成 Windows 多尺寸图标 assets/icon.ico。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "assets" / "icon.png"
TARGET = ROOT / "assets" / "icon.ico"
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> None:
    image = Image.open(SOURCE).convert("RGBA")
    # 统一成正方形，避免非正方形源图被拉伸。
    side = max(image.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2), image)

    base = canvas.resize((256, 256), Image.LANCZOS)
    base.save(TARGET, format="ICO", sizes=SIZES)
    print(f"icon written to {TARGET}")


if __name__ == "__main__":
    main()
