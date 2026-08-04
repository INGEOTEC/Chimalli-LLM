# annotator

A **multi-project, multi-user** human annotation webapp: a single instance
serves several labeling projects at once, each with its own users, columns,
rendering types, theme/layout, and a progress/agreement dashboard for
administrators.

To convert raw JSONL data into the unified CSV format this tool expects,
see the [`jsonl2csv`](../jsonl2csv/README.md) package.

## Installation

From the repo root (uses [uv](https://docs.astral.sh/uv/), already set up as
a workspace):

```bash
uv sync
```

All the commands below are run with `uv run <command>` from the repo root,
or inside `uv run --package annotator <command>` if you're working outside
the root.

New dependencies installed by `uv sync` (in addition to
fastapi/uvicorn/jinja2):

| Dependency | What it's used for |
| --- | --- |
| `pyyaml` | Reading/writing `<slug>.config.yaml` / `<slug>.secrets.yaml` |
| `itsdangerous` | Signing the magic-link login's session cookie |
| `bleach` | Sanitizing HTML before rendering it (`html`/`markdown` columns) |
| `markdown` | Converting Markdown to HTML (`kind: markdown` column) |
| `pandas` | The `csv_summary` plugin (stats + preview of a CSV) |
| `matplotlib` | The `matplotlib_plot` plugin (plotting a cell's data) |

## Concepts

- **Project**: a labeling task over a CSV, defined by a
  `<url>.config.yaml` + `<url>.secrets.yaml` pair.
- **`url`**: the project's slug (e.g. `PROJECT_SLUG`). It's **immutable**:
  the project's `uuid` is derived from it, so "renaming" a project (changing
  its `url`) requires creating it again with `annotator-init`. The visible
  title (`name`) can be changed freely.
- **User**: an annotator, identified within a project by a `user` (string
  used as a directory name) and a `name` (display name).
- **`--projects-dir`**: a directory holding every
  `<url>.config.yaml`/`<url>.secrets.yaml` pair. A single `annotator-serve`
  instance serves **every** project it finds there, and picks up changes
  (editing a config, adding/removing a project, rotating a secret) without
  restarting the server.
- **`--workdir-root`**: the root directory where each user's private CSV
  lives, per project (`<workdir-root>/<url>/users/<user>/data.csv`) -- the
  **full** CSV, with its label column, not just the labels.

## 1. Create a project

```bash
uv run annotator-init \
  --projects-dir ./projects --workdir-root ./workdirs \
  --name "PROJECT_NAME" --url PROJECT_SLUG \
  --input-csv DATASET.csv \
  --labels LABEL_A,LABEL_B --sample-columns question,response \
  --user USER_ID_1:"USER_DISPLAY_NAME_1" --user USER_ID_2:"USER_DISPLAY_NAME_2" \
  --admin USER_ID_1 \
  --base-url http://127.0.0.1:8000
```

Flags:

- `--name`: the project's display title (editable later).
- `--url`: the project's **immutable** slug, used in the URL and to derive
  its `uuid`.
- `--input-csv`: the CSV to label (it's copied, not edited in place).
- `--labels`: comma-separated list, in the order they map to keys `0`-`9`
  (max. 10).
- `--sample-columns`: columns the input CSV must have.
- `--display-columns` (optional, default = `--sample-columns`): columns
  rendered as panels in the webapp, in the order they're shown.
- `--label-column` / `--label-datetime-column` (optional, default
  `label`/`label_datetime`): where the label and its timestamp are saved.
  Added to the CSV if they don't already exist.
- `--user USER_ID:"Display Name"` (repeatable, at least one): an initial
  annotator. `USER_ID` is used as a directory name (lowercase, digits,
  hyphens).
- `--admin USER_ID` (repeatable): who can see `/{slug}/admin`.
- `--theme` / `--layout`: see [Available themes and layouts](#available-themes-and-layouts).
- `--workdir-root`, `--base-url`: same as in `annotator-serve` (`--base-url`
  is only used to print the links, it isn't stored anywhere).
- `--force`: overwrites an existing project, **regenerating every secret**
  (invalidates every user's existing links).

`annotator-init` generates `<url>.config.yaml` + `<url>.secrets.yaml` in
`--projects-dir`, sets up every user's workspace in `--workdir-root`, and
prints each user's magic link.

## 2. Start the server

```bash
uv run annotator-serve --projects-dir ./projects --workdir-root ./workdirs
```

- `--host`, `--port`: default `127.0.0.1:8000`.
- `--no-browser`: don't automatically open the browser on startup.
- `--cookie-secure`: marks the session cookie as `Secure` (requires HTTPS).
  **Required** if exposed behind a TLS-terminating reverse proxy -- without
  this flag, a browser that already saw HTTPS on that domain may refuse to
  store the cookie. Left off by default so it works as-is on a LAN /
  `127.0.0.1`, the typical use case.

A single instance serves every project under `--projects-dir` under
`/{url}/...`, and picks up any change to the YAML files (adding a user,
rotating a secret, adding a new project) on the fly, with no restart.

## Sharing access

Each user has a personal link: `http://host:port/{url}/?token=...` (printed
by `annotator-init` when the project is created). Opening it: validates the
token, provisions the user's workspace if it's the first time, saves a
session cookie, and redirects to the same URL without the `token` (so it
doesn't linger in browser history). After that, the cookie is enough.

To retrieve or invalidate a link later (someone lost theirs, or it needs
rotating for security) **without recreating the project**:

```bash
# reprints the current link for every user in the project
uv run annotator-links --projects-dir ./projects --workdir-root ./workdirs --url PROJECT_SLUG

# just one user
uv run annotator-links ... --url PROJECT_SLUG --user USER_ID_1

# invalidates the previous link immediately and issues a new one
uv run annotator-links ... --url PROJECT_SLUG --user USER_ID_1 --rotate
```

The same can be done without a terminal from `/{slug}/admin`, in the "Users
and links" section ("Show link" / "Rotate secret") -- both paths leave
`secrets.yaml` in the same state.

## Editing a project on the fly

Adding/removing users, changing `theme`/`layout`/`admins`/columns: edit
`config.yaml` directly, no server restart needed. The next request picks up
the change (mtime check). An added user is auto-provisioned (their private
CSV is created) the first time their link is validated.

Limitation: changing `url` is **not** supported (the project's `uuid` is
derived from it) -- for that, create the project again with
`annotator-init`.

## `config.yaml` reference

```yaml
schema_version: 1
name: "PROJECT_NAME"                  # display title, editable
uuid: "b6f1e6d1-...-uuid5"            # derived from `url`, don't edit by hand
url: "PROJECT_SLUG"                   # immutable slug

dataset:
  input_csv: "/path/to/DATASET.csv"
  sample_columns: [question, response]         # columns required in the CSV
  display_columns: [question, response]         # columns shown, in order
  column_labels: {question: "Question", response: "Response"}  # optional
  label_column: label
  label_datetime_column: label_datetime
  labels: [LABEL_A, LABEL_B]

  column_types:                        # kind per column (see Plugins section)
    question: {kind: text}                              # default if omitted
    response: {kind: markdown}
    html_evidence: {kind: html}
    screenshot: {kind: image}
    metadata: {kind: json_pretty}
    source_url: {kind: link}
    other_csv: {kind: plugin, plugin: csv_summary, options: {preview_rows: 10}}
    chart: {kind: plugin, plugin: matplotlib_plot, options: {chart: bar}}

ui:
  theme: dark-sidebar     # dark-sidebar | light | high-contrast | solarized
  layout: stacked         # stacked | side-by-side | sidebar-right

admins: [USER_ID_1]       # subset of users[].user

users:
  - name: "USER_DISPLAY_NAME_1"
    user: USER_ID_1
    uuid: "...-uuid5"     # derived from (project.uuid, user), don't edit by hand
  - name: "USER_DISPLAY_NAME_2"
    user: USER_ID_2
    uuid: "...-uuid5"
```

The `uuid`s (project and each user's) are deterministic (`uuid5`), not
random: they're recomputed and checked every time the config loads, so a
corrupted or inconsistently hand-edited file is caught **before** any data
is served -- if a user's `uuid` doesn't match, only that user is dropped
(the rest of the project keeps serving); if the project's `uuid` doesn't
match, the whole project doesn't get mounted.

## Available themes and layouts

Themes (`ui.theme`):

- `dark-sidebar` (default): the original look, dark sidebar / light content.
- `light`: everything in light tones.
- `high-contrast`: pure black/white + saturated accents, aimed at accessibility.
- `solarized`: a warm/sepia palette, meant for long reading sessions.

Layouts (`ui.layout`):

- `stacked` (default): content panels one below the other.
- `side-by-side`: panels tile in a row, wrapping to the available width.
- `sidebar-right`: the label sidebar moves to the right side.

An unknown `theme`/`layout` in the config never breaks the server: the
default is used and a warning is left in the process log.

## Plugins and column types

Each column in `display_columns` declares a `kind` in
`dataset.column_types` (defaults to `text` if not declared). Built-in types:

- `text`: plain text (the original behavior).
- `markdown`: converted to HTML and sanitized.
- `html`: sanitized (with [`bleach`](https://bleach.readthedocs.io/)) and
  rendered as-is.
- `image`: the cell is an `http(s)://` URL (referenced directly) or a path
  relative to the project's workspace (served through a dedicated endpoint).
- `json_pretty`: the cell is JSON, shown pretty-printed.
- `link`: the cell is an `http(s)://` URL, shown as a clickable link.

A `kind: plugin` delegates to a registered `plugin:`. Included:

- `csv_summary`: the cell references a CSV (path relative to the project);
  shows descriptive statistics (`pandas.describe()`) + a row preview.
  Option: `preview_rows` (default 10).
- `matplotlib_plot`: the cell holds a JSON `{"labels": [...], "values": [...]}`;
  plotted with matplotlib (headless backend) and served as a PNG. Options:
  `chart` (`bar`/`line`), `title`.
- `llm_summary`: a **stub**, it doesn't call any real backend yet -- it
  returns `"[llm_summary: no backend configured]"`. To wire up a real one, a
  developer only needs to call
  `annotator.web.rendering.plugins.llm_summary.set_llm_backend(my_backend)`
  (an object with a `complete(prompt, text) -> str` method) before the first
  cell is resolved; nothing else in the pipeline changes.

Ideas for future plugins (not implemented, just the idea): `diff_view`
(compare two text/JSON columns with `difflib.HtmlDiff`), `audio_player`
(serve a `.wav`/`.mp3` with `<audio controls>`), `json_schema_table`
(flatten a JSON object into a key/value table), `token_highlight` (highlight
text by a per-token score -- useful for red-teaming/safety-style annotation
tasks), `external_link_preview` (a URL preview card).

### Writing a new plugin

A handler is a function `RenderContext -> ResolvedContent`
(`annotator.web.rendering.types`). It's registered once, under a name, with
the same mechanism used by the built-ins:

```python
from annotator.web.rendering.registry import register
from annotator.web.rendering.types import OutputMime, RenderContext, ResolvedContent

@register("my_plugin")
def my_plugin(ctx: RenderContext) -> ResolvedContent:
    # ctx carries: ctx.value (the cell), ctx.row (the full row), ctx.options
    # (that column's `options:` in the config), ctx.project_root (to resolve
    # paths safely), ctx.cache_dir (for generated artifacts, e.g. images),
    # ctx.row_index.
    return ResolvedContent(mime=OutputMime.TEXT, value="...")
```

Then, in the config: `column_types: {my_column: {kind: plugin, plugin: my_plugin}}`.
A `plugin:` that isn't in the registry keeps the whole project from
mounting (fails fast, with a clear message, instead of failing on every
request).

Security surface to keep in mind if a plugin reads files based on a cell's
value: use
`annotator.web.rendering.builtins.resolve_safe_path(value, ctx.project_root)`,
which resolves the path and rejects anything that escapes `project_root`
(path traversal) -- before this rendering system, no cell could ever make
the server read an arbitrary file.

## Administration dashboard

`/{slug}/admin` (only for users in `admins`) shows:

- **Progress**: rows labeled / total / % / remaining, per user.
- **Inter-annotator agreement**: for each pair, exact-match % and Cohen's
  kappa over the rows both have already labeled; with 3+ annotators, also
  Fleiss' kappa over the rows **everyone** has already labeled. The numbers
  are "partial" while rows are still unlabeled, and become "final" once
  everyone finishes -- it's the same calculation in both cases, not two
  separate code paths.
- **Users and links**: show or rotate any user's magic link (see
  [Sharing access](#sharing-access)).
- **Export**: a button to download `api/admin/export.zip`, which contains:
  - `consolidated_labels.csv`: a wide CSV with the base columns + a
    `label_<user>` / `label_<user>_datetime` column per annotator.
  - `stats/progress.json`, `stats/agreement.json`: the same numbers shown
    on the dashboard, as JSON.
  - `users/<user>/data.csv`: a raw copy of each annotator's private CSV,
    as it sits on disk (traceability/audit).

## Security / operations: `.cookie_signing_key`

`<projects_dir>/.cookie_signing_key` is the key used to sign **every**
session cookie for **every** project served from that `--projects-dir` (it's
not per-project or per-user).

- **Generation**: automatic, with `secrets.token_hex(32)` and `chmod 600`,
  the first time `annotator-serve` starts against a `--projects-dir` that
  doesn't have that file yet. No manual action required.
- **Persistence**: reused as-is on later startups -- it never regenerates
  itself, so active sessions aren't invalidated on every restart.
- **Manual regeneration** (rotate *every* session at once, e.g. on suspected
  leakage):
  1. Stop `annotator-serve`.
  2. Delete `<projects_dir>/.cookie_signing_key`.
  3. Start `annotator-serve` again -- a new key is generated automatically,
     same as on first startup.
- **Effect**: every session cookie for every project is invalidated
  immediately; each annotator will need to open their magic link
  `?token=...` again, which is still valid unchanged (this does NOT rotate
  the individual secrets in `secrets.yaml` -- that's separate, per user,
  via `annotator-links --rotate` or the "Rotate secret" button on the
  dashboard).
- **Permissions**: the file is left `chmod 600`. If `--projects-dir` gets
  backed up, this file counts as a secret and should be handled with the
  same care as any `secrets.yaml`.

## Webapp controls

- The label panel is always visible on the left, with the project name and
  the annotator's name at the top.
- `0`-`9`: pick a label (highlighted, **not** saved yet).
- `Enter` or the "Confirm and next" button: confirms the chosen label,
  saves it with a timestamp, and jumps to the next unlabeled row.
- `←` / `→`: navigate freely (to review already-labeled rows) without
  changing anything.
- The user's private CSV is rewritten to disk on every saved label (atomic
  write: temp file + replace), so closing the tab never loses anything.
- Reopening the link, the webapp automatically jumps to the first unlabeled
  row.
