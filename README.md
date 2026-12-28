# Publicador de Excluva

Publica los carruseles, imágenes, reels e historias de **@alejandroardilaar** y **@excluvaformat** en Instagram y, a la vez, en la **fanpage de Facebook** de cada marca, a la hora que diga el calendario de contenido.

## Cómo funciona

1. Cada post es una carpeta dentro de `cola/`, con sus imágenes en JPG (o el video) y un `post.json` que dice la cuenta, el tipo, la fecha y el caption.
2. **cron-job.org** dispara el publicador todos los días a las **12:28** y a las **17:58** (hora Colombia). `publicar.py` ve que hay un post en los próximos 10 minutos, **espera hasta su hora exacta** y lo publica con la API oficial de Instagram. De respaldo, GitHub tiene su horario de "cada 15 minutos", que en la práctica corre cada 3 a 7 horas (por eso no basta solo).
3. Justo después de Instagram, sube lo mismo a la fanpage de esa marca: el carrusel como álbum de fotos, la imagen como foto, el reel como reel de Facebook y la historia como historia de la página, con el mismo caption. Si Facebook falla, Instagram ya salió igual y llega un correo con el error de Facebook. Si el token todavía no ve la fanpage, sale solo en Instagram sin error. Un post con `"facebook": false` en su `post.json` sale solo en Instagram, y uno con `"solo": "facebook"` sale solo en la fanpage (para reponer en Facebook algo que ya salió en Instagram).
4. Al publicarlo, la carpeta pasa a `publicados/`. Solo queda el `post.json` con el link del post; las imágenes se borran porque ya están en Instagram.
5. Si algo falla, GitHub manda un correo con el error.

Claude arma los posts con `preparar.py` y los sube a este repo. Alejo no tiene que hacer nada en el día a día.

**Por qué el repo es público:** Instagram baja las imágenes de un link público. Aquí solo hay imágenes y captions que se van a publicar de todas formas, y se borran apenas salen. Los tokens van en los secretos de GitHub, que nadie ve. El resto de Excluva sigue en su repo privado.

## Poner un post en la cola (en la Mac)

```bash
python3 preparar.py <carpeta con los PNG y caption.txt> --cuenta alejandroardilaar --fecha "2026-12-26 18:00"
python3 publicar.py --revisar
git add -A && git commit -m "Cola: …" && git push
```

- `--tipo carrusel` es el tipo por defecto. Los otros son `imagen`, `reel` e `historia`.
- En un reel, `--portada-seg 2` elige el fotograma del segundo 2 como portada.
- `--angulo "08 Q5"` guarda el ángulo del banco; las métricas lo usan para agrupar.
- La hora va en hora de Colombia.
- Para cambiar la fecha o el caption, se edita `post.json` y se hace push. Para cancelar un post, se borra su carpeta y se hace push.

## Disparador puntual (cron-job.org)

El horario automático de GitHub se atrasa horas, así que la hora la pone cron-job.org (gratis):
- Dos tareas, **12:28** y **17:58** hora Colombia, que hacen `POST https://api.github.com/repos/AlejandroArdilaExc/excluva-publicador/actions/workflows/publicar.yml/dispatches` con el cuerpo `{"ref":"main","inputs":{"modo":"publicar"}}`.
- Usan un token *fine-grained* de GitHub con acceso **solo a este repo** y **solo Actions: Read and write**. No lee secretos ni puede cambiar archivos. **Vence el 27 dic 2027**: antes de esa fecha se crea otro y se pega en las dos tareas.
- Si se filtra: GitHub → Settings → Developer settings → Fine-grained tokens → borrarlo, y crear otro.
- Si se cambia la hora de publicar (otra que no sea 12:30 o 18:00), hay que agregar una tarea en cron-job.org 2 minutos antes.

## Métricas (cada lunes a las 7:37)

Cada lunes el publicador le pide a Instagram los números de los últimos 50 posts de cada cuenta: alcance, vistas, guardados, compartidos, comentarios y likes. Entran todos los posts, también los que se subieron a mano.

- Lo escribe en el repo **privado** de Excluva, en `contenido/metricas/`: un `resumen.md` para leer y un `.json` por cuenta. **Nunca en este repo**, porque es público, y en el registro de GitHub solo sale cuántos posts se midieron.
- El resumen trae tres tablas: por formato, por ángulo y post por post.
- Cada post se compara con la mediana de alcance de su misma cuenta (el alcance típico; un viral no la mueve). Con 1,5× o más, "se salió"; con 0,5× o menos, "flojo". Los posts de menos de 2 días no cuentan.
- `/domingo` lee ese resumen para decidir qué repetir.
- Para correrlo a mano: **Actions** → **Run workflow** → modo `metricas`.
- En la Mac, antes de hacer push en Excluva, `git pull`: el publicador sube ahí un commit cada lunes.

## Lo que no se puede por la API

