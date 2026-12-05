"""Multi-project FastAPI app: a single instance serves every project found
in --projects-dir, each under /{slug}/..., with magic-link auth + session
cookie (see web/auth.py) and each user's private CSV resolved via
web/registry.py + web/state.py.
"""

from __future__ import annotations

import asyncio
import contextlib
import mimetypes
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import URLSafeTimedSerializer
from pydantic import BaseModel

from .admin import compute_stats, load_output_values_by_user
from .auth import COOKIE_NAME, Identity, TokenRedirect, get_registry, require_admin, resolve_identity
from .export import build_export_zip, build_group_export_zip
from .registry import ProjectRegistry
from .rendering import render_column, render_row
from .secrets_mgmt import build_magic_link, get_or_create_cookie_signing_key, get_user_secret, rotate_user_secret
from .state import StateCache

PACKAGE_DIR = Path(__file__).parent

# How often the background task in `_lifespan` below re-scans --projects-dir,
# independent of request traffic (replaces the old "refresh on every
# request" model -- see web/auth.py::get_registry).
REFRESH_INTERVAL_SECONDS = 10


class SetOutputsRequest(BaseModel):
    values: dict[str, Any]


def _refresh_and_evict(app: FastAPI) -> None:
    """Reloads the ProjectRegistry from disk and evicts any StateCache entry
    invalidated by what changed. Called once at startup and every
    REFRESH_INTERVAL_SECONDS thereafter (see `_lifespan`), so config/secret
    changes on disk are picked up on a fixed schedule instead of depending on
    a request arriving to trigger a check."""
    registry: ProjectRegistry = app.state.registry
    changed = registry.refresh()
    if not changed:
        return
    state_cache = app.state.state_cache
    # A project/user that disappeared from the config shouldn't leave its
    # AnnotationState (and the logical file handle that implies) alive in
    # the StateCache indefinitely.
    state_cache.evict_keys_not_in(registry.live_project_user_keys())
    # A project that got reparsed (even if its uuid/users are unchanged) may
    # have different output_columns/sample_columns now -- those are baked
    # into an AnnotationState at construction time, so any cached instance
    # for it must be dropped and lazily rebuilt.
    for project_uuid in registry.last_reloaded_uuids:
        state_cache.evict_project(project_uuid)


