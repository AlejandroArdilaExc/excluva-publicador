#!/usr/bin/env python3
"""Deja un post listo en cola/ a partir de una carpeta con los PNG (o el video) y el caption.

Uso (en la Mac):
  python3 preparar.py <carpeta> --cuenta alejandroardilaar --fecha "2026-12-26 18:00"
      [--tipo carrusel|imagen|reel|historia] [--caption archivo.txt] [--nombre slug] [--ia]

- La hora es de Colombia (UTC-5).
- Convierte los PNG a JPG (Instagram solo acepta JPG) y los numera 01.jpg, 02.jpg…
- El caption sale de caption.txt dentro de la carpeta, salvo que pases --caption.
- No sube nada: después hay que hacer commit y push del repo.
"""
import argparse
import datetime
import json
import pathlib
import re
import shutil
import sys

from PIL import Image

RAIZ = pathlib.Path(__file__).resolve().parent
COLA = RAIZ / "cola"
CUENTAS = ("alejandroardilaar", "excluvaformat")
ZONA = datetime.timezone(datetime.timedelta(hours=-5))
IMAGENES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEOS = {".mp4", ".mov"}


def slug_de(carpeta):
    nombre = carpeta.name
    if nombre in ("carrusel-png", "png"):
        nombre = carpeta.parent.name
    nombre = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", nombre)
    nombre = re.sub(r"-slides$", "", nombre)
    return nombre or "post"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("carpeta", type=pathlib.Path)
    p.add_argument("--cuenta", required=True, choices=CUENTAS)
    p.add_argument("--fecha", required=True, help='hora de Colombia, ej. "2026-12-26 18:00"')
    p.add_argument("--tipo", default="carrusel", choices=("carrusel", "imagen", "reel", "historia"))
    p.add_argument("--caption", type=pathlib.Path)
    p.add_argument("--nombre")
    p.add_argument("--ia", action="store_true", help="pide la etiqueta 'Info de IA' de Instagram")
    p.add_argument("--portada-seg", type=float, help="reel: segundo del video que va de portada")
    p.add_argument("--angulo", help='ángulo del banco, ej. "08 Q5": sirve para agrupar las métricas')
    a = p.parse_args()

    origen = a.carpeta.expanduser().resolve()
    if not origen.is_dir():
        sys.exit(f"No encuentro la carpeta {origen}")
    fecha = datetime.datetime.strptime(a.fecha, "%Y-%m-%d %H:%M").replace(tzinfo=ZONA)

    medios = sorted(f for f in origen.iterdir() if f.suffix.lower() in IMAGENES | VIDEOS)
    if a.tipo in ("reel",):
        medios = [f for f in medios if f.suffix.lower() in VIDEOS]
    if not medios:
        sys.exit("No hay imágenes ni videos en esa carpeta.")
    if a.tipo == "carrusel" and not 2 <= len(medios) <= 10:
        sys.exit(f"Un carrusel lleva de 2 a 10 archivos; hay {len(medios)}.")
    if a.tipo in ("imagen", "reel", "historia") and len(medios) != 1:
        sys.exit(f"Un post tipo {a.tipo} lleva 1 archivo; hay {len(medios)}.")

    caption_txt = a.caption or origen / "caption.txt"
    caption = caption_txt.read_text(encoding="utf-8").strip() if caption_txt.exists() else ""
    if a.tipo != "historia" and not caption:
        print("Ojo: el post va sin caption.")

    nombre = f"{fecha:%Y-%m-%d-%H%M}-{a.cuenta}-{a.nombre or slug_de(origen)}"
    destino = COLA / nombre
    if destino.exists():
        sys.exit(f"Ya hay un post en cola con ese nombre: {destino}")
    destino.mkdir(parents=True)

    archivos = []
    for i, f in enumerate(medios, 1):
        if f.suffix.lower() in VIDEOS:
            salida = destino / f"{i:02d}{f.suffix.lower()}"
            shutil.copy2(f, salida)
        else:
            salida = destino / f"{i:02d}.jpg"
            imagen = Image.open(f)
            if imagen.mode in ("RGBA", "LA", "P"):
                fondo = Image.new("RGB", imagen.size, (255, 255, 255))
                fondo.paste(imagen.convert("RGBA"), mask=imagen.convert("RGBA").split()[-1])
                imagen = fondo
            imagen.convert("RGB").save(salida, "JPEG", quality=95, subsampling=0, optimize=True)
        archivos.append(salida.name)

    post = {
        "cuenta": a.cuenta,
        "tipo": a.tipo,
        "fecha": fecha.isoformat(),
        "caption": caption,
        "archivos": archivos,
    }
    if a.ia:
        post["ia"] = True
    if a.angulo:
        post["angulo"] = a.angulo.strip()
    if a.portada_seg is not None:
        post["portada_ms"] = int(a.portada_seg * 1000)
    (destino / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"En cola: {destino.relative_to(RAIZ)} · @{a.cuenta} · {a.tipo} · {len(archivos)} archivo(s) · "
          f"{fecha:%d/%m %H:%M} hora Colombia")


if __name__ == "__main__":
    main()
