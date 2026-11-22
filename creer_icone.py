from PIL import Image, ImageDraw, ImageFont

SIZE = 256
CYAN = (0, 243, 255, 255)
DARK = (5, 5, 8, 255)

img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# Fond sombre arrondi avec un contour cyan
d.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=48, fill=DARK, outline=CYAN, width=10)

# Anneau lumineux
d.ellipse((50, 50, SIZE - 50, SIZE - 50), outline=CYAN, width=8)

# Lettre A centrée
try:
    font = ImageFont.truetype("arialbd.ttf", 130)
except OSError:
    font = ImageFont.load_default(size=130)

bbox = d.textbbox((0, 0), "A", font=font)
w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
d.text(((SIZE - w) / 2 - bbox[0], (SIZE - h) / 2 - bbox[1]), "A", font=font, fill=CYAN)

img.save("alia.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
print("Icône créée : alia.ico")