# annotator

A **multi-project, multi-user** human annotation webapp: a single instance
serves several labeling projects at once, each with its own users, output
columns, rendering types, theme/layout, and a progress/agreement dashboard
for administrators.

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
| `tomlkit` | Reading/writing each project's `config.toml` / `secrets.toml`, preserving comments on round-trip |
| `itsdangerous` | Signing the magic-link login's session cookie |
| `bleach` | Sanitizing HTML before rendering it (`html`/`markdown` columns) |
| `tinycss2` | Sanitizing the inline `style` bleach lets through (colors used by `token_highlight`/`context_highlight`) |
| `markdown` | Converting Markdown to HTML (`kind: markdown` column) |
| `pandas` | The `csv_summary` plugin (stats + preview of a CSV) |
| `matplotlib` | The `matplotlib_plot` plugin (plotting a cell's data) |

## Concepts

- **Project**: a labeling task over a CSV, defined by a subdirectory of
  `--projects-dir` containing everything about it: `config.toml`,
  `secrets.toml`, `data.csv` (a canonical copy of the input CSV, never
  edited in place), and a `users/` subdirectory with one working copy per
  annotator (`users/<user>/data.csv`, the **full** CSV with all its output
  columns, not just the values -- provisioned from `data.csv`) plus a
  `.render_cache/` for generated artifacts (e.g. `matplotlib_plot`). A
  single `--projects-dir` is the only root this tool needs.
- **Slug**: a project's identity is **always its directory name** (e.g.
  `--projects-dir/PROJECT_SLUG/`) -- there's no separate `url` field to keep
  in sync with it. It's **immutable**: the project's `uuid` is derived from
  it, so "renaming" a project (changing its directory name) requires
  creating it again with `annotator-init`. The visible title (`name` inside
  `config.toml`) can be changed freely.
- **User**: an annotator, identified within a project by a `user` (string
  used as a directory name) and a `name` (display name).