async def _refresh_loop(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(REFRESH_INTERVAL_SECONDS)
        _refresh_and_evict(app)


@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI):
    _refresh_and_evict(app)
    task = asyncio.create_task(_refresh_loop(app))
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def create_app(projects_dir: str | Path, cookie_secure: bool = False) -> FastAPI:
    projects_dir = Path(projects_dir)
    projects_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Annotator", lifespan=_lifespan)
    app.state.registry = ProjectRegistry(projects_dir)
    app.state.registry.refresh()
    app.state.state_cache = StateCache()
    app.state.cookie_secure = cookie_secure
    signing_key = get_or_create_cookie_signing_key(projects_dir)
    app.state.cookie_serializer = URLSafeTimedSerializer(signing_key.decode("ascii"))

    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    # `root` es el prefijo bajo el que vive la app detras de un proxy
    # (`annotator-serve --root-path /anotador`); "" si se sirve en la raiz.
    templates = Jinja2Templates(
        directory=PACKAGE_DIR / "templates",
        context_processors=[lambda request: {"root": request.scope.get("root_path", "")}],
    )

    @app.exception_handler(TokenRedirect)
    def handle_token_redirect(request: Request, exc: TokenRedirect):
        response = RedirectResponse(url=exc.url, status_code=303)
        response.set_cookie(
            COOKIE_NAME,
            exc.cookie_value,
            httponly=True,
            samesite="lax",
            secure=exc.cookie_secure,
            max_age=exc.max_age,
            # Limitada al prefijo: dos instancias detras del mismo proxy
            # (mismo dominio, distinto --root-path) no se pisan la sesion.
            path=request.scope.get("root_path", "") + "/",
        )
        return response

    @app.get("/", response_class=HTMLResponse)
    def root_index(request: Request, registry: ProjectRegistry = Depends(get_registry)):
        projects = sorted(registry.all_projects(), key=lambda p: p.name.lower())
        grouped_projects = registry.projects_by_group()
        return templates.TemplateResponse(
            request,
            "projects_index.html",
            {"projects": projects, "grouped_projects": grouped_projects},
        )

    @app.get("/{slug}/", response_class=HTMLResponse)
    def project_index(slug: str, request: Request, identity: Identity = Depends(resolve_identity)):
        project = identity.project
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "user_name": identity.user.name,
                "project_name": project.name,
                "csv_path": str(identity.user.data_csv),
                "is_admin": identity.user.is_admin,
                "slug": project.url,
                "theme": project.theme,
                "layout": project.layout,
                "sidebar_width": project.sidebar_width,
                "task_description": project.description_html,
                "instructions_position": project.instructions_position,
            },
        )

    @app.get("/{slug}/api/state")
    def api_state(slug: str, identity: Identity = Depends(resolve_identity)):
        project = identity.project
        state = app.state.state_cache.get_or_create(project, identity.user)
        return {
            "total": state.total(),
            "labeled_count": state.labeled_count(),
            "current_index": state.first_unlabeled_index(),
            "display_columns": project.display_columns,
            "column_labels": project.column_labels,
            "output_columns": [c.client_json() for c in project.output_columns],
            "per_column_labeled_count": state.per_column_counts(),
            "description": project.description,
            "instructions_position": project.instructions_position,
        }

    @app.get("/{slug}/api/rows/{index}")
    def api_row(slug: str, index: int, identity: Identity = Depends(resolve_identity)):
        project = identity.project
        state = app.state.state_cache.get_or_create(project, identity.user)
        try:
            row = state.get_row(index)
        except IndexError:
            raise HTTPException(status_code=404, detail="Row out of range")
        return render_row(
            row, index, project.display_columns, project.column_types,
            project.workdir, project.render_cache_dir,
        )

    @app.get("/{slug}/api/rows/{index}/render/{column}")
    def api_row_asset(slug: str, index: int, column: str, identity: Identity = Depends(resolve_identity)):
        project = identity.project
        if column not in project.display_columns:
            raise HTTPException(status_code=404, detail="Unknown column")
        state = app.state.state_cache.get_or_create(project, identity.user)
        try:
            row = state.get_row(index)
        except IndexError:
            raise HTTPException(status_code=404, detail="Row out of range")
        result = render_column(
            row, index, column, project.column_types, project.workdir, project.render_cache_dir
        )
        if result.error or result.source_path is None:
            raise HTTPException(status_code=404, detail=result.error or "Not an asset-type column")
        if not result.source_path.is_file():
            raise HTTPException(status_code=500, detail="Could not generate the artifact")
        media_type, _ = mimetypes.guess_type(str(result.source_path))
        return FileResponse(
            result.source_path,
            media_type=media_type or result.mime.value,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.post("/{slug}/api/rows/{index}/outputs")
    def api_set_outputs(
        slug: str, index: int, body: SetOutputsRequest, identity: Identity = Depends(resolve_identity)
    ):
        project = identity.project
        state = app.state.state_cache.get_or_create(project, identity.user)
        try:
            when = datetime.now().isoformat(timespec="seconds")
            row = state.set_values(index, body.values, when)
        except IndexError:
            raise HTTPException(status_code=404, detail="Row out of range")
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        rendered_row = render_row(
            row, index, project.display_columns, project.column_types,
            project.workdir, project.render_cache_dir,
        )
        return {
            "row": rendered_row,
            "labeled_count": state.labeled_count(),
            "next_unlabeled_index": state.next_unlabeled_index(index),
            "per_column_labeled_count": state.per_column_counts(),
        }

    @app.get("/{slug}/admin", response_class=HTMLResponse)
    def admin_index(
        slug: str,
        request: Request,
        identity: Identity = Depends(require_admin),
        registry: ProjectRegistry = Depends(get_registry),
    ):
        group_projects = registry.projects_in_group(identity.project.group) if identity.project.group else []
        return templates.TemplateResponse(
            request,
            "admin.html",
            {
                "project_name": identity.project.name,
                "slug": identity.project.url,
                "theme": identity.project.theme,
                "group": identity.project.group,
                "group_projects": group_projects,
            },
        )

    @app.get("/{slug}/api/admin/stats")
    def api_admin_stats(
        slug: str,
        identity: Identity = Depends(require_admin),
        registry: ProjectRegistry = Depends(get_registry),
    ):
        values_by_user = load_output_values_by_user(identity.project)
        stats = compute_stats(identity.project, values_by_user)
        stats["output_columns"] = [c.client_json() for c in identity.project.output_columns]
        stats["group"] = identity.project.group
        if identity.project.group:
            stats["group_projects"] = [
                {"name": p.name, "url": p.url}
                for p in registry.projects_in_group(identity.project.group)
            ]
        return stats

    @app.get("/{slug}/api/admin/export.zip")
    def api_admin_export(slug: str, identity: Identity = Depends(require_admin)):
        zip_bytes = build_export_zip(identity.project)
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        filename = f"{identity.project.url}-export-{stamp}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/{slug}/api/admin/export-group.zip")
    def api_admin_export_group(
        slug: str,
        identity: Identity = Depends(require_admin),
        registry: ProjectRegistry = Depends(get_registry),
    ):
        project = identity.project
        if not project.group:
            raise HTTPException(status_code=400, detail="Este proyecto no pertenece a ningún grupo.")

        group_projects = registry.projects_in_group(project.group)
        user_id = identity.user.user_id

        unauthorized_projects = [
            p.name
            for p in group_projects
            if (user_id not in p.users or not p.users[user_id].is_admin)
        ]
        if unauthorized_projects:
            missing_str = ", ".join(unauthorized_projects)
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Acceso denegado: el usuario '{user_id}' no tiene permisos de administrador "
                    f"en los siguientes proyectos del grupo '{project.group}': {missing_str}"
                ),
            )

        zip_bytes = build_group_export_zip(project.group, group_projects)
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        filename = f"group-{project.group}-export-{stamp}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/{slug}/api/admin/users/{user_id}/link")
    def api_admin_user_link(
        slug: str, user_id: str, request: Request, identity: Identity = Depends(require_admin)
    ):
        project = identity.project
        if user_id not in project.users:
            raise HTTPException(status_code=404, detail="Unknown user")
        secret = get_user_secret(project, user_id)
        return {"link": build_magic_link(str(request.base_url), project.url, secret)}

    @app.post("/{slug}/api/admin/users/{user_id}/rotate-secret")
    def api_admin_rotate_secret(
        slug: str, user_id: str, request: Request, identity: Identity = Depends(require_admin)
    ):
        project = identity.project
        if user_id not in project.users:
            raise HTTPException(status_code=404, detail="Unknown user")
        secret = rotate_user_secret(project, user_id)
        return {"link": build_magic_link(str(request.base_url), project.url, secret)}

    return app
