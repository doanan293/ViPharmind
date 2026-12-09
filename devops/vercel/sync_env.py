"""Push the production settings in the root .env.production to a Vercel project and redeploy it.

`--target backend` (default): every PHARMA_* variable that settings.yaml does not own, and
CRON_SECRET (the name Vercel Cron reads), becomes an encrypted Production environment variable of
the `vipharmind-api` project, plus the settings below that only apply to Vercel.
`--target frontend`: the four frontend variables go to the project services/frontend/ is
linked to. Variables of the env file that settings.yaml owns, and PHARMA_* variables that set
no setting (a removed one such as PHARMA_RETRIEVAL__MODE), are listed (not pushed): remove them
from the file, and delete any copy still set on Vercel with `vercel env ls`/`rm`. Needs a
logged-in Vercel CLI (`vercel login`).

    uv run python devops/vercel/sync_env.py [--target frontend]
"""

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pharma_agent.shared.settings import (
    SETTINGS_FILE_VARIABLE,
    environment_field_path,
    settings_yaml_path,
)

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env.production"
BACKEND = "backend"
FRONTEND = "frontend"
FRONTEND_VARIABLES = (
    "API_INTERNAL_URL",
    "PUBLIC_SITE_URL",
    "API_PROXY_SECRET",
    "THEME_COOKIE_SECRET",
)
# The CLI selects a project by id, not by name, through VERCEL_PROJECT_ID.
PROJECT_ID = "prj_SskPeExKM3zehi0Vr3f4Lt1TKjW4"  # vipharmind-api
PRODUCTION_URLS = {
    BACKEND: "https://vipharmind-api.vercel.app",
    FRONTEND: "https://vipharmind.vercel.app",
}

# Vercel overwrites X-Forwarded-For with the caller's address, and the frontend proxy adds one
# more hop through the shared secret (measured on 2026-10-12). A function may freeze once it
# has answered, so publish jobs run inside the request, within the 300 s maxDuration that
# the default PHARMA_JOBS__STALE_AFTER_SECONDS (330) outlasts.
VERCEL_SETTINGS = {
    "PHARMA_API__TRUSTED_PROXY_HOPS": "1",
    "PHARMA_JOBS__DISPATCHER": "inline",
    "PHARMA_AUTH__FRONTEND_URL": "https://vipharmind.vercel.app",
    "PHARMA_SMS__PROVIDER": "none",
}


def _flatten(document: dict[str, object], prefix: str = "") -> list[str]:
    names: list[str] = []
    for key, value in document.items():
        name = f"{prefix}{key}".upper()
        if isinstance(value, dict):
            names.extend(_flatten(value, f"{name}__"))
        else:
            names.append(name)
    return names


def yaml_owned_variables() -> set[str]:
    """The PHARMA_* names whose values settings.yaml owns (they must not be set on Vercel)."""
    loaded = yaml.safe_load(settings_yaml_path().read_text(encoding="utf-8"))
    return {f"PHARMA_{name}" for name in _flatten(loaded)}


def unmanaged_variables(env: dict[str, str]) -> list[str]:
    """The PHARMA_* names of `env` that set no setting, such as a removed one (sorted)."""
    return sorted(
        name
        for name in env
        if name.startswith("PHARMA_")
        and name != SETTINGS_FILE_VARIABLE
        and environment_field_path(name) is None
    )


def select(
    env: dict[str, str], target: Literal["backend", "frontend"]
) -> dict[str, str]:
    """The variables of `env` that belong on the `target` Vercel project."""
    if target == FRONTEND:
        return {k: v for k, v in env.items() if k in FRONTEND_VARIABLES}
    skipped = yaml_owned_variables() | set(unmanaged_variables(env))
    return {
        k: v
        for k, v in env.items()
        if (k.startswith("PHARMA_") and k not in skipped) or k == "CRON_SECRET"
    }


def read_env(path: Path) -> dict[str, str]:
    """The variables of the dotenv file `path` that have a value, read verbatim."""
    return {k: v for k, v in dotenv_values(path, interpolate=False).items() if v}


def require_frontend_variables(variables: dict[str, str]) -> None:
    """Stop before touching Vercel when the file lacks a variable the frontend needs."""
    missing = [name for name in FRONTEND_VARIABLES if not variables.get(name)]
    if missing:
        raise SystemExit(f"missing in the env file: {', '.join(missing)}")


def linked_team() -> str | None:
    link = ROOT / "services" / "frontend" / ".vercel" / "project.json"
    return json.loads(link.read_text())["orgId"] if link.exists() else None


def project_of(target: Literal["backend", "frontend"]) -> str:
    """The Vercel project id of `target`: fixed for the backend, the linked one for the frontend."""
    if target == BACKEND:
        return PROJECT_ID
    link = ROOT / "services" / "frontend" / ".vercel" / "project.json"
    if not link.exists():
        raise SystemExit(
            "the frontend is not linked to Vercel: run `vercel link` in services/frontend "
            "or pass --project <project id>"
        )
    return json.loads(link.read_text())["projectId"]


def production_url(target: Literal["backend", "frontend"]) -> str:
    """The production deployment of `target`, the one a redeploy must rebuild."""
    return PRODUCTION_URLS[target]


def vercel(*args: str, project: str) -> None:
    # VERCEL_PROJECT_ID selects the project without a .vercel link in the repository.
    env = os.environ | {"VERCEL_PROJECT_ID": project}
    # No stdin: a CLI prompt fails the run instead of waiting forever.
    subprocess.run(
        ["vercel", *args], check=True, env=env, cwd=ROOT, stdin=subprocess.DEVNULL
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", choices=("backend", "frontend"), default="backend")
    parser.add_argument("--project", default=None, help="Vercel project id")
    parser.add_argument(
        "--team",
        default=os.environ.get("VERCEL_ORG_ID") or linked_team(),
        help="Vercel team id; defaults to the one services/frontend/ is linked to",
    )
    parser.add_argument("--no-redeploy", action="store_true")
    args = parser.parse_args()
    if args.team:
        os.environ["VERCEL_ORG_ID"] = args.team

    env = read_env(ENV_FILE)
    project = args.project or project_of(args.target)
    variables = select(env, args.target)
    if args.target == FRONTEND:
        require_frontend_variables(variables)
    if args.target == BACKEND:
        variables |= VERCEL_SETTINGS
        stale = sorted(yaml_owned_variables() & env.keys())
        if stale:
            print(
                "in the env file but owned by settings.yaml (remove them from it and from Vercel): "
                + ", ".join(stale)
            )
        unmanaged = unmanaged_variables(env)
        if unmanaged:
            print(
                "in the env file but set no setting (removed; delete them from it and from "
                "Vercel): " + ", ".join(unmanaged)
            )
    for key, value in sorted(variables.items()):
        vercel(
            "env", "add", key, "production", "--value", value, "--sensitive",
            "--force", "--yes", project=project,
        )  # fmt: skip
    print(f"{len(variables)} variables set on {project}")
    if not args.no_redeploy:
        vercel(
            "redeploy", production_url(args.target), "--target", "production",
            project=project,
        )  # fmt: skip


if __name__ == "__main__":
    main()
