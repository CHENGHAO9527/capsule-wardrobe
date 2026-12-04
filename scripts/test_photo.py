"""Photo preview validation, preservation and explicit-save API checks in an isolated DB."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["CLOSET_GATE"] = "off"
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from app import db, photo
from app.main import app


def main():
    paths = db.DATA_DIR, db.IMG_DIR, db.DB_PATH
    with tempfile.TemporaryDirectory() as folder:
        db.DATA_DIR = Path(folder)
        db.IMG_DIR = Path(folder)/"images"
        db.DB_PATH = Path(folder)/"closet.db"
        try:
            db.init_db()
            raw = db.IMG_DIR/"abcdef123456_raw.jpg"
            image = Image.new("RGB", (500,600), "#eeeeee")
            ImageDraw.Draw(image).rectangle((130,90,370,510),fill="#263549")
            image.save(raw)
            original = hashlib.sha256(raw.read_bytes()).digest()
            client = TestClient(app)
            created = client.post('/api/items',json={"name":"test","slot":"L1","category":"T恤","img_raw":"/img/"+raw.name})
            assert created.status_code == 200, created.text
            item_id = created.json()['id']
            before = client.get('/api/items').json()
            payload = {"img_raw":"/img/"+raw.name,"background":"plain"}
            response = client.post('/api/photos/prepare',json=payload)
            assert response.status_code == 200, response.text
            result = response.json()
            assert client.get('/api/items').json() == before, 'Preview must not mutate wardrobe'
            assert hashlib.sha256(raw.read_bytes()).digest() == original
            with Image.open(db.IMG_DIR/Path(result['img_display']).name) as im:
                assert im.size == (1080,1350)
                assert im.getpixel((0,0)) == (255,255,255)
            assert result['img_mask']
            for changes in ({'crop':[.8,.1,.2,.9]}, {'crop':[0,0,.001,.001]},
                            {'crop':[0,1]}, {'padding':.9}, {'background':'invent'},
                            {'img_raw':'/img/../../llm.json'}, {'img_raw':'/img/000000000000_raw.jpg'}):
                invalid=client.post('/api/photos/prepare',json={**payload,**changes})
                assert invalid.status_code in (400,404,422), invalid.text
            extract = client.post('/api/photos/prepare',json={**payload,'background':'cutout'})
            assert extract.status_code == 200, extract.text
            fields = {k:result[k] for k in ('img_display','img_llm','img_mask')}
            saved=client.patch(f'/api/items/{item_id}',json=fields)
            assert saved.status_code == 200 and saved.json()['img_display']==result['img_display']
            assert saved.json()['img_raw']==payload['img_raw']
            assert hashlib.sha256(raw.read_bytes()).digest()==original
            print('PASS: preview isolation, original preservation, white canvas, mask, invalid input, extraction and explicit save')
        finally:
            db.DATA_DIR, db.IMG_DIR, db.DB_PATH = paths


if __name__ == '__main__':
    main()
