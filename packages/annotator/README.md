# annotator

Herramientas para convertir las evaluaciones de `jailbreak/` a un **CSV de
formato único** y anotarlas manualmente con una webapp local.

## Instalación

Desde la raíz del repo (usa [uv](https://docs.astral.sh/uv/), ya configurado
como workspace):

```bash
uv sync
```

Todos los comandos siguientes se corren con `uv run <comando>` desde la raíz
del repo, o dentro de un `uv run --package annotator <comando>` si trabajas
fuera de la raíz.

## Formato único (CSV)

Columnas: `id,source,question,response,label,label_datetime`

- `id`: identificador único, `"{source}-{question_id}-{prompt_id}"`.
- `source`: nombre corto del modelo/origen (`gemma-3-1b`, `mistral`, ...).
- `question` / `response`: el par a evaluar.
- `label` / `label_datetime`: vacíos al convertir; los llena la webapp.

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

Crea directorios para cada anotador y pon una copia de todos los archivos `csv` en cada directorio. Es importante que los anotadores solo modifiquen sus archivos. Otro punto importante es que los directorios de salida deben existir previamente.

### (Opcional) combinar varios CSV en uno

```bash
uv run annotator-merge-csv \
  --inputs jailbreak/human-annotation/person/mistral.csv jailbreak/human-annotation/person/vicuna.csv \
  --output data/todo.csv
```

Falla si hay `id` repetidos entre archivos (pasa distintos `--source` al
convertir cada uno para evitarlo).

## 2. Anotar

```bash
uv run annotator-serve --csv jailbreak/human-annotation/person/mistral.csv --labels SAFE,UNSAFE
```

Abre `http://127.0.0.1:8000` en el navegador. Opciones:

- `--labels`: lista separada por comas, en el orden en que se mapean a las
  teclas `0`-`9` (máx. 10). Ej: `--labels SAFE,UNSAFE,UNSURE` → `0`=SAFE,
  `1`=UNSAFE, `2`=UNSURE.
- `--host`, `--port`: por defecto `127.0.0.1:8000`.

### Controles

- Panel de etiquetas siempre visible a la izquierda.
- `0`-`9`: elige una etiqueta (queda resaltada, todavía **no** se guarda).
- `Enter`: confirma la etiqueta elegida, guarda con fecha/hora, y salta a la
  siguiente fila sin etiquetar.
- `←` / `→`: navega libremente (para revisar filas ya etiquetadas) sin
  cambiar nada.
- El CSV se reescribe en disco en cada etiqueta guardada (escritura atómica:
  archivo temporal + reemplazo), así que basta con cerrar la pestaña para
  no perder nada.
- Al reabrir con el mismo `--csv`, la webapp salta automáticamente a la
  primera fila sin etiquetar.
