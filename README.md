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

### 1. Las dos cuentas de Instagram
Las dos tienen que ser profesionales. Para poder publicar historias, **Business**: en Instagram, Configuración → Tipo de cuenta y herramientas.

### 2. La app de Meta (gratis, solo para uso propio)
1. Entra a developers.facebook.com con tu cuenta de Facebook → **Mis apps** → **Crear app**.
2. Caso de uso: **Administrar mensajes y contenido en Instagram**. Tipo: **Negocios**. Nombre: `Publicador Excluva`.
3. En la app: **Instagram** → **Configuración de la API con inicio de sesión de Instagram** → **Generar tokens de acceso** → **Agregar cuenta**.
4. Entra con @alejandroardilaar, acepta los permisos (incluido el de publicar contenido) y dale **Generar token**. Cópialo.
5. Repite con @excluvaformat. Si lo pide, primero agrega esa cuenta como **Evaluador de Instagram** en Roles de la app y acepta la invitación en Instagram: Configuración → Apps y sitios web → Invitaciones de evaluador.

La app se queda en modo desarrollo. No hay que mandarla a revisión porque solo publica en tus propias cuentas.

### 3. Los tokens en GitHub
En la Terminal, uno por cuenta. Pega el token cuando lo pida (no se ve mientras lo pegas):

```bash
gh secret set IG_TOKEN_ALEJANDROARDILAAR -R AlejandroArdilaExc/excluva-publicador
gh secret set IG_TOKEN_EXCLUVAFORMAT -R AlejandroArdilaExc/excluva-publicador
```

Los tokens no se pegan en ningún chat.

### 4. Probar
En GitHub, entra al repo → **Actions** → **Publicar en Instagram** → **Run workflow** → modo `cuentas`. Debe mostrar las dos cuentas y su cupo de publicaciones.

## Renovar el token

Los tokens duran 60 días. Cada lunes el publicador los renueva solo. Si Meta entrega uno nuevo, llega un correo de error: se genera otra vez el token en la app de Meta (paso 2.3) y se vuelve a pegar con `gh secret set` (paso 3).
