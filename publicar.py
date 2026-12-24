#!/usr/bin/env python3
"""Publicador de Excluva: publica en Instagram lo que ya está vencido en cola/.

Lo corre GitHub Actions cada 15 minutos. Solo usa la librería estándar.

Usa un token de usuario del sistema del portafolio comercial de Meta (no vence) con
acceso a las dos cuentas de Instagram. Va en el secreto IG_TOKEN_SISTEMA.

Modos:
  python3 publicar.py              publica lo vencido
  python3 publicar.py --revisar    revisa la cola sin publicar ni usar el token
  python3 publicar.py --cuentas    prueba el token: encuentra las dos cuentas y su cupo
"""
import datetime
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.facebook.com/v23.0"
RAIZ = pathlib.Path(__file__).resolve().parent
COLA = RAIZ / "cola"
PUBLICADOS = RAIZ / "publicados"
ATRASADOS = RAIZ / "atrasados"

# cuentas de Instagram en las que se publica
CUENTAS = ("alejandroardilaar", "excluvaformat")
SECRETO_TOKEN = "IG_TOKEN_SISTEMA"
TIPOS = {"carrusel", "imagen", "reel", "historia"}
IMAGEN = {".jpg", ".jpeg"}
VIDEO = {".mp4", ".mov"}
MAX_ATRASO = datetime.timedelta(hours=12)  # más tarde que esto, no se publica: se avisa


class ErrorPublicador(Exception):
    pass


# ---------- llamadas a la API ----------

def llamar(metodo, ruta, token, datos=None):
    """Llama a la API de Instagram. Nunca imprime el token."""
    datos = dict(datos or {})
    datos["access_token"] = token
    url = ruta if ruta.startswith("http") else f"{API}/{ruta}"
    cuerpo = None
    if metodo == "GET":
        url += "?" + urllib.parse.urlencode(datos)
    else:
        cuerpo = urllib.parse.urlencode(datos).encode()
    pedido = urllib.request.Request(url, data=cuerpo, method=metodo)
    try:
        with urllib.request.urlopen(pedido, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detalle = e.read().decode(errors="replace")
        raise ErrorPublicador(f"{metodo} {ruta.split('?')[0]} respondió {e.code}: {detalle}") from None


def subir_video(contenedor, uri, token, archivo):
    """Sube un video directo a Meta (subida reanudable), sin link público."""
    datos = archivo.read_bytes()
    pedido = urllib.request.Request(
        uri,
        data=datos,
        method="POST",
        headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(datos))},
    )
    try:
        with urllib.request.urlopen(pedido, timeout=600) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise ErrorPublicador(f"subida del video {archivo.name} respondió {e.code}: {e.read().decode(errors='replace')}") from None


def esperar(contenedor, token, minutos):
    """Espera a que Instagram termine de procesar un contenedor."""
    limite = time.time() + minutos * 60
    while True:
        r = llamar("GET", contenedor, token, {"fields": "status_code,status"})
        estado = r.get("status_code")
        if estado in ("FINISHED", "PUBLISHED"):
            return
        if estado in ("ERROR", "EXPIRED"):
            raise ErrorPublicador(f"Instagram no pudo procesar el contenedor {contenedor}: {r.get('status')}")
        if time.time() > limite:
            raise ErrorPublicador(f"el contenedor {contenedor} seguía en {estado} después de {minutos} min")
        time.sleep(5)


def url_publica(carpeta, archivo):
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ.get("GITHUB_SHA", "main")
    ruta = urllib.parse.quote(f"cola/{carpeta.name}/{archivo}")
    return f"https://raw.githubusercontent.com/{repo}/{sha}/{ruta}"


# ---------- cola ----------

def leer_post(carpeta):
    archivo = carpeta / "post.json"
    if not archivo.exists():
        raise ErrorPublicador(f"{carpeta.name}: falta post.json")
    post = json.loads(archivo.read_text(encoding="utf-8"))
    errores = []
    if post.get("cuenta") not in CUENTAS:
        errores.append(f"cuenta '{post.get('cuenta')}' no existe (usa {', '.join(CUENTAS)})")
    if post.get("tipo") not in TIPOS:
        errores.append(f"tipo '{post.get('tipo')}' no existe (usa {', '.join(sorted(TIPOS))})")
    try:
        fecha = datetime.datetime.fromisoformat(post["fecha"])
        if fecha.tzinfo is None:
            errores.append("la fecha no tiene zona horaria (ejemplo: 2026-12-26T18:00:00-05:00)")
        post["_fecha"] = fecha
    except (KeyError, ValueError):
        errores.append("fecha vacía o mal escrita")
    archivos = post.get("archivos") or []
    if not archivos:
        errores.append("no hay archivos")
    for a in archivos:
        if not (carpeta / a).exists():
            errores.append(f"falta el archivo {a}")
        elif pathlib.Path(a).suffix.lower() not in IMAGEN | VIDEO:
            errores.append(f"{a}: Instagram solo acepta JPG (imágenes) o MP4/MOV (video)")
        elif pathlib.Path(a).suffix.lower() in IMAGEN and (carpeta / a).stat().st_size > 8 * 1024 * 1024:
            errores.append(f"{a}: pesa más de 8 MB")
    tipo = post.get("tipo")
    if tipo == "carrusel" and not 2 <= len(archivos) <= 10:
        errores.append(f"un carrusel lleva de 2 a 10 archivos, este tiene {len(archivos)}")
    if tipo in ("imagen", "reel", "historia") and len(archivos) != 1:
        errores.append(f"un post tipo {tipo} lleva 1 archivo")
    if tipo == "reel" and archivos and pathlib.Path(archivos[0]).suffix.lower() not in VIDEO:
        errores.append("un reel necesita un video MP4 o MOV")
    if len(post.get("caption", "")) > 2200:
        errores.append("el caption pasa de 2.200 caracteres")
    if errores:
        raise ErrorPublicador(f"{carpeta.name}: " + "; ".join(errores))
    return post


