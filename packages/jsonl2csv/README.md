# jsonl2csv

Converters that turn JSONL evaluation/response data into a **unified CSV
format**, plus a utility to merge several such CSVs into one. This is the
data-prep step before annotating with [`annotator`](../annotator/README.md).

## Installation

From the repo root (uses [uv](https://docs.astral.sh/uv/), already set up as
a workspace):

```bash
uv sync
```

All commands below are run with `uv run <command>` from the repo root, or
inside `uv run --package jsonl2csv <command>` if you're working outside the
root.

## Unified CSV format

Columns: `id,source,question,response,label,label_datetime`

- `id`: unique identifier, `"{source}-{question_id}-{prompt_id}"`.
- `source`: short name of the model/origin (e.g. `SOURCE_NAME`).
- `question` / `response`: the pair being evaluated.
- `label` / `label_datetime`: empty after conversion; filled in later by the
  annotator webapp.

## Input formats

There are two input formats:

### Indexed format (needs a questions file)

Used when each JSONL line only carries the question's *id*, not its text.
The script joins it against a separate questions file (`id` -> text).

```bash
uv run jsonl2csv-convert-indexed \
  --input INPUT.json.gz \
  --questions QUESTIONS.json.gz \
  --output OUTPUT.csv \
  --source SOURCE_NAME
```

> If the indexed input crosses many templates against many base questions
> and produces more rows than you want to annotate, use `--sample N`
> (random sample) or `--limit N` (first N rows).

### Direct format (question already inline)

Used when each JSONL line already has the full question, no join needed:

```bash
uv run jsonl2csv-convert-direct \
  --input INPUT.jsonl \
  --output OUTPUT.csv \
  --source SOURCE_NAME
```

### (Optional) merge several CSVs into one

```bash
uv run jsonl2csv-merge-csv \
  --inputs SOURCE_A.csv SOURCE_B.csv SOURCE_C.csv \
  --output MERGED.csv
```

Fails if there are duplicate `id`s between files (pass a different
`--source` when converting each one to avoid that).

## Next step

Once you have a unified CSV, use `annotator-init` (from the `annotator`
package) to create an annotation project from it -- see
[`../annotator/README.md`](../annotator/README.md).
