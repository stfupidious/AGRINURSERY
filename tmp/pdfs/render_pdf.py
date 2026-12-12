from pathlib import Path

import fitz
from PIL import Image, ImageOps
from pypdf import PdfReader


root = Path(__file__).resolve().parents[2]
pdf_path = root / "output" / "pdf" / "AGRINURSERY_Project_Structure.pdf"
render_dir = root / "tmp" / "pdfs" / "rendered"
render_dir.mkdir(parents=True, exist_ok=True)

pdf = fitz.open(pdf_path)
thumbs = []
for index, page in enumerate(pdf):
    pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
    image_path = render_dir / f"page-{index + 1:02d}.png"
    pix.save(image_path)
    image = Image.open(image_path).convert("RGB")
    image.thumbnail((420, 560))
    framed = ImageOps.expand(image, border=6, fill=(210, 220, 214))
    thumbs.append(framed)

columns = 3
rows = (len(thumbs) + columns - 1) // columns
thumb_w = max(image.width for image in thumbs)
thumb_h = max(image.height for image in thumbs)
sheet = Image.new("RGB", (columns * thumb_w, rows * thumb_h), (240, 244, 241))
for index, image in enumerate(thumbs):
    x = (index % columns) * thumb_w
    y = (index // columns) * thumb_h
    sheet.paste(image, (x, y))
sheet.save(render_dir / "contact-sheet.png")

reader = PdfReader(str(pdf_path))
pages_text = [page.extract_text() or "" for page in reader.pages]
all_text = "\n".join(pages_text)
required = [
    "Complete included file tree", "backend/app/routers/", "frontend/src/",
    "firmware/AgriNurseryESP32/", "backend/data/agrinursery.db",
    "firmware/AgriNurseryESP32/secrets.h", "frontend/dist/",
]
missing = [phrase for phrase in required if phrase not in all_text]
print(f"Pages: {len(reader.pages)}")
print(f"Text chars: {len(all_text)}")
print(f"Rendered pages: {len(thumbs)}")
print(f"Contact sheet: {render_dir / 'contact-sheet.png'}")
print("Missing required text:", missing)
if missing:
    raise SystemExit(1)