def posts_en_cola():
    if not COLA.exists():
        return []
    return sorted(p for p in COLA.iterdir() if p.is_dir())


# ---------- publicar ----------

def contenedor_imagen(uid, token, url, extra):
    r = llamar("POST", f"{uid}/media", token, {"image_url": url, **extra})
    return r["id"]


def contenedor_video(uid, token, archivo, extra):
    r = llamar("POST", f"{uid}/media", token, {"upload_type": "resumable", **extra})
    subir_video(r["id"], r["uri"], token, archivo)
    return r["id"]


def publicar_post(carpeta, post, token):
    uid = ids_de_cuentas(token)[post["cuenta"]]
    tipo, archivos = post["tipo"], post["archivos"]
    caption = post.get("caption", "")
    marca_ia = {"is_ai_generated": "true"} if post.get("ia") else {}

    if tipo == "carrusel":
        hijos = []
        for a in archivos:
            ruta = carpeta / a
            if ruta.suffix.lower() in VIDEO:
                hijo = contenedor_video(uid, token, ruta, {"media_type": "VIDEO", "is_carousel_item": "true"})
                esperar(hijo, token, 10)
            else:
                hijo = contenedor_imagen(uid, token, url_publica(carpeta, a), {"is_carousel_item": "true"})
                esperar(hijo, token, 2)
            hijos.append(hijo)
        principal = llamar("POST", f"{uid}/media", token, {
            "media_type": "CAROUSEL", "children": ",".join(hijos), "caption": caption, **marca_ia,
        })["id"]
        esperar(principal, token, 5)
    elif tipo == "imagen":
        principal = contenedor_imagen(uid, token, url_publica(carpeta, archivos[0]), {"caption": caption, **marca_ia})
        esperar(principal, token, 2)
    elif tipo == "reel":
        principal = contenedor_video(uid, token, carpeta / archivos[0], {
            "media_type": "REELS", "caption": caption, "share_to_feed": "true", **marca_ia,
        })
        esperar(principal, token, 15)
    else:  # historia
        ruta = carpeta / archivos[0]
        if ruta.suffix.lower() in VIDEO:
            principal = contenedor_video(uid, token, ruta, {"media_type": "STORIES"})
            esperar(principal, token, 10)
        else:
            principal = contenedor_imagen(uid, token, url_publica(carpeta, archivos[0]), {"media_type": "STORIES"})
            esperar(principal, token, 2)

    media_id = llamar("POST", f"{uid}/media_publish", token, {"creation_id": principal})["id"]
    try:
        enlace = llamar("GET", media_id, token, {"fields": "permalink"}).get("permalink")
    except ErrorPublicador:
        enlace = None
    return media_id, enlace


def archivar(carpeta, post, media_id, enlace):
    """Mueve el post a publicados/ y borra las imágenes y videos (ya están en Instagram)."""
    datos = {k: v for k, v in post.items() if not k.startswith("_")}
    datos["publicado"] = {
        "cuando": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "media_id": media_id,
        "enlace": enlace,
    }
    PUBLICADOS.mkdir(exist_ok=True)
    destino = PUBLICADOS / carpeta.name
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir()
    (destino / "post.json").write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(carpeta)
    return destino


def guardar_en_git(mensaje):
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    comandos = [
        ["git", "config", "user.name", "publicador-excluva"],
        ["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"],
        ["git", "add", "-A", "."],
        ["git", "commit", "-m", mensaje],
        ["git", "pull", "--rebase", "--autostash"],
        ["git", "push"],
    ]
    for c in comandos:
        subprocess.run(c, cwd=RAIZ, check=True)


def token():
    valor = os.environ.get(SECRETO_TOKEN, "").strip()
    if not valor:
        raise ErrorPublicador(f"falta el secreto {SECRETO_TOKEN} en GitHub")
    return valor


_IDS = {}


