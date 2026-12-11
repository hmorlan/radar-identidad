"""Compara el modelo de imagen actual con otro sobre ediciones ya publicadas.

Para cada fecha toma de los checkpoints el prompt exacto con que se generó la imagen
de la edición, lo vuelve a generar con ``--model`` (mismas 2 referencias, 21:9, 2K,
al momento, sin Batch), lo pasa por la misma revisión visual de Haiku que el
pipeline y guarda la imagen publicada y la nueva lado a lado. No publica nada.

    GOOGLE_API_KEY=... ANTHROPIC_API_KEY=... python3 scripts/probar_imagen.py \\
        --model gemini-nano-banana-3 --diag data/diag --dates 2026-12-07 2026-12-11
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from generators import hero_v32  # noqa: E402
from generators.image_client import NativeGeminiClient  # noqa: E402


def lado_a_lado(actual: bytes, nueva: bytes) -> bytes:
    a = Image.open(io.BytesIO(actual)).convert("RGB")
    b = Image.open(io.BytesIO(nueva)).convert("RGB")
    ancho = 1400
    a = a.resize((ancho, int(a.height * ancho / a.width)))
    b = b.resize((ancho, int(b.height * ancho / b.width)))
    lienzo = Image.new("RGB", (ancho, a.height + b.height + 20), "white")
    lienzo.paste(a, (0, 0))
    lienzo.paste(b, (0, a.height + 20))
    out = io.BytesIO()
    lienzo.save(out, "JPEG", quality=88)
    return out.getvalue()


async def una(client, fecha: str, diag: Path, out: Path) -> dict:
    hero = json.loads((diag / "checkpoints" / fecha / "hero.json").read_text(encoding="utf-8"))
    prompt = hero.get("hero_image_prompt") or ""
    actuales = sorted((diag / "checkpoints" / fecha / "hero").glob("*-ok.jpg"))
    refs = hero_v32.load_references()
    resp = await client.generate(prompt=prompt, reference_images=refs)
    ok, razon, _ = await hero_v32._evaluate(resp, "mosaico")
    nueva = hero_v32.hp.jpeg_bytes(hero_v32.hp.to_image(hero_v32.hp.load_rgb(resp.image_data)), 90)
    (out / f"{fecha}-nueva.jpg").write_bytes(nueva)
    res = {"fecha": fecha, "modelo": client.model, "paso_revision": ok, "razon": razon,
           "usage": resp.usage, "prompt_chars": len(prompt)}
    if actuales:
        actual = actuales[0].read_bytes()
        (out / f"{fecha}-actual.jpg").write_bytes(actual)
        (out / f"{fecha}-arriba-actual-abajo-nueva.jpg").write_bytes(lado_a_lado(actual, nueva))
    return res


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--diag", required=True, help="carpeta con checkpoints/<fecha>/hero.json")
    ap.add_argument("--dates", nargs="+", required=True)
    ap.add_argument("--out", default="prueba-imagen")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    hero_v32.hp.configure(hero_v32.load_prompt_blocks().get("control"))
    client = NativeGeminiClient(api_key=os.environ["GOOGLE_API_KEY"], model=args.model)
    resultados = []
    for fecha in args.dates:
        try:
            r = await una(client, fecha, Path(args.diag), out)
        except Exception as e:  # noqa: BLE001
            r = {"fecha": fecha, "error": f"{type(e).__name__}: {e}"}
        print(json.dumps(r, ensure_ascii=False, default=str))
        resultados.append(r)
    (out / "resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    return 0 if all("error" not in r for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
