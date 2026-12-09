"""Convert run.json files written before identity version 2 (one-time migration).

Version 1 runs carry backend settings keys and a Postgres release id. Version 2 runs
carry the lab's settings and a release id taken from the digest of the run's bundle
(`release_id_for_bundle`). Answers, candidates, judgments and metrics are not touched.
With `--apply` each `run.json` is rewritten in place and the old file is kept beside it
as `run.v1.json`; without it nothing is written.

The run does not record its bundle, so it is taken from the run folder's name:
`-plain-` runs use `formulary-plain`, `-sections-` runs `formulary-sections`, every
other run `formulary`. A run with no corpus (release `none`) keeps `none`.

usage (from lab/pharma-lab/): uv run python tools/migrate_runs.py [--apply] [--root data]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pharma_lab.bundle.files import read_bundle
from pharma_lab.common.artifacts.manifest import write_json
from pharma_lab.common.identity import IDENTITY_VERSION, release_id_for_bundle
from pharma_lab.retrieval.engine.bundle_reader import bundle_digest

RUN_FILE = "run.json"
OLD_RUN_FILE = "run.v1.json"
NO_RELEASE = "none"
# Settings keys of the backend that the lab no longer has.
BACKEND_ONLY_RETRIEVAL_KEYS = ("hydrate_window",)
DEFAULT_BUNDLE = "formulary"
BUNDLE_MARKERS = (("-plain-", "formulary-plain"), ("-sections-", "formulary-sections"))

ReleaseOf = Callable[[str], str]


def bundle_name_for(run_name: str) -> str:
    """The corpus bundle directory a run folder of this name was built on."""
    for marker, name in BUNDLE_MARKERS:
        if marker in run_name:
            return name
    return DEFAULT_BUNDLE


def release_of_bundles(corpus_root: Path) -> ReleaseOf:
    """A function mapping a bundle name to its release id, reading each bundle once."""
    cache: dict[str, str] = {}

    def release(name: str) -> str:
        if name not in cache:
            digest = bundle_digest(read_bundle(corpus_root / name))
            cache[name] = str(release_id_for_bundle(digest))
        return cache[name]

    return release


def migrated_payload(payload: dict[str, Any], new_release: str) -> dict[str, Any]:
    """The version 2 form of a version 1 `run.json` payload."""
    result = json.loads(json.dumps(payload))
    if isinstance(result.get("identity"), dict):  # retrieval run
        result["identity"]["release_id"] = new_release
    else:  # e2e run
        result["release_id"] = new_release
        for key in BACKEND_ONLY_RETRIEVAL_KEYS:
            result.get("retrieval", {}).pop(key, None)
    result["identity_version"] = IDENTITY_VERSION
    return result


def old_release_of(payload: dict[str, Any]) -> str:
    """The release id a version 1 payload records."""
    identity = payload.get("identity")
    source = identity if isinstance(identity, dict) else payload
    return str(source.get("release_id"))


def migrate_run(path: Path, release_of: ReleaseOf, *, apply: bool) -> str | None:
    """Migrate one run.json; the report line, or None when it is already version 2."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("identity_version") == IDENTITY_VERSION:
        return None
    old = old_release_of(payload)
    new = old if old == NO_RELEASE else release_of(bundle_name_for(path.parent.name))
    if apply:
        shutil.copy2(path, path.with_name(OLD_RUN_FILE))
        write_json(path, migrated_payload(payload, new))
    return f"{path.parent} → identity v{IDENTITY_VERSION} (release {old} → {new})"


def migrate_root(
    root: Path, corpus_root: Path, *, apply: bool, release_of: ReleaseOf | None = None
) -> list[str]:
    """Migrate every run.json under `root`; one report line per migrated run."""
    release = release_of or release_of_bundles(corpus_root)
    lines = [
        migrate_run(path, release, apply=apply) for path in sorted(root.rglob(RUN_FILE))
    ]
    return [line for line in lines if line is not None]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--apply", action="store_true", help="write; default is a dry run"
    )
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--corpus-root", type=Path, default=None)
    args = parser.parse_args(argv)
    corpus_root = args.corpus_root or args.root / "corpus"
    lines = migrate_root(args.root, corpus_root, apply=args.apply)
    print("\n".join(lines))
    mode = "migrated" if args.apply else "would migrate (dry run, nothing written)"
    print(f"{mode}: {len(lines)} runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