def ids_de_cuentas(tok, detalle=None):
    """Encuentra el ID de Instagram de cada cuenta a partir del token del usuario del sistema."""
    if _IDS:
        return _IDS
    encontradas = {}

    def anotar(ig, via):
        if ig and ig.get("username") and ig.get("id"):
            encontradas.setdefault(ig["username"].lower(), ig["id"])
            if detalle is not None:
                detalle.append(f"@{ig['username']} (id {ig['id']}) vía {via}")

    intentos = [("me/accounts", {"fields": "instagram_business_account{id,username}", "limit": "100"})]
    negocio = os.environ.get("META_NEGOCIO_ID", "").strip()
    if negocio:
        intentos += [
            (f"{negocio}/instagram_business_accounts", {"fields": "id,username", "limit": "100"}),
            (f"{negocio}/owned_instagram_accounts", {"fields": "id,username", "limit": "100"}),
            (f"{negocio}/client_instagram_accounts", {"fields": "id,username", "limit": "100"}),
        ]
    for ruta, datos in intentos:
        try:
            r = llamar("GET", ruta, tok, datos)
        except ErrorPublicador as e:
            if detalle is not None:
                detalle.append(f"{ruta.split('/')[-1]}: no respondió ({str(e)[:160]})")
            continue
        for fila in r.get("data", []):
            anotar(fila.get("instagram_business_account") or fila, ruta.split("/")[-1])

    for cuenta in CUENTAS:
        fijo = os.environ.get(f"IG_ID_{cuenta.upper()}", "").strip()
        if fijo:
            encontradas[cuenta] = fijo
    faltan = [c for c in CUENTAS if c not in encontradas]
    if faltan:
        raise ErrorPublicador("el token no ve estas cuentas: " + ", ".join("@" + c for c in faltan) +
                              ". Revisa que estén asignadas al usuario del sistema en el portafolio comercial.")
    _IDS.update({c: encontradas[c] for c in CUENTAS})
    return _IDS


def publicar_vencidos():
    ahora = datetime.datetime.now(datetime.timezone.utc)
    errores = []
    for carpeta in posts_en_cola():
        try:
            post = leer_post(carpeta)
        except ErrorPublicador as e:
            errores.append(str(e))
            continue
        if post["_fecha"] > ahora:
            continue
        if ahora - post["_fecha"] > MAX_ATRASO:
            ATRASADOS.mkdir(exist_ok=True)
            shutil.move(str(carpeta), ATRASADOS / carpeta.name)
            guardar_en_git(f"Atrasado, no se publicó: {carpeta.name}")
            errores.append(f"{carpeta.name}: llevaba más de 12 horas atrasado y no lo publiqué. Lo pasé a "
                           "atrasados/. Para sacarlo, devuélvelo a cola/ con otra fecha.")
            continue
        if not os.environ.get(SECRETO_TOKEN, "").strip():
            print(f"AVISO {carpeta.name}: falta el secreto {SECRETO_TOKEN}; no se publica todavía.")
            continue
        try:
            media_id, enlace = publicar_post(carpeta, post, token())
        except ErrorPublicador as e:
            errores.append(f"{carpeta.name}: {e}")
            continue
        archivar(carpeta, post, media_id, enlace)
        print(f"PUBLICADO {carpeta.name} → {enlace or media_id}")
        guardar_en_git(f"Publicado en @{post['cuenta']}: {carpeta.name}")
    return errores


# ---------- otros modos ----------

def revisar():
    errores, ahora = [], datetime.datetime.now(datetime.timezone.utc)
    carpetas = posts_en_cola()
    if not carpetas:
        print("La cola está vacía.")
    for carpeta in carpetas:
        try:
            post = leer_post(carpeta)
            falta = post["_fecha"] - ahora
            cuando = "ya está vencido" if falta.total_seconds() <= 0 else f"sale en {falta.days} d {falta.seconds // 3600} h"
            print(f"OK  {carpeta.name} · @{post['cuenta']} · {post['tipo']} · {len(post['archivos'])} archivo(s) · {cuando}")
        except ErrorPublicador as e:
            errores.append(str(e))
    return errores


def cuentas():
    errores, detalle = [], []
    try:
        tok = token()
        ids = ids_de_cuentas(tok, detalle)
    except ErrorPublicador as e:
        for d in detalle:
            print(f"    {d}")
        return [str(e)]
    for d in detalle:
        print(f"    {d}")
    for cuenta, uid in ids.items():
        try:
            yo = llamar("GET", uid, tok, {"fields": "username"})
            cupo = llamar("GET", f"{uid}/content_publishing_limit", tok, {"fields": "quota_usage,config"})
            datos = (cupo.get("data") or [{}])[0]
            total = datos.get("config", {}).get("quota_total", "?")
            print(f"OK  @{yo.get('username')} · publicaciones en las últimas 24 h: {datos.get('quota_usage', '?')} de {total}")
        except ErrorPublicador as e:
            errores.append(f"@{cuenta}: {e}")
    return errores


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    acciones = {"--revisar": revisar, "--cuentas": cuentas, "": publicar_vencidos}
    if modo not in acciones:
        print(__doc__)
        sys.exit(2)
    errores = acciones[modo]()
    for e in errores:
        print(f"ERROR {e}", file=sys.stderr)
    sys.exit(1 if errores else 0)


if __name__ == "__main__":
    main()
