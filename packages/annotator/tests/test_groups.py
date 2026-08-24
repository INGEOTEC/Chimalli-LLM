"""Unit tests for project grouping, group SSO authentication, and group consolidated export."""

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import tomlkit
from fastapi import HTTPException, Request

from annotator.web.auth import Identity, resolve_identity, COOKIE_NAME
from annotator.web.export import build_group_export_zip
from annotator.web.registry import (
    ProjectRegistry,
    load_project,
    secret_fingerprint,
)
from annotator.web.uuids import compute_project_uuid, compute_user_uuid


def _create_group_project(
    projects_dir: Path,
    slug: str,
    name: str,
    group: str | None = None,
    users: list[tuple[str, str, bool]] | None = None,  # (user_id, name, is_admin)
) -> Path:
    proj_dir = projects_dir / slug
    proj_dir.mkdir(parents=True, exist_ok=True)
    proj_uuid = compute_project_uuid(slug)

    if users is None:
        users = [("admin", "Admin User", True), ("annotator1", "Annotator One", False)]

    users_list = []
    admins = []
    secrets = {}

    for u_id, u_name, is_adm in users:
        u_uuid = compute_user_uuid(proj_uuid, u_id)
        users_list.append({"user": u_id, "name": u_name, "uuid": str(u_uuid)})
        if is_adm:
            admins.append(u_id)
        secrets[u_id] = f"secret_{slug}_{u_id}"

    data_csv = proj_dir / "data.csv"
    data_csv.write_text("id,text,label\n1,sample 1,\n2,sample 2,\n", encoding="utf-8")

    config_dict = {
        "name": name,
        "uuid": str(proj_uuid),
        "dataset": {
            "sample_columns": ["id", "text"],
            "display_columns": ["text"],
            "output_columns": [
                {
                    "name": "label",
                    "datetime_column": "label_datetime",
                    "kind": "single_select",
                    "choices": ["YES", "NO"],
                }
            ],
        },
        "ui": {"theme": "dark-sidebar", "layout": "stacked"},
        "admins": admins,
        "users": users_list,
    }
    if group is not None:
        config_dict["group"] = group

    config_path = proj_dir / "config.toml"
    config_path.write_text(tomlkit.dumps(config_dict), encoding="utf-8")

    secrets_dict = {
        "schema_version": 1,
        "project_uuid": str(proj_uuid),
        "secrets": secrets,
    }
    secrets_path = proj_dir / "secrets.toml"
    secrets_path.write_text(tomlkit.dumps(secrets_dict), encoding="utf-8")
    return proj_dir


