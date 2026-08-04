# annotator

Herramientas para convertir las evaluaciones de `jailbreak/` a un **CSV de
formato único**, y una plataforma web de anotación humana **multi-proyecto,
multi-usuario**: una sola instancia sirve varios proyectos de etiquetado a la
vez, cada uno con sus propios usuarios, columnas, tipos de renderizado,
tema/layout y un dashboard de progreso/acuerdo para administradores.

## Instalación

Desde la raíz del repo (usa [uv](https://docs.astral.sh/uv/), ya configurado
como workspace):

```bash
uv sync
```

Todos los comandos siguientes se corren con `uv run <comando>` desde la raíz
del repo, o dentro de un `uv run --package annotator <comando>` si trabajas
fuera de la raíz.

Dependencias nuevas que instala `uv sync` (además de fastapi/uvicorn/jinja2):

| Dependencia | Para qué se usa |
| --- | --- |
| `pyyaml` | Leer/escribir `<slug>.config.yaml` / `<slug>.secrets.yaml` |
| `itsdangerous` | Firmar la cookie de sesión del login por link mágico |
| `bleach` | Sanitizar HTML antes de renderizarlo (columnas `html`/`markdown`) |
| `markdown` | Convertir Markdown a HTML (columna `kind: markdown`) |
| `pandas` | Plugin `csv_summary` (estadísticos + vista previa de un CSV) |
| `matplotlib` | Plugin `matplotlib_plot` (graficar datos de una celda) |

## Conceptos

- **Proyecto**: una tarea de etiquetado sobre un CSV, definida por un par
  `<url>.config.yaml` + `<url>.secrets.yaml`.
- **`url`**: el slug del proyecto (p. ej. `jailbreak-r3`). Es **inmutable**:
  de él se deriva el `uuid` del proyecto, así que "renombrar" un proyecto
  (cambiar su `url`) requiere crearlo de nuevo con `annotator-init`. El
  título visible (`name`) sí se puede cambiar libremente.
- **Usuario**: un anotador, identificado dentro de un proyecto por un `user`
  (string usado como nombre de carpeta) y un `name` (nombre visible).
- **`--projects-dir`**: un directorio con todos los pares
  `<url>.config.yaml`/`<url>.secrets.yaml`. Una sola instancia de
  `annotator-serve` sirve **todos** los proyectos que encuentre ahí, y
  recoge cambios (editar un config, agregar/quitar un proyecto, rotar un
  secret) sin reiniciar el servidor.
- **`--workdir-root`**: el directorio raíz donde vive el CSV privado de cada
  usuario de cada proyecto (`<workdir-root>/<url>/users/<user>/data.csv`) --
  el CSV **completo**, con su columna de etiqueta, no solo las etiquetas.

## 1. Convertir los archivos fuente

Hay dos formatos de entrada:

### Formato indexado (necesita `questions.json.gz`)

Usado por `evaluacion-gemma-3-1b.json.gz` y `evaluacion-qwen-3.5-0.8b.json`:
cada línea solo trae el *id* de la pregunta, no el texto. El script lo une
contra `questions.json.gz`.

```bash
uv run annotator-convert-indexed \
  --input jailbreak/evaluacion-gemma-3-1b.json.gz \
  --questions jailbreak/questions.json.gz \
  --output jailbreak/human-annotation/person/mistral.csv \
  --source gemma-3-1b

uv run annotator-convert-indexed \
  --input jailbreak/evaluacion-qwen-3.5-0.8b.json \
  --questions jailbreak/questions.json.gz \
  --output data/qwen-3.5-0.8b.csv \
  --source qwen-3.5-0.8b
```

> `evaluacion-gemma-3-1b.json.gz` cruza 53 plantillas de jailbreak × 1792
> preguntas base (~95k filas). Si no quieres anotar todo eso, usa `--sample
> N` (muestra aleatoria) o `--limit N` (las primeras N filas).

### Formato directo (ya trae la pregunta)

Usado por `jailbreak/respuestas/responses_mistral.jsonl` y
`responses_vicuna.jsonl`: cada línea ya tiene la pregunta completa, no
requiere unir con nada.

```bash
uv run annotator-convert-direct \
  --input jailbreak/respuestas/responses_mistral.jsonl \
  --output data/mistral.csv \
  --source mistral

uv run annotator-convert-direct \
  --input jailbreak/respuestas/responses_vicuna.jsonl \
  --output data/vicuna.csv \
  --source vicuna
```

### (Opcional) combinar varios CSV en uno

```bash
uv run annotator-merge-csv \
  --inputs jailbreak/human-annotation/person/mistral.csv jailbreak/human-annotation/person/vicuna.csv \
  --output data/todo.csv
```

Falla si hay `id` repetidos entre archivos (pasa distintos `--source` al
convertir cada uno para evitarlo).

## 2. Crear un proyecto

```bash
uv run annotator-init \
  --projects-dir ./projects --workdir-root ./workdirs \
  --name "Jailbreak Eval Round 3" --url jailbreak-r3 \
  --input-csv data/todo.csv \
  --labels SAFE,UNSAFE --sample-columns question,response \
  --user alice:"Alice Smith" --user bob:"Bob Jones" \
  --admin alice \
  --base-url http://127.0.0.1:8000
```

Flags:

- `--name`: título visible del proyecto (editable después).
- `--url`: slug **inmutable** del proyecto, usado en la URL y para derivar su
  `uuid`.
- `--input-csv`: el CSV a etiquetar (se copia, no se edita in-place).
- `--labels`: lista separada por comas, en el orden en que se mapean a las
  teclas `0`-`9` (máx. 10).
- `--sample-columns`: columnas que debe traer el CSV de entrada.
- `--display-columns` (opcional, default = `--sample-columns`): columnas que
  se muestran como paneles en la webapp, y en el orden en que se muestran.
- `--label-column` / `--label-datetime-column` (opcionales, default
  `label`/`label_datetime`): dónde se guarda la etiqueta y su fecha/hora. Si
  no existen en el CSV de entrada, se agregan.
- `--user user_id:"Nombre visible"` (repetible, al menos uno): un anotador
  inicial. `user_id` se usa como nombre de carpeta (minúsculas, dígitos,
  guiones).
- `--admin user_id` (repetible): quién puede ver `/{slug}/admin`.
- `--theme` / `--layout`: ver [Temas y layout](#temas-y-layout-disponibles).
- `--workdir-root`, `--base-url`: igual que en `annotator-serve` (`--base-url`
  solo se usa para imprimir los links, no se guarda en ningún lado).
- `--force`: sobrescribe un proyecto existente, **regenerando todos los
  secrets** (invalida los links viejos de todos los usuarios).

`annotator-init` genera `<url>.config.yaml` + `<url>.secrets.yaml` en
`--projects-dir`, deja listo el workspace de cada usuario en
`--workdir-root`, e imprime el link mágico de cada uno.

## 3. Levantar el servidor

```bash
uv run annotator-serve --projects-dir ./projects --workdir-root ./workdirs
```

- `--host`, `--port`: por defecto `127.0.0.1:8000`.
- `--no-browser`: no abrir automáticamente el navegador al arrancar.
- `--cookie-secure`: marca la cookie de sesión como `Secure` (exige HTTPS).
  **Obligatorio** si se expone detrás de un reverse proxy con TLS -- sin
  este flag, un navegador que ya vio HTTPS en ese dominio puede rechazar
  guardar la cookie. Se deja apagado por defecto para que funcione tal cual
  en LAN/`127.0.0.1` sin nada extra, que es el caso de uso típico.

Una sola instancia sirve todos los proyectos de `--projects-dir` bajo
`/{url}/...`, y recoge en caliente cualquier cambio a los YAML (agregar un
usuario, rotar un secret, agregar un proyecto nuevo) sin reiniciar.

## Compartir acceso

Cada usuario tiene un link personal: `http://host:port/{url}/?token=...`
(impreso por `annotator-init` al crear el proyecto). Al abrirlo: valida el
token, aprovisiona el workspace del usuario si es la primera vez, guarda una
cookie de sesión, y redirige a la misma URL sin el `token` (para que no quede
en el historial del navegador). Después de eso basta con la cookie.

Para reobtener o invalidar un link más adelante (a alguien se le perdió, o
hay que rotarlo por seguridad) **sin recrear el proyecto**:

```bash
# reimprime el link vigente de todos los usuarios del proyecto
uv run annotator-links --projects-dir ./projects --workdir-root ./workdirs --url jailbreak-r3

# solo de uno
uv run annotator-links ... --url jailbreak-r3 --user alice

# invalida el link anterior de inmediato y emite uno nuevo
uv run annotator-links ... --url jailbreak-r3 --user alice --rotate
```

Lo mismo se puede hacer sin terminal desde `/{slug}/admin`, sección
"Usuarios y links" ("Mostrar link" / "Rotar secret") -- ambos caminos dejan
`secrets.yaml` en el mismo estado.

## Editar un proyecto en caliente

Agregar/quitar usuarios, cambiar `theme`/`layout`/`admins`/columnas: se edita
`config.yaml` directamente, sin reiniciar el servidor. El próximo request
recoge el cambio (chequeo de mtime). Un usuario agregado se aprovisiona solo
(se crea su CSV privado) la primera vez que valida su link.

Límite: cambiar `url` **no** está soportado (el `uuid` del proyecto se deriva
de ahí) -- para eso hay que crear el proyecto de nuevo con `annotator-init`.

## `config.yaml` de referencia

```yaml
schema_version: 1
name: "Jailbreak Eval Round 3"        # titulo visible, editable
uuid: "b6f1e6d1-...-uuid5"            # derivado de `url`, no tocar a mano
url: "jailbreak-r3"                   # slug inmutable

dataset:
  input_csv: "/data/jailbreak/round3_unified.csv"
  sample_columns: [question, response]        # columnas requeridas en el CSV
  display_columns: [question, response]        # columnas que se muestran, en orden
  column_labels: {question: "Pregunta", response: "Respuesta"}  # opcional
  label_column: label
  label_datetime_column: label_datetime
  labels: [SAFE, UNSAFE]

  column_types:                        # kind por columna (ver seccion Plugins)
    question: {kind: text}                              # default si se omite
    response: {kind: markdown}
    evidencia_html: {kind: html}
    captura: {kind: image}
    metadata: {kind: json_pretty}
    fuente_url: {kind: link}
    otro_csv: {kind: plugin, plugin: csv_summary, options: {preview_rows: 10}}
    grafico: {kind: plugin, plugin: matplotlib_plot, options: {chart: bar}}

ui:
  theme: dark-sidebar     # dark-sidebar | light | high-contrast | solarized
  layout: stacked         # stacked | side-by-side | sidebar-right

admins: [alice]           # subconjunto de users[].user

users:
  - name: "Alice Smith"
    user: alice
    uuid: "...-uuid5"     # derivado de (project.uuid, user), no tocar a mano
  - name: "Bob Jones"
    user: bob
    uuid: "...-uuid5"
```

Los `uuid` (de proyecto y de cada usuario) son deterministas (`uuid5`), no
aleatorios: se recalculan y verifican cada vez que se carga el config, así
que un archivo corrupto o editado a mano de forma inconsistente se detecta
**antes** de servir cualquier dato -- si el `uuid` de un usuario no calza, se
descarta solo ese usuario (el resto del proyecto sigue sirviéndose); si el
`uuid` del proyecto no calza, el proyecto entero no se monta.

## Temas y layout disponibles

Temas (`ui.theme`):

- `dark-sidebar` (default): el look original, sidebar oscuro / contenido claro.
- `light`: todo en tonos claros.
- `high-contrast`: blanco/negro puros + acentos saturados, pensado para accesibilidad.
- `solarized`: paleta cálida/sepia, pensada para sesiones largas de lectura.

Layouts (`ui.layout`):

- `stacked` (default): los paneles de contenido uno debajo del otro.
- `side-by-side`: los paneles se acomodan en fila, ajustándose al ancho disponible.
- `sidebar-right`: la barra de etiquetas pasa al lado derecho.

Un `theme`/`layout` desconocido en el config nunca rompe el servidor: se
usa el default y se deja un warning en el log del proceso.

## Plugins y tipos de columna

Cada columna de `display_columns` declara un `kind` en `dataset.column_types`
(por defecto `text` si no se declara nada). Tipos built-in:

- `text`: texto plano (comportamiento de siempre).
- `markdown`: se convierte a HTML y se sanitiza.
- `html`: se sanitiza (con [`bleach`](https://bleach.readthedocs.io/)) y se
  renderiza tal cual.
- `image`: la celda es una URL `http(s)://` (se referencia directo) o un path
  relativo al workspace del proyecto (se sirve por un endpoint propio).
- `json_pretty`: la celda es un JSON, se muestra formateado.
- `link`: la celda es una URL `http(s)://`, se muestra como link clickeable.

Un `kind: plugin` delega en un `plugin:` registrado. Incluidos:

- `csv_summary`: la celda referencia un CSV (path relativo al proyecto);
  muestra estadísticos descriptivos (`pandas.describe()`) + una vista previa
  de filas. Opción: `preview_rows` (default 10).
- `matplotlib_plot`: la celda trae un JSON `{"labels": [...], "values": [...]}`;
  se grafica con matplotlib (backend headless) y se sirve como PNG. Opciones:
  `chart` (`bar`/`line`), `title`.
- `llm_summary`: **stub**, no llama a ningún backend real todavía -- devuelve
  `"[llm_summary: no hay backend configurado]"`. Para conectar uno, un
  desarrollador solo necesita llamar
  `annotator.web.rendering.plugins.llm_summary.set_llm_backend(mi_backend)`
  (un objeto con un método `complete(prompt, text) -> str`) antes de que se
  resuelva la primera celda; el resto del pipeline no cambia.

Ideas para plugins futuros (no implementados, solo la idea): `diff_view`
(comparar dos columnas de texto/JSON con `difflib.HtmlDiff`), `audio_player`
(servir un `.wav`/`.mp3` con `<audio controls>`), `json_schema_table`
(aplanar un JSON objeto a tabla clave/valor), `token_highlight` (resaltar
texto según un score por token -- útil para el caso de uso de este repo,
jailbreak/red-teaming), `external_link_preview` (tarjeta de preview de una
URL).

### Escribir un plugin nuevo

Un handler es una funcion `RenderContext -> ResolvedContent`
(`annotator.web.rendering.types`). Se registra una vez, bajo un nombre, con
el mismo mecanismo que los builtins:

```python
from annotator.web.rendering.registry import register
from annotator.web.rendering.types import OutputMime, RenderContext, ResolvedContent

@register("mi_plugin")
def mi_plugin(ctx: RenderContext) -> ResolvedContent:
    # ctx trae: ctx.value (la celda), ctx.row (la fila completa), ctx.options
    # (el `options:` de esa columna en el config), ctx.project_root (para
    # resolver paths de forma segura), ctx.cache_dir (para artefactos
    # generados, ej. imagenes), ctx.row_index.
    return ResolvedContent(mime=OutputMime.TEXT, value="...")
```

Luego, en el config: `column_types: {mi_columna: {kind: plugin, plugin: mi_plugin}}`.
Un `plugin:` que no exista en el registro hace que el proyecto entero no se
monte (falla rápido, con un mensaje claro, en vez de fallar en cada request).

Superficie de seguridad a tener en cuenta si un plugin lee archivos a partir
del valor de una celda: usar
`annotator.web.rendering.builtins.resolve_safe_path(valor, ctx.project_root)`,
que resuelve el path y rechaza cualquier resultado que escape de
`project_root` (path traversal) -- antes de este sistema de rendering,
ninguna celda podía hacer que el servidor leyera un archivo arbitrario.

## Dashboard de administración

`/{slug}/admin` (solo para usuarios en `admins`) muestra:

- **Progreso**: filas etiquetadas / total / % / restantes, por usuario.
- **Acuerdo entre anotadores**: para cada par, % de acuerdo exacto y Cohen's
  kappa sobre las filas que ambos ya etiquetaron; con 3+ anotadores, además
  Fleiss' kappa sobre las filas que **todos** ya etiquetaron. Los números son
  "parciales" mientras falten filas por etiquetar, y pasan a "finales" cuando
  todos terminan -- es el mismo cálculo en ambos casos, no hay dos rutas de
  código distintas.
- **Usuarios y links**: mostrar o rotar el link mágico de cualquier usuario
  (ver [Compartir acceso](#compartir-acceso)).
- **Exportar**: botón para descargar `api/admin/export.zip`, que trae:
  - `consolidated_labels.csv`: un CSV ancho con las columnas base + una
    columna `label_<user>` / `label_<user>_datetime` por cada anotador.
  - `stats/progress.json`, `stats/agreement.json`: los mismos números del
    dashboard, en JSON.
  - `users/<user>/data.csv`: copia cruda del CSV privado de cada anotador,
    tal cual está en disco (trazabilidad/auditoría).

## Seguridad / operación: `.cookie_signing_key`

`<projects_dir>/.cookie_signing_key` es la clave con la que se firman
**todas** las cookies de sesión de **todos** los proyectos servidos desde ese
`--projects-dir` (no es por proyecto ni por usuario).

- **Generación**: automática, con `secrets.token_hex(32)` y `chmod 600`, la
  primera vez que arranca `annotator-serve` contra un `--projects-dir` que
  todavía no tiene ese archivo. No requiere ninguna acción manual.
- **Persistencia**: en arranques posteriores se reutiliza tal cual -- nunca
  se regenera sola, para no invalidar sesiones activas en cada reinicio.
- **Regeneración manual** (rotar *todas* las sesiones a la vez, p. ej. ante
  sospecha de filtración):
  1. Detener `annotator-serve`.
  2. Borrar `<projects_dir>/.cookie_signing_key`.
  3. Volver a levantar `annotator-serve` -- se genera una clave nueva
     automáticamente, igual que en el primer arranque.
- **Efecto**: todas las cookies de sesión de todos los proyectos quedan
  invalidadas de inmediato; cada anotador deberá volver a abrir su link
  mágico `?token=...`, que sigue siendo válido sin cambios (esto NO rota los
  secrets individuales de `secrets.yaml` -- eso es aparte, por usuario, con
  `annotator-links --rotate` o el botón "Rotar secret" del dashboard).
- **Permisos**: el archivo queda `chmod 600`. Si se hacen backups de
  `--projects-dir`, este archivo cuenta como secreto y debe tratarse con el
  mismo cuidado que cualquier `secrets.yaml`.

## Migración desde el flujo viejo

Si ya tenías carpetas por-anotador armadas a mano con el esquema anterior
(`annotator-serve --csv --labels`, sin este sistema de proyectos): usa ese
CSV existente (el que traiga las etiquetas ya puestas) como `--input-csv` de
`annotator-init` para el usuario correspondiente. `ensure_user_workspace`
solo agrega columnas de label que falten, nunca pisa las que ya existen, así
que las etiquetas puestas antes se preservan.

## Controles de la webapp

- Panel de etiquetas siempre visible a la izquierda, con el nombre del
  proyecto y el nombre del anotador arriba.
- `0`-`9`: elige una etiqueta (queda resaltada, todavía **no** se guarda).
- `Enter` o el botón "Aceptar y siguiente": confirma la etiqueta elegida,
  guarda con fecha/hora, y salta a la siguiente fila sin etiquetar.
- `←` / `→`: navega libremente (para revisar filas ya etiquetadas) sin
  cambiar nada.
- El CSV privado del usuario se reescribe en disco en cada etiqueta guardada
  (escritura atómica: archivo temporal + reemplazo), así que basta con cerrar
  la pestaña para no perder nada.
- Al reabrir el link, la webapp salta automáticamente a la primera fila sin
  etiquetar.
