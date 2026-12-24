# Publicador de Excluva

Publica solo en Instagram los carruseles, reels e historias de **@alejandroardilaar** y **@excluvaformat**, a la hora que diga el calendario de contenido.

## Cómo funciona

1. Cada post es una carpeta dentro de `cola/`, con sus imágenes en JPG (o el video) y un `post.json` que dice la cuenta, el tipo, la fecha y el caption.
2. Cada 15 minutos GitHub corre `publicar.py`. Si a un post ya le llegó la hora, lo publica con la API oficial de Instagram.
3. Al publicarlo, la carpeta pasa a `publicados/`. Solo queda el `post.json` con el link del post; las imágenes se borran porque ya están en Instagram.
4. Si algo falla, GitHub manda un correo con el error.

Claude arma los posts con `preparar.py` y los sube a este repo. Alejo no tiene que hacer nada en el día a día.

**Por qué el repo es público:** Instagram baja las imágenes de un link público. Aquí solo hay imágenes y captions que se van a publicar de todas formas, y se borran apenas salen. Los tokens van en los secretos de GitHub, que nadie ve. El resto de Excluva sigue en su repo privado.

## Poner un post en la cola (en la Mac)

```bash
python3 preparar.py <carpeta con los PNG y caption.txt> --cuenta alejandroardilaar --fecha "2026-12-26 18:00"
python3 publicar.py --revisar
git add -A && git commit -m "Cola: …" && git push
```

- `--tipo carrusel` es el tipo por defecto. Los otros son `imagen`, `reel` e `historia`.
- La hora va en hora de Colombia.
- Para cambiar la fecha o el caption, se edita `post.json` y se hace push. Para cancelar un post, se borra su carpeta y se hace push.

## Lo que no se puede por la API

- Reels con música de la biblioteca de Instagram: solo se ponen desde la app. Por la API van con audio propio.
- Stickers de historias (encuestas, preguntas, links): solo desde la app. Por la API van historias de imagen o video sin stickers.
- Historias: solo desde cuentas **Business**, no Creator.
- La respuesta automática por palabra clave sigue siendo la automatización de Meta de cada post.
- Si un post se atrasa más de 12 horas (por ejemplo, porque GitHub estuvo caído), no se publica: pasa a `atrasados/` y llega un solo correo de error. Para sacarlo, se devuelve a `cola/` con otra fecha.

## Configuración (una sola vez)

Se usa un **usuario del sistema** del portafolio comercial de Meta. Su token no vence y sirve para las dos cuentas.

### 1. Las dos cuentas de Instagram
- Las dos tienen que ser **Business** (para poder publicar historias): en Instagram, Configuración → Tipo de cuenta y herramientas.
- Las dos tienen que estar en el portafolio comercial: business.facebook.com → **Configuración** → **Cuentas** → **Cuentas de Instagram** → **Agregar**.

### 2. La app de Meta
Ya está creada: **Publicador Excluva**, con el caso de uso "Administrar mensajes y contenido en Instagram". Se queda en modo desarrollo; no hay que publicarla ni mandarla a revisión.

### 3. El usuario del sistema
En business.facebook.com → **Configuración**:
1. **Usuarios** → **Usuarios del sistema** → **Agregar**. Nombre: `publicador`. Rol: **Administrador**.
2. Con el usuario elegido → **Asignar activos**:
   - **Apps** → Publicador Excluva → control total.
   - **Cuentas de Instagram** → las dos → control total.
3. **Generar token** → app Publicador Excluva → caducidad **Nunca** → permisos `instagram_basic`, `instagram_content_publish`, `business_management`, `pages_show_list` y `pages_read_engagement` → **Generar**. Copia el token.

### 4. El token en GitHub
En la Terminal (pega el token cuando lo pida; no se ve mientras lo pegas):

```bash
gh secret set IG_TOKEN_SISTEMA -R AlejandroArdilaExc/excluva-publicador
```

El token no se pega en ningún chat. El secreto `META_NEGOCIO_ID` (el número del portafolio) ya está puesto.

### 5. Probar
En el repo → **Actions** → **Publicar en Instagram** → **Run workflow** → modo `cuentas`. Debe mostrar las dos cuentas y su cupo de publicaciones. Cada lunes se corre solo: si el token deja de ver alguna cuenta, llega un correo.

Si el token no encuentra una cuenta, se puede fijar su ID con un secreto `IG_ID_ALEJANDROARDILAAR` o `IG_ID_EXCLUVAFORMAT`.