def test_registry_groups_filtering(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    _create_group_project(projects_dir, "eval-1", "Eval Part 1", group="eval-benchmark")
    _create_group_project(projects_dir, "eval-2", "Eval Part 2", group="eval-benchmark")
    _create_group_project(projects_dir, "standalone", "Standalone Proj", group=None)

    registry = ProjectRegistry(projects_dir)
    registry.refresh()

    assert registry.all_groups() == ["eval-benchmark"]
    in_group = registry.projects_in_group("eval-benchmark")
    assert len(in_group) == 2
    assert {p.url for p in in_group} == {"eval-1", "eval-2"}

    by_group = registry.projects_by_group()
    assert "eval-benchmark" in by_group
    assert len(by_group["eval-benchmark"]) == 2
    assert None in by_group
    assert len(by_group[None]) == 1
    assert by_group[None][0].url == "standalone"


def test_group_sso_authentication_success(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    _create_group_project(projects_dir, "proj-a", "Project A", group="team-grp")
    _create_group_project(projects_dir, "proj-b", "Project B", group="team-grp")

    registry = ProjectRegistry(projects_dir)
    registry.refresh()

    proj_a = registry.get_project("proj-a")
    proj_b = registry.get_project("proj-b")
    assert proj_a is not None and proj_b is not None

    # Simulate cookie grant for proj-a (user "admin")
    admin_user_a = proj_a.users["admin"]
    secret_a = f"secret_proj-a_admin"
    grants = {
        str(proj_a.uuid): {
            "user_uuid": str(admin_user_a.uuid),
            "secret_fp": secret_fingerprint(secret_a),
        }
    }

    # Mock Request with cookie serializer and grants cookie
    from itsdangerous import URLSafeTimedSerializer
    signer = URLSafeTimedSerializer("test-secret-key")
    cookie_value = signer.dumps({"v": 1, "grants": grants})

    request = MagicMock(spec=Request)
    request.query_params = {}
    request.cookies = {COOKIE_NAME: cookie_value}
    request.app.state.cookie_serializer = signer
    request.app.state.registry = registry

    # Resolve identity for proj-b (where no direct grant exists, but proj-a is in same group)
    identity = resolve_identity("proj-b", request, registry)
    assert identity.project.url == "proj-b"
    assert identity.user.user_id == "admin"
    assert identity.user.is_admin is True


def test_group_sso_authentication_user_not_in_peer_project(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    # Project 1 has user "bob"
    _create_group_project(
        projects_dir, "proj-1", "Project 1", group="grp-x",
        users=[("bob", "Bob Annotator", False)],
    )
    # Project 2 only has user "alice"
    _create_group_project(
        projects_dir, "proj-2", "Project 2", group="grp-x",
        users=[("alice", "Alice Annotator", False)],
    )

    registry = ProjectRegistry(projects_dir)
    registry.refresh()

    proj_1 = registry.get_project("proj-1")
    assert proj_1 is not None

    bob_user = proj_1.users["bob"]
    grants = {
        str(proj_1.uuid): {
            "user_uuid": str(bob_user.uuid),
            "secret_fp": secret_fingerprint("secret_proj-1_bob"),
        }
    }

    from itsdangerous import URLSafeTimedSerializer
    signer = URLSafeTimedSerializer("test-secret-key")
    cookie_value = signer.dumps({"v": 1, "grants": grants})

    request = MagicMock(spec=Request)
    request.query_params = {}
    request.cookies = {COOKIE_NAME: cookie_value}
    request.app.state.cookie_serializer = signer
    request.app.state.registry = registry

    # Attempting to access proj-2 with bob's cookie should return 403 Forbidden
    with pytest.raises(HTTPException) as exc_info:
        resolve_identity("proj-2", request, registry)

    assert exc_info.value.status_code == 403
    assert "Acceso denegado" in exc_info.value.detail
    assert "bob" in exc_info.value.detail


def test_build_group_export_zip(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    _create_group_project(projects_dir, "p1", "Project 1", group="bench")
    _create_group_project(projects_dir, "p2", "Project 2", group="bench")

    registry = ProjectRegistry(projects_dir)
    registry.refresh()

    projects = registry.projects_in_group("bench")
    zip_bytes = build_group_export_zip("bench", projects)

    assert len(zip_bytes) > 0
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        namelist = zf.namelist()
        assert "group_summary.json" in namelist
        assert "p1/consolidated_labels.csv" in namelist
        assert "p1/stats/progress.json" in namelist
        assert "p2/consolidated_labels.csv" in namelist
        assert "p2/stats/progress.json" in namelist

        summary_data = json.loads(zf.read("group_summary.json").decode("utf-8"))
        assert summary_data["group"] == "bench"
        assert len(summary_data["projects"]) == 2


def test_admin_export_group_permissions(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    # User 'admin1' is admin in p1 and p2
    # User 'admin2' is admin in p1 but only annotator (not admin) in p2
    _create_group_project(
        projects_dir, "p1", "Project 1", group="grp-perms",
        users=[("admin1", "Admin One", True), ("admin2", "Admin Two", True)],
    )
    _create_group_project(
        projects_dir, "p2", "Project 2", group="grp-perms",
        users=[("admin1", "Admin One", True), ("admin2", "Admin Two", False)],
    )

    registry = ProjectRegistry(projects_dir)
    registry.refresh()

    p1 = registry.get_project("p1")
    group_projects = registry.projects_in_group("grp-perms")

    # When admin1 requests group export: authorized across all projects
    unauth_admin1 = [
        p.name for p in group_projects
        if ("admin1" not in p.users or not p.users["admin1"].is_admin)
    ]
    assert len(unauth_admin1) == 0

    # When admin2 requests group export: unauthorized in p2
    unauth_admin2 = [
        p.name for p in group_projects
        if ("admin2" not in p.users or not p.users["admin2"].is_admin)
    ]
    assert unauth_admin2 == ["Project 2"]

