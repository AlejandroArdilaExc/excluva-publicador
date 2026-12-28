#!/usr/bin/env python3
"""Publicador de Excluva: publica en Instagram (y en la fanpage de Facebook de cada marca) lo que ya está vencido en cola/.

Lo dispara cron-job.org a las 12:28 y a las 17:58 hora Colombia (espera la hora exacta), y de respaldo
el horario de GitHub Actions cada 15 minutos (que en la práctica se atrasa horas). Solo usa la librería estándar.

Cada cuenta de Instagram vive en su propio portafolio comercial de Meta y tiene su token
de usuario del sistema (no vence):
  IG_TOKEN_ALEJANDROARDILAAR + META_NEGOCIO_ID_ALEJANDROARDILAAR
  IG_TOKEN_EXCLUVAFORMAT     + META_NEGOCIO_ID_EXCLUVAFORMAT

Facebook: el mismo token publica en la fanpage conectada a cada Instagram, si el usuario del sistema
tiene la página asignada y los permisos pages_manage_posts y pages_read_engagement. Si el token no ve
la página, Facebook se omite sin error. FB_PAGE_ID_<CUENTA> fija la página a mano (opcional).
Un post con "facebook": false en su post.json sale solo en Instagram.

Modos:
  python3 publicar.py              publica lo vencido
  python3 publicar.py --revisar    revisa la cola sin publicar ni usar el token
  python3 publicar.py --cuentas    prueba el token: encuentra las dos cuentas y su cupo
  python3 publicar.py --metricas   mide los últimos posts y escribe el resumen en el repo privado (METRICAS_DIR)
"""
import datetime
import json
import os
import pathlib
import shutil
import statistics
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


def secreto_token(cuenta):
    return f"IG_TOKEN_{cuenta.upper()}"
TIPOS = {"carrusel", "imagen", "reel", "historia"}
IMAGEN = {".jpg", ".jpeg"}
VIDEO = {".mp4", ".mov"}
MAX_ATRASO = datetime.timedelta(hours=12)  # más tarde que esto, no se publica: se avisa
ESPERA_MAX = datetime.timedelta(minutes=10)  # si un post sale en menos de esto, se espera su hora exacta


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
    try:
        subir_video(r["id"], r["uri"], token, archivo)
        return r["id"]
    except ErrorPublicador as e:
        # Plan B: un contenedor nuevo con el link público del video. El primero nunca se publica.
        print(f"AVISO {archivo.parent.name}: {e}. Pruebo con el link público.", flush=True)
        return llamar("POST", f"{uid}/media", token,
                      {"video_url": url_publica(archivo.parent, archivo.name), **extra})["id"]