- Reels con música de la biblioteca de Instagram: solo se ponen desde la app. Por la API van con audio propio.
- Stickers de historias (encuestas, preguntas, links): solo desde la app. Por la API van historias de imagen o video sin stickers.
- Historias: solo desde cuentas **Business**, no Creator.
- La respuesta automática por palabra clave sigue siendo la automatización de Meta de cada post.
- Si un post se atrasa más de 12 horas (por ejemplo, porque GitHub estuvo caído), no se publica: pasa a `atrasados/` y llega un solo correo de error. Para sacarlo, se devuelve a `cola/` con otra fecha.

## Configuración (una sola vez)

Cada marca vive en **su propio portafolio comercial** de Meta, con su app y su **usuario del sistema**. El token de un usuario del sistema no vence. Todo esto se hace dos veces, una por portafolio:

| Cuenta | Secreto del token | Secreto del portafolio |
|---|---|---|
| @alejandroardilaar | `IG_TOKEN_ALEJANDROARDILAAR` | `META_NEGOCIO_ID_ALEJANDROARDILAAR` |
| @excluvaformat | `IG_TOKEN_EXCLUVAFORMAT` | `META_NEGOCIO_ID_EXCLUVAFORMAT` |

### 1. La cuenta de Instagram
- Tiene que ser **Business** (para poder publicar historias): en Instagram, Configuración → Tipo de cuenta y herramientas.
- Tiene que estar en su portafolio: business.facebook.com → **Configuración** → **Cuentas** → **Cuentas de Instagram** → **Agregar**.

### 2. La app de Meta del portafolio
En developers.facebook.com → **Crear app** → caso de uso **Administrar mensajes y contenido en Instagram** → portafolio de esa marca. Se queda en modo desarrollo; no hay que publicarla ni mandarla a revisión.

### 3. El usuario del sistema
En business.facebook.com → **Configuración** (del portafolio de esa marca):
1. **Usuarios** → **Usuarios del sistema** → **Agregar**. Nombre: `publicador`. Rol: **Administrador**.
2. Con el usuario elegido → **Asignar activos**:
   - **Apps** → la app de ese portafolio → control total.
   - **Cuentas de Instagram** → la cuenta de la marca → control total.
   - **Páginas** → la fanpage de la marca → **Crear contenido** (o control total). Es para publicar también en Facebook.
3. **Generar token** → la app → caducidad **Nunca** → permisos `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `business_management`, `pages_show_list`, `pages_read_engagement` y `pages_manage_posts` → **Generar**. Copia el token.
   - `pages_manage_posts` es para Facebook. Un token generado antes sin ese permiso sigue publicando en Instagram, pero no en la fanpage: se genera uno nuevo con el permiso y se vuelve a guardar en GitHub (paso 4).
   - `instagram_manage_insights` es para las métricas. Si un token se generó sin ese permiso, se genera uno nuevo con el permiso marcado y se vuelve a guardar en GitHub (paso 4).

### 4. El token en GitHub
En la Terminal, con el secreto de esa cuenta (pega el token cuando lo pida; no se ve mientras lo pegas):

```bash
gh secret set IG_TOKEN_ALEJANDROARDILAAR -R AlejandroArdilaExc/excluva-publicador
gh secret set IG_TOKEN_EXCLUVAFORMAT -R AlejandroArdilaExc/excluva-publicador
```

El token no se pega en ningún chat. El número de cada portafolio (`META_NEGOCIO_ID_…`) no es secreto: sale en la URL como `business_id=` y lo puede poner Claude.

### 5. La llave del repo privado (para las métricas)
Una sola vez, para las dos cuentas. En github.com → foto de perfil → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**:
- Nombre: `publicador-metricas`. Vencimiento: el más largo que deje (anótalo en el calendario para renovarlo).
- **Repository access** → **Only select repositories** → `AlejandroArdilaExc/Excluva`.
- **Permissions** → **Contents** → **Read and write**. Nada más.
- **Generate token**, cópialo y guárdalo:

```bash
gh secret set EXCLUVA_REPO_TOKEN -R AlejandroArdilaExc/excluva-publicador
```

### 6. Probar
En el repo → **Actions** → **Publicar en Instagram y Facebook** → **Run workflow** → modo `cuentas`. Debe mostrar las dos cuentas, su cupo de publicaciones, si el token puede leer estadísticas y si ve la fanpage de Facebook ("lista para publicar"). Cada lunes se corre solo: si un token deja de ver su cuenta, llega un correo.

Si un token no encuentra su cuenta, se puede fijar el ID con un secreto `IG_ID_ALEJANDROARDILAAR` o `IG_ID_EXCLUVAFORMAT`. Igual con la fanpage: `FB_PAGE_ID_ALEJANDROARDILAAR` o `FB_PAGE_ID_EXCLUVAFORMAT` (el ID sale en la página → Información → Transparencia de la página).
