"""Create assets/pdf2md.ico (simple generated icon)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(__file__).resolve().parent.parent / "assets" / "pdf2md.ico"
img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, 248, 248), radius=48, fill=(33, 82, 160))
try:
    font = ImageFont.truetype("segoeuib.ttf", 104)
except OSError:
    font = ImageFont.load_default()
d.text((128, 128), "MD", font=font, fill="white", anchor="mm")
d.polygon([(176, 186), (216, 186), (196, 222)], fill=(255, 196, 0))
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