def publicar_post(carpeta, post, token):
    uid = id_de_cuenta(post["cuenta"], token)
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
        portada = {"thumb_offset": str(int(post["portada_ms"]))} if post.get("portada_ms") is not None else {}
        principal = contenedor_video(uid, token, carpeta / archivos[0], {
            "media_type": "REELS", "caption": caption, "share_to_feed": "true", **portada, **marca_ia,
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


# ---------- Facebook (fanpage de cada marca) ----------

_PAGINAS = {}


def pagina_de(cuenta, uid, tok, detalle=None):
    """Encuentra la fanpage conectada a la cuenta de Instagram. Devuelve (id, token de página, nombre) o None."""
    if cuenta in _PAGINAS:
        return _PAGINAS[cuenta]
    fija = os.environ.get(f"FB_PAGE_ID_{cuenta.upper()}", "").strip()
    encontrada = None
    try:
        filas = llamar("GET", "me/accounts", tok, {"fields": "id,name,access_token,instagram_business_account{id}",
                                                    "limit": "100"}).get("data", [])
    except ErrorPublicador as e:
        filas = []
        if detalle is not None:
            detalle.append(f"me/accounts: no respondió ({str(e)[:160]})")
    for f in filas:
        ig = (f.get("instagram_business_account") or {}).get("id")
        if f.get("id") == fija or (not fija and ig == uid):
            encontrada = (f["id"], f.get("access_token"), f.get("name", ""))
            break
    if not encontrada:
        negocio = os.environ.get(f"META_NEGOCIO_ID_{cuenta.upper()}", "").strip()
        for borde in ("owned_pages", "client_pages") if negocio else ():
            try:
                filas = llamar("GET", f"{negocio}/{borde}", tok, {"fields": "id,name,instagram_business_account{id}",
                                                                  "limit": "100"}).get("data", [])
            except ErrorPublicador as e:
                if detalle is not None:
                    detalle.append(f"{borde}: no respondió ({str(e)[:160]})")
                continue
            for f in filas:
                ig = (f.get("instagram_business_account") or {}).get("id")
                if f.get("id") == fija or (not fija and ig == uid):
                    encontrada = (f["id"], None, f.get("name", ""))
                    break
            if encontrada:
                break
    if encontrada and not encontrada[1]:
        try:
            ptok = llamar("GET", encontrada[0], tok, {"fields": "access_token"}).get("access_token")
        except ErrorPublicador:
            ptok = None
        encontrada = (encontrada[0], ptok or tok, encontrada[2])
    _PAGINAS[cuenta] = encontrada
    return encontrada


def enlace_fb(objeto, ptok):
    try:
        return llamar("GET", objeto, ptok, {"fields": "permalink_url"}).get("permalink_url")
    except ErrorPublicador:
        return None


def video_fb(pid, ptok, borde, archivo, final):
    """Sube un video a la página (reel o historia) por subida directa y lo publica."""
    inicio = llamar("POST", f"{pid}/{borde}", ptok, {"upload_phase": "start"})
    subir_video(None, inicio["upload_url"], ptok, archivo)
    llamar("POST", f"{pid}/{borde}", ptok, {"upload_phase": "finish", "video_id": inicio["video_id"], **final})
    return inicio["video_id"]


def publicar_en_facebook(carpeta, post, pid, ptok):
    """Publica el mismo post en la fanpage. Devuelve (id, enlace)."""
    tipo, archivos, caption = post["tipo"], post["archivos"], post.get("caption", "")
    if tipo == "carrusel":
        if any((carpeta / a).suffix.lower() in VIDEO for a in archivos):
            raise ErrorPublicador("un carrusel con video no se puede armar como álbum en Facebook")
        fotos = [llamar("POST", f"{pid}/photos", ptok, {"url": url_publica(carpeta, a), "published": "false"})["id"]
                 for a in archivos]
        datos = {"message": caption}
        for i, f in enumerate(fotos):
            datos[f"attached_media[{i}]"] = json.dumps({"media_fbid": f})
        fid = llamar("POST", f"{pid}/feed", ptok, datos)["id"]
        return fid, enlace_fb(fid, ptok)
    if tipo == "imagen":
        r = llamar("POST", f"{pid}/photos", ptok, {"url": url_publica(carpeta, archivos[0]), "message": caption})
        fid = r.get("post_id") or r["id"]
        return fid, enlace_fb(fid, ptok)
    if tipo == "reel":
        vid = video_fb(pid, ptok, "video_reels", carpeta / archivos[0],
                       {"video_state": "PUBLISHED", "description": caption})
        return vid, f"https://www.facebook.com/reel/{vid}"
    ruta = carpeta / archivos[0]  # historia
    if ruta.suffix.lower() in VIDEO:
        return video_fb(pid, ptok, "video_stories", ruta, {}), None
    foto = llamar("POST", f"{pid}/photos", ptok, {"url": url_publica(carpeta, archivos[0]), "published": "false"})["id"]
    r = llamar("POST", f"{pid}/photo_stories", ptok, {"photo_id": foto})
    return r.get("post_id") or foto, None


def permiso_de_publicar_en_paginas(tok):
    """True si el token tiene pages_manage_posts (o si no se puede saber: entonces se intenta)."""
    try:
        permisos = {p["permission"] for p in llamar("GET", "me/permissions", tok).get("data", [])
                    if p.get("status") == "granted"}
    except ErrorPublicador:
        return True
    return not permisos or "pages_manage_posts" in permisos


def facebook_de(carpeta, post, tok):
    """Intenta publicar en Facebook. Devuelve un dict para post.json, o None si no aplica."""
    if post.get("facebook") is False:
        return None
    uid = id_de_cuenta(post["cuenta"], tok)
    pagina = pagina_de(post["cuenta"], uid, tok)
    if not pagina:
        print(f"AVISO {carpeta.name}: el token no ve la fanpage de @{post['cuenta']}; sale solo en Instagram.")
        return None
    pid, ptok, nombre = pagina
    if not permiso_de_publicar_en_paginas(tok):
        print(f"AVISO {carpeta.name}: al token de @{post['cuenta']} le falta pages_manage_posts; sale solo en Instagram.")
        return None
    try:
        fid, enlace = publicar_en_facebook(carpeta, post, pid, ptok)
        return {"pagina": nombre, "id": fid, "enlace": enlace}
    except ErrorPublicador as e:
        return {"pagina": nombre, "error": str(e)[:500]}


def archivar(carpeta, post, media_id, enlace, facebook=None):
    """Mueve el post a publicados/ y borra las imágenes y videos (ya están en Instagram)."""
    datos = {k: v for k, v in post.items() if not k.startswith("_")}
    datos["publicado"] = {
        "cuando": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "media_id": media_id,
        "enlace": enlace,
    }
    if facebook:
        datos["publicado"]["facebook"] = facebook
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


def token_de(cuenta):
    valor = os.environ.get(secreto_token(cuenta), "").strip()
    if not valor:
        raise ErrorPublicador(f"falta el secreto {secreto_token(cuenta)} en GitHub")
    return valor


_IDS = {}


def id_de_cuenta(cuenta, tok, detalle=None):
    """Encuentra el ID de Instagram de la cuenta con el token del usuario del sistema de su portafolio."""
    if cuenta in _IDS:
        return _IDS[cuenta]
    fijo = os.environ.get(f"IG_ID_{cuenta.upper()}", "").strip()
    if fijo:
        _IDS[cuenta] = fijo
        return fijo
    intentos = [("me/accounts", {"fields": "instagram_business_account{id,username}", "limit": "100"})]
    negocio = os.environ.get(f"META_NEGOCIO_ID_{cuenta.upper()}", "").strip()
    if negocio:
        for borde in ("instagram_business_accounts", "owned_instagram_accounts", "client_instagram_accounts"):
            intentos.append((f"{negocio}/{borde}", {"fields": "id,username", "limit": "100"}))
    for ruta, datos in intentos:
        try:
            r = llamar("GET", ruta, tok, datos)
        except ErrorPublicador as e:
            if detalle is not None:
                detalle.append(f"{ruta.split('/')[-1]}: no respondió ({str(e)[:160]})")
            continue
        for fila in r.get("data", []):
            ig = fila.get("instagram_business_account") or fila
            if ig.get("username") and ig.get("id"):
                if detalle is not None:
                    detalle.append(f"@{ig['username']} (id {ig['id']}) vía {ruta.split('/')[-1]}")
                if ig["username"].lower() == cuenta:
                    _IDS[cuenta] = ig["id"]
                    return ig["id"]
    raise ErrorPublicador(f"el token no ve @{cuenta}. Revisa que esa cuenta esté asignada al usuario del "
                          "sistema de su portafolio comercial.")


def esperar_hora_exacta():
    """Si un post sale en los próximos ESPERA_MAX, espera hasta su hora para publicarlo en punto.

    cron-job.org dispara el publicador un par de minutos antes de cada horario (12:28 y 17:58
    hora Colombia), porque el horario automático de GitHub se atrasa horas."""
    ahora = datetime.datetime.now(datetime.timezone.utc)
    proximas = []
    for carpeta in posts_en_cola():
        try:
            fecha = leer_post(carpeta)["_fecha"]
        except ErrorPublicador:
            continue
        if ahora < fecha <= ahora + ESPERA_MAX:
            proximas.append(fecha)
    if proximas:
        hasta = max(proximas)
        segundos = (hasta - ahora).total_seconds() + 5
        print(f"Espero {segundos:.0f} s para publicar a la hora exacta "
              f"({hasta.astimezone(COLOMBIA):%H:%M} hora Colombia).", flush=True)
        time.sleep(segundos)


def publicar_vencidos():
    esperar_hora_exacta()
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
        if not os.environ.get(secreto_token(post["cuenta"]), "").strip():
            print(f"AVISO {carpeta.name}: falta el secreto {secreto_token(post['cuenta'])}; no se publica todavía.")
            continue
        tok = token_de(post["cuenta"])
        if post.get("solo") == "facebook":
            # Post que ya salió en Instagram y falta en la fanpage: va solo a Facebook.
            try:
                facebook = facebook_de(carpeta, post, tok)
            except Exception as e:  # noqa: BLE001
                facebook = {"error": f"{type(e).__name__}: {str(e)[:480]}"}
            archivar(carpeta, post, None, None, facebook or {"error": "el token no ve la fanpage"})
            guardar_en_git(f"Publicado solo en Facebook: {carpeta.name}")
            if not facebook or facebook.get("error"):
                errores.append(f"{carpeta.name}: no salió en Facebook: {(facebook or {}).get('error', 'el token no ve la fanpage')}")
            else:
                print(f"PUBLICADO en Facebook {carpeta.name} → {facebook.get('enlace') or facebook['id']}")
            continue
        try:
            media_id, enlace = publicar_post(carpeta, post, tok)
        except ErrorPublicador as e:
            errores.append(f"{carpeta.name}: {e}")
            continue
        # Facebook va después de Instagram y antes de archivar (las imágenes se borran al archivar).
        # Si falla, Instagram ya salió igual: solo se avisa por correo.
        # Cualquier error de Facebook se atrapa: si se escapara, el post no se archivaría y saldría dos veces en Instagram.
        try:
            facebook = facebook_de(carpeta, post, tok)
        except Exception as e:  # noqa: BLE001
            facebook = {"error": f"{type(e).__name__}: {str(e)[:480]}"}
        archivar(carpeta, post, media_id, enlace, facebook)
        print(f"PUBLICADO {carpeta.name} → {enlace or media_id}")
        if facebook and facebook.get("error"):
            errores.append(f"{carpeta.name}: salió en Instagram, pero Facebook falló: {facebook['error']}")
        elif facebook:
            print(f"    Facebook ({facebook['pagina']}) → {facebook.get('enlace') or facebook['id']}")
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


def permiso_de_estadisticas(uid, tok):
    try:
        ultimo = (llamar("GET", f"{uid}/media", tok, {"fields": "id", "limit": "1"}).get("data") or [])
        if not ultimo:
            return "sin posts para probar"
        llamar("GET", f"{ultimo[0]['id']}/insights", tok, {"metric": "reach"})
        return "sí"
    except ErrorPublicador as e:
        if sin_permiso(str(e)):
            return "NO: falta el permiso instagram_manage_insights (ver README)"
        return f"no se pudo probar ({str(e)[:120]})"


def estado_facebook(cuenta, uid, tok):
    detalle = []
    pagina = pagina_de(cuenta, uid, tok, detalle)
    if not pagina:
        return ("NO ve la fanpage: asígnala al usuario del sistema y genera el token con pages_manage_posts "
                "y pages_read_engagement (ver README)" + (f" · {'; '.join(detalle)}" if detalle else ""))
    try:
        permisos = {p["permission"] for p in llamar("GET", "me/permissions", tok).get("data", [])
                    if p.get("status") == "granted"}
    except ErrorPublicador:
        permisos = set()
    faltan = [p for p in ("pages_manage_posts", "pages_read_engagement") if permisos and p not in permisos]
    estado = "lista para publicar" if not faltan else f"faltan permisos: {', '.join(faltan)}"
    return f"{pagina[2]} (id {pagina[0]}) · {estado}"


def cuentas():
    errores = []
    for cuenta in CUENTAS:
        detalle = []
        try:
            tok = token_de(cuenta)
            uid = id_de_cuenta(cuenta, tok, detalle)
            cupo = llamar("GET", f"{uid}/content_publishing_limit", tok, {"fields": "quota_usage,config"})
            datos = (cupo.get("data") or [{}])[0]
            total = datos.get("config", {}).get("quota_total", "?")
            print(f"OK  @{cuenta} (id {uid}) · publicaciones en las últimas 24 h: {datos.get('quota_usage', '?')} de {total}")
            print(f"    estadísticas (para --metricas): {permiso_de_estadisticas(uid, tok)}")
            print(f"    Facebook: {estado_facebook(cuenta, uid, tok)}")
        except ErrorPublicador as e:
            for d in detalle:
                print(f"    {d}")
            errores.append(f"@{cuenta}: {e}")
    return errores


# ---------- métricas ----------
#
# Las métricas NO se guardan en este repo, porque es público. Van al repo privado de Excluva
# (carpeta que dice METRICAS_DIR), que GitHub baja con el secreto EXCLUVA_REPO_TOKEN.
# En el registro de GitHub solo se imprime cuántos posts se midieron, nunca los números.

METRICAS_FEED = ["reach", "views", "saved", "shares", "likes", "comments", "total_interactions",
                 "follows", "profile_visits"]
METRICAS_REEL = ["reach", "views", "saved", "shares", "likes", "comments", "total_interactions",
                 "ig_reels_avg_watch_time"]
POSTS_POR_CUENTA = 50
DIAS_MINIMOS = 2          # un post más nuevo que esto todavía está juntando alcance: no entra a la mediana
SE_SALIO, FLOJO = 1.5, 0.5  # alcance contra la mediana de la misma cuenta (un viral no la mueve)
COLOMBIA = datetime.timezone(datetime.timedelta(hours=-5))
FORMATOS = {"CAROUSEL_ALBUM": "Carrusel", "IMAGE": "Imagen", "VIDEO": "Video"}


class SinPermiso(ErrorPublicador):
    pass


def valor_metrica(fila):
    if isinstance(fila.get("total_value"), dict):
        return fila["total_value"].get("value")
    valores = fila.get("values") or []
    return valores[0].get("value") if valores else None


def sin_permiso(texto):
    return "(#10)" in texto or "(#200)" in texto


def insights_de(media_id, metricas, tok):
    """Pide todas las métricas juntas; si Instagram rechaza alguna para ese tipo de post, las pide de a una."""
    try:
        r = llamar("GET", f"{media_id}/insights", tok, {"metric": ",".join(metricas)})
        return {f["name"]: valor_metrica(f) for f in r.get("data", [])}
    except ErrorPublicador as e:
        if sin_permiso(str(e)):
            raise SinPermiso("el token no tiene permiso para leer estadísticas. En el portafolio, al usuario "
                             "del sistema hay que darle el permiso instagram_manage_insights y generar un "
                             "token nuevo (pasos en el README).") from None
    datos = {}
    for m in metricas:
        try:
            r = llamar("GET", f"{media_id}/insights", tok, {"metric": m})
            for f in r.get("data", []):
                datos[f["name"]] = valor_metrica(f)
        except ErrorPublicador:
            continue
    return datos


def datos_del_publicador():
    """Lo que el publicador sabe de cada post que sacó él (ángulo, nombre), por media_id."""
    datos = {}
    if PUBLICADOS.exists():
        for archivo in PUBLICADOS.glob("*/post.json"):
            try:
                post = json.loads(archivo.read_text(encoding="utf-8"))
            except ValueError:
                continue
            media_id = (post.get("publicado") or {}).get("media_id")
            if media_id:
                datos[str(media_id)] = {"angulo": post.get("angulo"), "nombre": archivo.parent.name}
    return datos


def medir_cuenta(cuenta, del_publicador):
    tok = token_de(cuenta)
    uid = id_de_cuenta(cuenta, tok)
    perfil = llamar("GET", uid, tok, {"fields": "username,followers_count,media_count"})
    lista = llamar("GET", f"{uid}/media", tok, {
        "fields": "id,caption,media_type,media_product_type,timestamp,permalink,like_count,comments_count",
        "limit": str(POSTS_POR_CUENTA),
    })
    ahora = datetime.datetime.now(datetime.timezone.utc)
    posts = []
    for m in lista.get("data", []):
        es_reel = m.get("media_product_type") == "REELS"
        try:
            numeros = insights_de(m["id"], METRICAS_REEL if es_reel else METRICAS_FEED, tok)
        except SinPermiso:
            raise
        except ErrorPublicador:
            numeros = {}
        numeros.setdefault("likes", m.get("like_count"))
        numeros.setdefault("comments", m.get("comments_count"))
        fecha = datetime.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        lineas = [l.strip() for l in (m.get("caption") or "").splitlines() if l.strip()]
        extra = del_publicador.get(str(m["id"]), {})
        posts.append({
            "media_id": m["id"],
            "fecha": fecha.astimezone(COLOMBIA).isoformat(timespec="minutes"),
            "dias": round((ahora - fecha).total_seconds() / 86400, 1),
            "formato": "Reel" if es_reel else FORMATOS.get(m.get("media_type"), m.get("media_type")),
            "gancho": (lineas[0] if lineas else "")[:80],
            "enlace": m.get("permalink"),
            "angulo": extra.get("angulo"),
            "numeros": numeros,
        })
    maduros = [p["numeros"].get("reach") for p in posts
               if p["dias"] >= DIAS_MINIMOS and isinstance(p["numeros"].get("reach"), (int, float))]
    mediana = statistics.median(maduros) if maduros else None
    for p in posts:
        alcance = p["numeros"].get("reach")
        p["vs_mediana"] = (round(alcance / mediana, 2)
                           if mediana and isinstance(alcance, (int, float)) and p["dias"] >= DIAS_MINIMOS else None)
    return {"cuenta": cuenta, "seguidores": perfil.get("followers_count"), "posts_totales": perfil.get("media_count"),
            "alcance_mediana": round(mediana) if mediana else None, "posts": posts}


def _n(v):
    return f"{v:,.0f}".replace(",", ".") if isinstance(v, (int, float)) else "—"


def _mediana(valores):
    valores = [v for v in valores if isinstance(v, (int, float))]
    return statistics.median(valores) if valores else None


def _celda(texto):
    return (texto or "—").replace("|", "/")


def tabla_por_grupo(posts, clave, titulo):
    grupos = {}
    for p in posts:
        if p["dias"] >= DIAS_MINIMOS and p.get(clave):
            grupos.setdefault(p[clave], []).append(p)
    if not grupos:
        return []
    filas = [f"### {titulo}", "",
             f"| {titulo.split()[-1].capitalize()} | Posts | Alcance típico | Guardados típicos | Compartidos típicos | Comentarios típicos |",
             "|---|---|---|---|---|---|"]
    orden = sorted(grupos.items(), key=lambda kv: -(_mediana([p["numeros"].get("reach") for p in kv[1]]) or 0))
    for nombre, grupo in orden:
        med = lambda k: _n(_mediana([p["numeros"].get(k) for p in grupo]))
        filas.append(f"| {_celda(nombre)} | {len(grupo)} | {med('reach')} | {med('saved')} | {med('shares')} | {med('comments')} |")
    return filas + [""]


def resumen_md(resultados, generado):
    lineas = [
        "# Métricas de Instagram",
        "",
        f"Actualizado: {generado.astimezone(COLOMBIA):%Y-%m-%d %H:%M} (hora de Colombia). Lo escribe el publicador "
        "cada lunes a las 7:37; no se edita a mano.",
        "",
        f"- **vs mediana** compara el alcance del post con la mediana de la misma cuenta (el alcance típico; un viral no la mueve). {str(SE_SALIO).replace('.', ',')}× "
        f"o más = se salió; {str(FLOJO).replace('.', ',')}× o menos = flojo.",
        f"- Los posts de menos de {DIAS_MINIMOS} días salen en la lista pero no cuentan para la mediana ni para las señales.",
        "- En las tablas por formato y por ángulo, \"típico\" es la mediana: lo normal de ese grupo, sin que un viral lo infle.",
        "- **Ángulo** solo aparece en los posts que salieron por el publicador con `--angulo`.",
        "",
    ]
    for r in resultados:
        if r.get("error"):
            lineas += [f"## @{r['cuenta']}", "", f"No se pudo medir: {r['error']}", ""]
            continue
        lineas += [f"## @{r['cuenta']} · {_n(r['seguidores'])} seguidores · alcance típico (mediana) {_n(r['alcance_mediana'])}", ""]
        lineas += tabla_por_grupo(r["posts"], "formato", "Por formato")
        lineas += tabla_por_grupo(r["posts"], "angulo", "Por ángulo")
        lineas += ["### Post por post (del más nuevo al más viejo)", "",
                   "| Fecha | Formato | Gancho | Alcance | vs mediana | Señal | Vistas | Guard. | Comp. | Coment. | Likes | Ángulo |",
                   "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for p in r["posts"]:
            n, vs = p["numeros"], p["vs_mediana"]
            if vs is None:
                senal = "muy nuevo" if p["dias"] < DIAS_MINIMOS else "—"
            else:
                senal = "se salió" if vs >= SE_SALIO else "flojo" if vs <= FLOJO else ""
            vs_txt = f"{vs:.1f}×".replace(".", ",") if vs is not None else "—"
            gancho = _celda(p["gancho"])
            if p.get("enlace"):
                gancho = f"[{gancho}]({p['enlace']})"
            lineas.append(f"| {p['fecha'][:10]} | {p['formato']} | {gancho} | {_n(n.get('reach'))} | {vs_txt} | {senal} | "
                          f"{_n(n.get('views'))} | {_n(n.get('saved'))} | {_n(n.get('shares'))} | {_n(n.get('comments'))} | "
                          f"{_n(n.get('likes'))} | {_celda(p.get('angulo'))} |")
        lineas.append("")
    return "\n".join(lineas)


def guardar_en_repo_privado(salida, mensaje):
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    hay_cambios = subprocess.run(["git", "status", "--porcelain", "."], cwd=salida,
                                 capture_output=True, text=True, check=True).stdout.strip()
    if not hay_cambios:
        print("Las métricas no cambiaron; no hay nada que guardar.")
        return
    for c in (["git", "config", "user.name", "publicador-excluva"],
              ["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"],
              ["git", "add", "-A", "."],
              ["git", "commit", "-q", "-m", mensaje],
              ["git", "pull", "-q", "--rebase", "--autostash"],
              ["git", "push", "-q"]):
        subprocess.run(c, cwd=salida, check=True)


def raiz_git(carpeta):
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=carpeta, capture_output=True, text=True)
    return pathlib.Path(r.stdout.strip()).resolve() if r.returncode == 0 else None


def metricas():
    destino = os.environ.get("METRICAS_DIR", "").strip()
    if not destino:
        return ["falta METRICAS_DIR (la carpeta del repo privado donde van las métricas)."]
    salida = pathlib.Path(destino).resolve()
    repo_privado = salida
    while not repo_privado.exists() and repo_privado != repo_privado.parent:
        repo_privado = repo_privado.parent
    raiz = raiz_git(repo_privado)
    if raiz is None or raiz == raiz_git(RAIZ):
        return ["no está el repo privado de Excluva. Revisa el secreto EXCLUVA_REPO_TOKEN en GitHub. "
                "Las métricas nunca se guardan en este repo porque es público."]
    del_publicador = datos_del_publicador()
    generado = datetime.datetime.now(datetime.timezone.utc)
    resultados, errores = [], []
    for cuenta in CUENTAS:
        if not os.environ.get(secreto_token(cuenta), "").strip():
            print(f"AVISO @{cuenta}: falta el secreto {secreto_token(cuenta)}; no se mide.")
            continue
        try:
            r = medir_cuenta(cuenta, del_publicador)
            print(f"OK  @{cuenta}: {len(r['posts'])} posts medidos")
        except ErrorPublicador as e:
            errores.append(f"@{cuenta}: {e}")
            r = {"cuenta": cuenta, "error": str(e)}
        resultados.append(r)
    if not resultados:
        return errores or ["no hay ninguna cuenta con token."]
    salida.mkdir(parents=True, exist_ok=True)
    for r in resultados:
        if not r.get("error"):
            datos = {"generado": generado.isoformat(timespec="seconds"), **r}
            (salida / f"{r['cuenta']}.json").write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n",
                                                        encoding="utf-8")
    (salida / "resumen.md").write_text(resumen_md(resultados, generado) + "\n", encoding="utf-8")
    guardar_en_repo_privado(salida, f"Métricas de Instagram del {generado.astimezone(COLOMBIA):%Y-%m-%d}")
    return errores


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    acciones = {"--revisar": revisar, "--cuentas": cuentas, "--metricas": metricas, "": publicar_vencidos}
    if modo not in acciones:
        print(__doc__)
        sys.exit(2)
    errores = acciones[modo]()
    for e in errores:
        print(f"ERROR {e}", file=sys.stderr)
    sys.exit(1 if errores else 0)


if __name__ == "__main__":
    main()
