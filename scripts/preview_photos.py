"""Build a private comparison sheet from real wardrobe photos, without changing items."""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw, ImageFont, ImageOps
from app.photo import prepare


def main():
    output = ROOT / "data" / "photo-review"
    output.mkdir(parents=True, exist_ok=True)
    ids = [100, 94, 95, 96, 99, 101, 106, 108]
    conn = sqlite3.connect(f"file:{(ROOT/'data/closet.db').as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(conn.execute("SELECT * FROM items WHERE id=?", (i,)).fetchone()) for i in ids]
    conn.close()
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
    small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    sheet = Image.new("RGB", (1320, 1920), "#eeeae4")
    draw = ImageDraw.Draw(sheet)
    manifest = []
    for index, item in enumerate(rows):
        source = ROOT / "data/images" / Path(item["img_raw"]).name
        crop = {100: [0, .23, 1, .67], 101: [0, .23, 1, .67],
                99: [0, .35, 1, .65]}.get(item["id"])
        mode = "cutout" if item["id"] in (106, 108) else "plain"
        result = prepare(source, output, crop=crop, background=mode)
        manifest.append({"id": item["id"], "name": item["name"], "before": item["img_display"], **result})
        x, y = (index % 2)*660, (index // 2)*480
        draw.text((x+15,y+8), f'{item["id"]} · {item["name"]}', fill="#28221b", font=font)
        files = [source, ROOT/"data/images"/Path(item["img_display"]).name, output/Path(result["img_display"]).name]
        for col, (path,label) in enumerate(zip(files,["原图","当前展示","整理预览"])):
            with Image.open(path) as opened:
                image = ImageOps.contain(opened.convert("RGB"), (200,365))
            xx, yy = x+10+col*215, y+60
            draw.rectangle((xx,yy,xx+200,yy+365),fill="white")
            sheet.paste(image,(xx+(200-image.width)//2,yy+(365-image.height)//2))
            draw.text((xx,y+35),label,font=small,fill="#635a4e")
        draw.text((x+12,y+435), result["message"][:40], font=small, fill="#635a4e")
    sheet.save(output/"comparison.jpg", quality=94)
    (output/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(output/"comparison.jpg")


if __name__ == "__main__":
    main()