- **Output column**: one thing annotators fill in per row (see
  [Output columns](#output-columns-the-5-kinds)). A project can have several,
  each independently typed and saved.
- **`--projects-dir`**: a directory holding one subdirectory per project. A
  single `annotator-serve` instance serves **every** project it finds there,
  and picks up changes (editing a config, adding/removing a project,
  rotating a secret) automatically -- see
  [Editing a project on the fly](#editing-a-project-on-the-fly).

> **Breaking change note**: this version replaced the old flat
> `<slug>.config.toml`/`<slug>.secrets.toml` file pair (with a `url` field
> inside, `dataset.input_csv` pointing at an arbitrary external path, and a
> separate `--workdir-root` tree for each user's working copy) with a single
> project subdirectory holding everything, under standardized filenames.
> There is no automatic migration: a `--projects-dir` with the old flat
> layout (TOML or the even older YAML) is invisible to `ProjectRegistry` (a
> warning is logged for each file found) and must be recreated with
> `annotator-init`.

## 1. Create a project

Two ways to do it: let `annotator-init` open a text editor on a filled-in
template (the **default**, and the recommended one), or pass every flag on
the command line. Either way, `annotator-init` creates
`<projects-dir>/<slug>/{config.toml,secrets.toml,data.csv,users/}` (copying
`--input-csv` in as `data.csv`, provisioning every initial user's working
copy under `users/`), and prints each one's magic link.

### By editor (the default)

```bash
uv run annotator-init \
  --projects-dir ./projects --url PROJECT_SLUG \
  --input-csv DATASET.csv
```

`--url` is always required, even in editor mode -- it's what names both the
project's directory and the draft file below, so it has to be known before
the editor opens. Otherwise, only `--projects-dir`/`--input-csv` are needed
(plus optionally `--base-url`/`--force`). Whenever none of the content flags
(`--name`, `--url`, `--labels`, `--user`, ...) are given, this editor flow
happens automatically -- no need to remember a `--edit` flag, though passing
one explicitly does the same thing and silences the one-line notice about
why the editor just opened.

This is preferred over the flag-based path below for anything beyond the
simplest single-category project: one file that shows **every** available
option in place, with the uncommon ones commented out, beats memorizing and
correctly quoting a long list of CLI flags. It opens `$VISUAL`, then
`$EDITOR` (both may include arguments, e.g. `"code --wait"`), then the first
of `nvim`/`vim`/`vi`/`nano`/`pico` found on `PATH`, on a generated TOML
template that:

- Is pre-filled with the real path of `--input-csv`, the given `--url`, and
  every column found in the CSV's header (as both `sample_columns` and
  `display_columns` -- trim to what the task actually needs).
- Lists **every** built-in display `kind`/plugin (`markdown`, `html`,
  `image`, `json_pretty`, `link`, and each bundled plugin) as a
  commented-out `[dataset.column.<name>]` example -- a column's heading
  (`label`) and its rendering (`kind`/`plugin`/`options`) are configured
  together in that **one** table, not split across two. Each plugin example
  includes a complete, pasteable synthetic value showing exactly what a
  matching CSV cell should contain -- see
  [Plugins and column types](#plugins-and-column-types) for the full
  writeup. Uncomment and rename only the ones a given column actually
  needs; most projects need zero or one of these, so nothing beyond `text`
  (the default) is active out of the box.
- Has one active `[[dataset.output_columns]]` block (`single_select`) plus a
  commented-out example of each of the other 4 kinds, so every shape is
  visible without leaving the file.
- Marks every value that must be replaced with an uppercase
  `CHANGE_ME_<THING>` placeholder (e.g. `CHANGE_ME_PROJECT_NAME`).
- Documents `ui.theme`/`ui.layout`'s valid values inline.
- Never contains `uuid` fields -- those are computed and injected after you
  save and exit, never by hand.

The file being edited is `./<url>.config.toml.draft`, in the directory
`annotator-init` was run from -- **not** a `/tmp` tempfile. On save+exit, it
is re-parsed and validated (valid TOML, no leftover `CHANGE_ME_*`, and the
same rules `annotator-serve` itself enforces). If something's wrong, your
editor reopens on the **same file**, with an error banner prepended
(auto-removed on the next successful save) explaining what to fix --
nothing you wrote is lost. This loops until the file validates or you
decide not to reopen the editor -- in which case the draft is simply left
where it is, and rerunning the exact same command later picks it back up
instead of starting from a blank template. Once valid: `uuid`s are injected
(into the same document, so your comments survive), secrets are generated,
the project is written, workspaces are provisioned, the draft file is
deleted, and the links are printed -- exactly the same finalization step
the flag-based path uses.

### By flags (scripted/non-interactive creation)

For CI or bulk project setup, where no one is at an editor: pass every
flag, which creates a single `single_select` output column (for anything
richer -- multiple output columns, `multi_select`, ranges, `bbox` -- use the
editor flow above, or hand-edit the resulting `config.toml` afterwards, see
[Output columns](#output-columns-the-5-kinds)).

```bash
uv run annotator-init \
  --projects-dir ./projects \
  --name "PROJECT_NAME" --url PROJECT_SLUG \
  --input-csv DATASET.csv \
  --labels LABEL_A,LABEL_B --sample-columns question,response \
  --user USER_ID_1:"USER_DISPLAY_NAME_1" --user USER_ID_2:"USER_DISPLAY_NAME_2" \
  --admin USER_ID_1 \
  --base-url http://127.0.0.1:8000
```

Flags:

- `--name`: the project's display title (editable later).
- `--url`: the project's **immutable** slug -- becomes the project's
  directory name under `--projects-dir` and is used to derive its `uuid`.
  Not stored inside `config.toml` itself.
- `--input-csv`: the CSV to label; copied to `<projects-dir>/<slug>/data.csv`
  (never edited in place).
- `--labels`: comma-separated list, in the order they map to keys `0`-`9`
  (max. 10). Creates a single `single_select` output column.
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
- `--group`: optional group name to organize related projects together.
- `--description`: optional task description / annotation instructions (supports Markdown).
- `--instructions-position`: `top` (default), `bottom`, or `collapsible` (`dropdown`).
- `--theme` / `--layout`: see [Available themes and layouts](#available-themes-and-layouts).
- `--base-url`: only used to print the magic links, isn't stored anywhere.
- `--force`: overwrites an existing project, **regenerating every secret**
  (invalidates every user's existing links).
- `--edit`: forces the editor flow explicitly; mutually exclusive with
  `--name`/`--labels`/`--sample-columns`/`--display-columns`/`--user`/
  `--admin` (implied whenever none of those are given -- `--url` is always
  required either way, so it doesn't affect which mode is picked).

## 2. Start the server

```bash
uv run annotator-serve --projects-dir ./projects
```

- `--host`, `--port`: default `127.0.0.1:8000`.
- `--no-browser`: don't automatically open the browser on startup.
- `--root-path PREFIX`: serve under a path prefix that a reverse proxy strips
  (e.g. Caddy `handle_path /anotador/*` + `--root-path /anotador`). Static
  assets, redirects and admin links are generated with the prefix, and the
  session cookie is scoped to it, so several instances behind the same domain
  don't clobber each other's sessions. Default: served at `/`.
- `--cookie-secure`: marks the session cookie as `Secure` (requires HTTPS).
  **Required** if exposed behind a TLS-terminating reverse proxy -- without
  this flag, a browser that already saw HTTPS on that domain may refuse to
  store the cookie. Left off by default so it works as-is on a LAN /
  `127.0.0.1`, the typical use case.

A single instance serves every project under `--projects-dir` under
`/{slug}/...`. A background task rescans `--projects-dir` once at startup
and every 10 seconds after that, picking up any change to the TOML files
(adding a user, rotating a secret, adding/removing a project, changing
output columns) automatically -- no restart, and not tied to request
traffic, so a change shows up even if nobody hits the server in the
meantime.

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
uv run annotator-links --projects-dir ./projects --url PROJECT_SLUG

# just one user
uv run annotator-links ... --url PROJECT_SLUG --user USER_ID_1

# invalidates the previous link immediately and issues a new one
uv run annotator-links ... --url PROJECT_SLUG --user USER_ID_1 --rotate
```

The same can be done without a terminal from `/{slug}/admin`, in the "Users
and links" section ("Show link" / "Rotate secret") -- both paths leave
`secrets.toml` in the same state.

## Editing a project on the fly

Adding/removing users, changing `theme`/`layout`/`admins`/output columns:
edit `config.toml` directly, no server restart needed. The background
refresh task (every 10 seconds, see [Start the server](#2-start-the-server))
picks up the change on its own -- no request has to happen first to trigger
it. An added user is auto-provisioned (their private CSV is created) the
first time their link is validated; a newly added output column is added to
every existing user's CSV the same way, the first time they make a request
after the change.

Limitation: renaming a project's directory (its slug) is **not** supported
(the project's `uuid` is derived from it) -- for that, create the project
again with `annotator-init`.

## Task description and annotation guidelines

Projects can specify guidelines or instructions for annotators in `config.toml` using `description` (or `instructions`), supporting Markdown:

```toml
name = "My Project"
description = """
### Annotation Guidelines
- Read the sample text carefully.
- Pick the category that best matches the intent.
"""

[ui]
theme = "dark-sidebar"
layout = "stacked"
instructions_position = "top"   # "top" (default), "bottom", or "collapsible"
```

- `instructions_position = "top"`: renders the guidelines panel at the top above the data panels.
- `instructions_position = "bottom"`: renders the guidelines panel below the data panels.
- `instructions_position = "collapsible"` (or `"dropdown"`): renders a collapsible `<details>` panel at the top.

## Project groups and consolidated export

Related annotation projects can be grouped together by setting `group = "..."` at the top level of `config.toml`:

```toml
name = "Jailbreak Safety Eval - Part 1"
group = "jailbreak-eval"
```

Benefits of grouping projects:
- **Index & Admin Navigation**: Projects in the same group are organized under group sections on the main page (`/`) and directly accessible from each other's admin panels (`/{slug}/admin`).
- **Single Sign-On across Group**: A valid session token in one project automatically grants access to all other projects in the same group that have the same `user_id` registered (without needing separate login links). If a user attempts to access a peer project where their `user_id` is not registered, a clear 403 error is displayed.
- **Consolidated Group Export**: Administrators can download a complete ZIP containing data and agreement stats for every project in the group (`/{slug}/api/admin/export-group.zip`). The system enforces that the requesting administrator has admin permissions across **all** projects in the group before generating the export.

## Output columns: the 5 kinds

Each project has one or more `[[dataset.output_columns]]` blocks -- what
annotators actually fill in per row. Every output column generates two real
CSV columns: `name` (the value) and `datetime_column` (default
`f"{name}_datetime"`, override optional).

```toml
[[dataset.output_columns]]
name = "safety"
label = "Safety"                         # optional, default = name
kind = "single_select"
choices = ["SAFE", "UNSAFE", "UNSURE"]   # 1-10 items, mapped to keys 0-9 when active

[[dataset.output_columns]]
name = "topics"
kind = "multi_select"                    # toggle any number of choices, not just one
choices = ["VIOLENCE", "HATE", "SEXUAL", "SELF_HARM", "OTHER"]   # 1-20 items

[[dataset.output_columns]]
name = "severity"
kind = "int_range"
min = 1
max = 5
step = 1                                  # optional, default 1

[[dataset.output_columns]]
name = "confidence"
kind = "float_range"
min = 0.0
max = 1.0
step = 0.05                               # optional; omit for a free-typed continuous value (no slider)

[[dataset.output_columns]]
name = "region"
label = "Region of interest"
kind = "bbox"                             # bounding boxes / points drawn over an image
source_column = "screenshot"              # must be a display_column with dataset.column.<col>.kind = "image"
choices = ["PERSON", "DEFECT"]            # 1-20; attached to each drawn shape
shapes = ["box", "point"]                 # optional, default both; restricts what can be drawn
```

A row counts as fully labeled only once **every** configured output column
has a value -- that's what "labeled" means throughout the dashboard and the
keyboard navigation.

### Keyboard control with multiple categorical columns: the "active" column

When a project has more than one `single_select`/`multi_select` output
column, only one of them is "active" at a time -- that's the one `0`-`9`
applies to. `Tab` (`Shift+Tab` to go back) cycles which one is active; the
sidebar always shows a visible **"Active: ..."** indicator above the
controls, and the active column's block is highlighted, with its options
showing numbered badges (the other selectable columns show the same options
without badges, signaling they don't respond to digits right now). Ranges
and `bbox` sit outside this cycle -- they don't have a natural
"numbered option" interaction.

### `bbox`: regions and points over an image

`kind = "bbox"` overlays a drawable canvas on top of the image panel of its
`source_column` (which must be a `display_column` with
`dataset.column.<col>.kind = "image"`):

- **Drag** on empty space to draw a box; a plain **click** (no drag) drops a
  point instead. Whichever isn't allowed by `shapes` is silently ignored.
- **Click an existing shape** to select it and open a small popup to
  reassign its label (from `choices`) or delete it. Moving/resizing an
  existing shape isn't supported in this version -- draw a new one instead.
- Every new shape starts unlabeled (drawn with a neutral dashed outline) and
  immediately opens the label popup.
- `Escape` cancels an in-progress drag or closes an open label popup.
- Each `choices[i]` gets a fixed color from an 8-color palette
  (`--bbox-color-0..7`, redefinable per theme).
- Coordinates are stored **normalized to `[0, 1]`** relative to the image's
  natural size (not screen pixels), so annotations stay valid regardless of
  viewport size/zoom. `box` shapes store `x, y` (top-left corner) and `w, h`
  (extent); `point` shapes store only `x, y`.
- The whole shape list for that row is saved as one CSV cell, JSON-encoded
  (`""` when there are no shapes, to match every other kind's "empty"
  convention); each save replaces the full array, not a partial patch.
- No automated inter-annotator agreement metric for `bbox` yet (an
  IoU-based one is a materially bigger, separate problem) -- the dashboard
  shows a "not computed" note for it instead of a table.

## `config.toml` reference

Lives at `<projects-dir>/PROJECT_SLUG/config.toml`, alongside
`secrets.toml` and `data.csv` in the same directory (see
[Concepts](#concepts)). The slug is the directory name -- there is no `url`
field, and no `dataset.input_csv` field either: the dataset is always
`data.csv` right next to this file.

> **Breaking change note**: `dataset.column_labels` and
> `dataset.column_types` (two separate tables) are gone, replaced by one
> `[dataset.column.<name>]` table per column combining `label` with
> `kind`/`plugin`/`options`. Unlike the harmless leftover `url` field, a
> config still using the old two-table schema fails to load with a clear
> error instead of silently degrading a column's rendering (e.g. an `image`
> column quietly reverting to plain text).

```toml
schema_version = 1
name = "PROJECT_NAME"                  # display title, editable
uuid = "b6f1e6d1-...-uuid5"            # derived from the directory name, don't edit by hand
admins = ["USER_ID_1"]                 # subset of users[].user

[dataset]
sample_columns = ["question", "response"]        # columns required in the CSV
display_columns = ["question", "response"]       # columns shown, in order

# One [dataset.column.<name>] table per display column that needs a nicer
# heading and/or non-default rendering -- label and kind/plugin/options live
# together here, not in two separate tables. Omit a column entirely to show
# it as plain text with its raw CSV name as heading (see Plugins section).
[dataset.column.question]
label = "Question"

[dataset.column.response]
label = "Response"
kind = "markdown"
[dataset.column.html_evidence]
kind = "html"
[dataset.column.screenshot]
kind = "image"
[dataset.column.metadata]
kind = "json_pretty"
[dataset.column.source_url]
kind = "link"
[dataset.column.other_csv]
kind = "plugin"
plugin = "csv_summary"
options = { preview_rows = 10 }
[dataset.column.chart]
kind = "plugin"
plugin = "matplotlib_plot"
options = { chart = "bar" }

[[dataset.output_columns]]             # see "Output columns: the 5 kinds" above
name = "label"
kind = "single_select"
choices = ["LABEL_A", "LABEL_B"]

[ui]
theme = "dark-sidebar"     # dark-sidebar | light | high-contrast | solarized
layout = "stacked"         # stacked | side-by-side | sidebar-right

[[users]]
name = "USER_DISPLAY_NAME_1"
user = "USER_ID_1"
uuid = "...-uuid5"          # derived from (project.uuid, user), don't edit by hand

[[users]]
name = "USER_DISPLAY_NAME_2"
user = "USER_ID_2"
uuid = "...-uuid5"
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
- `dark`: everything in dark tones (sidebar and content).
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

Each column in `display_columns` can declare a `kind` (plus, for plugins,
`plugin`/`options`) in its own `[dataset.column.<name>]` table -- see
[`config.toml` reference](#configtoml-reference) -- which defaults to `text`
if the column has no such table at all. Built-in kinds:

- `text`: plain text (the original behavior).
- `markdown`: converted to HTML and sanitized.
- `html`: sanitized (with [`bleach`](https://bleach.readthedocs.io/)) and
  rendered as-is.
- `image`: the cell is an `http(s)://` URL (referenced directly) or a path
  relative to the project's own directory (served through a dedicated
  endpoint). Also required by any `bbox` output column's `source_column`.
- `json_pretty`: the cell is JSON, shown pretty-printed.
- `link`: the cell is an `http(s)://` URL, shown as a clickable link.

A `kind: plugin` delegates to a registered `plugin:`. Included:

- `csv_summary`: the cell references a CSV (path relative to the project);
  shows descriptive statistics (`pandas.describe()`) + a row preview.
  Option: `preview_rows` (default 10).
- `matplotlib_plot`: the cell holds a JSON `{"labels": [...], "values": [...]}`;
  plotted with matplotlib (headless backend) and served as a PNG. Options:
  `chart` (`bar`/`line`), `title`.
- `audio_player`: the cell is a path relative to the project (served through
  a dedicated endpoint) or an `http(s)://` URL; rendered as an HTML5
  `<audio controls>` player.
- `diff_view`: compares two texts and renders a side-by-side HTML diff
  (`difflib.HtmlDiff`). Either set `options.other_column` to diff the cell
  against another column of the same row, or have the cell itself hold a
  JSON object with two of `a`/`left`/`old` and `b`/`right`/`new`. Optional
  `options.label_a`/`options.label_b` to caption the two sides.
- `token_highlight`: highlights words with an opacity driven by a score.
  Two ways to supply it, same idea in both: **static** (recommended, the
  common case) via `options.vocabulary`, a list of
  `{"tokens": [...], "score": 0.0-1.0, "label": "..."}` entries defined once
  in `config.toml` -- the cell is then just **plain text**, scanned for
  whole-word matches of each entry's tokens (`tokens`/`keywords`/`patterns`
  all accepted; `"regex": true` to treat entries as regex patterns instead
  of literal words; overlapping matches keep the earlier one and drop the
  rest). Or **dynamic**, when scores genuinely vary per row in a way a
  static list can't express (e.g. a model's own per-token output): omit
  `options.vocabulary`, and the cell itself holds a JSON object
  `{"text": "...", "spans": [{"start": 0, "end": 5, "score": 0.8, "label": "unsafe"}]}`
  (`spans`/`highlights` both accepted). Either way, each match is wrapped in
  a `<mark>` whose opacity scales with its score and whose tooltip shows
  `label`/`score` -- useful for red-teaming/safety-style annotation tasks.
- `context_highlight`: marks one or more **groups of words/patterns** in a
  text, fading the highlight color into the neighboring words on each side
  instead of only the exact match. Same two ways to supply the groups:
  **static** (recommended) via `options.groups`, defined once in
  `config.toml` -- the cell is then just **plain text**. Or **dynamic**, for
  genuinely per-row groups (e.g. entities extracted per-row by an upstream
  model): omit `options.groups`, and the cell itself holds a JSON object
  `{"text": "...", "groups": [...]}` (`groups`/`target_groups` both
  accepted). Either way, each group is either a plain list of words, or an
  object `{"tokens": [...], "color": "#rrggbb", "label": "..."}` (`tokens`/
  `keywords`/`patterns` all accepted for the word list; `color` defaults to
  a 6-color palette by group order; set `"regex": true` to treat entries as
  regex patterns instead of literal words). Word matches are whole-word
  only (`"mal"` doesn't light up inside `"animal"`), case-insensitive.
  Options: `window_size` (words of fade on each side, default 3, `0` to
  disable fading entirely), `min_opacity` (fade floor, default 0.15).
  If two groups' highlights overlap on the same word, their colors are
  alpha-composited into a **single** blended mark (never duplicated
  markup) so the collision is visually distinct from either group alone; a
  color-coded legend is rendered below the text listing only the groups
  that actually matched something in this cell (a group with zero matches
  is silently omitted, not shown as an empty/confusing entry). This plugin
  only changes how a display column is rendered -- a group's `label`
  happening to match a categorical output column's choice (for consistent
  naming in the annotator's eyes) is a convention, not a logical link;
  there's no code path connecting the two.
- `llm_summary`: a **stub**, it doesn't call any real backend yet -- it
  returns `"[llm_summary: no backend configured]"`. To wire up a real one, a
  developer only needs to call
  `annotator.web.rendering.plugins.llm_summary.set_llm_backend(my_backend)`
  (an object with a `complete(prompt, text) -> str` method) before the first
  cell is resolved; nothing else in the pipeline changes.

Anything more elaborate than what these plugins cover -- conditional
formatting, mixed structure, nested markup -- is usually simpler to
pre-format yourself as `kind: html`, or to write a small dedicated plugin
(see [Writing a new plugin](#writing-a-new-plugin) below), than to stretch
one of the bundled ones to fit.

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

Then, in the config: `[dataset.column.my_column]` `kind = "plugin"`
`plugin = "my_plugin"`. A `plugin:` that isn't in the registry keeps the
whole project from mounting (fails fast, with a clear message, instead of
failing on every request).

Security surface to keep in mind if a plugin reads files based on a cell's
value: use
`annotator.web.rendering.builtins.resolve_safe_path(value, ctx.project_root)`,
which resolves the path and rejects anything that escapes `project_root`
(path traversal) -- before this rendering system, no cell could ever make
the server read an arbitrary file.

## Administration dashboard

`/{slug}/admin` (only for users in `admins`) shows:

- **Progress**: rows labeled / total / % / remaining, per user, plus a
  per-output-column breakdown when a project has more than one.
- **Inter-annotator agreement**: one section per output column, rendered
  differently depending on its `kind`:
  - `single_select`: for each pair, exact-match % and Cohen's kappa over the
    rows both have already filled; with 3+ annotators, also Fleiss' kappa
    over the rows **everyone** has filled.
  - `multi_select`: for each pair, mean Jaccard index over the rows both
    filled, plus a per-choice breakdown (treating each choice as an
    independent yes/no label) with its own % agreement and Cohen's kappa --
    useful to see which specific tag drives disagreement, not just a blind
    average.
  - `int_range`/`float_range`: for each pair, mean absolute difference and
    Pearson correlation.
  - `bbox`: a note that region/point agreement isn't computed yet (see
    [`bbox`](#bbox-regions-and-points-over-an-image)).
  The numbers are "partial" while rows are still unlabeled, and become
  "final" once everyone finishes -- it's the same calculation in both cases,
  not two separate code paths.
- **Users and links**: show or rotate any user's magic link (see
  [Sharing access](#sharing-access)).
- **Export**: a button to download `api/admin/export.zip`, which contains:
  - `consolidated_labels.csv`: a wide CSV with the base columns + a
    `<output_column>_<user>` / `<output_column>_<user>_datetime` pair per
    annotator per output column, values as stored on disk (e.g.
    `multi_select`/`bbox` stay a raw JSON string).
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
  the individual secrets in `secrets.toml` -- that's separate, per user,
  via `annotator-links --rotate` or the "Rotate secret" button on the
  dashboard).
- **Permissions**: the file is left `chmod 600`. If `--projects-dir` gets
  backed up, this file counts as a secret and should be handled with the
  same care as any `secrets.toml`.

## Webapp controls

- The output-column controls are always visible on the left, with the
  project name and the annotator's name at the top -- one block per
  configured output column (except `bbox`, which is drawn over its image
  panel instead, see [`bbox`](#bbox-regions-and-points-over-an-image)).
- `0`-`9`: pick/toggle an option or value in the **active** output column
  (`single_select`, `multi_select`, or `int_range`/`float_range` within `[min, max]`,
  highlighted, **not** saved yet).
- `Tab` / `Shift+Tab`: cycle which output column is active.
- Range columns (`int_range`/`float_range`): set via number key shortcut when active,
  drag the slider, or type an exact value in the number input next to it.
- `Enter` or the "Confirm and next" button: saves every touched output
  column (whichever they are, regardless of which one is "active") with a
  timestamp, and jumps to the next incompletely-labeled row.
- `←` / `→`: navigate freely (to review already-labeled rows). If there are
  unsaved changes, asks for confirmation before discarding them.
- The user's private CSV is rewritten to disk on every save (atomic write:
  temp file + replace), so closing the tab never loses anything already
  confirmed.
- Reopening the link, the webapp automatically jumps to the first row that
  isn't fully labeled yet (i.e. has at least one empty output column).
