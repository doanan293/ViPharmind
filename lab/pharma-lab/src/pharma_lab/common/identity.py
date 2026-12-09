"""Identities the lab derives from its data, in place of the backend's database ids."""

import uuid

# Fixed namespace of lab release ids; changing it renames every lab release.
LAB_RELEASE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "pharma-lab:release:v1")


def release_id_for_bundle(bundle_digest: str) -> uuid.UUID:
    """The lab release id of the bundle with content digest `bundle_digest`.

    The backend numbers each import of a bundle in Postgres; the lab has no database, so
    one bundle content is one release, the same on every machine.
    """
    return uuid.uuid5(LAB_RELEASE_NAMESPACE, bundle_digest)


# 2: lab-shaped settings and a release id taken from the bundle digest. Runs written
# before it carry backend settings keys and a Postgres release id (version 1, no field).
IDENTITY_VERSION = 2
MIGRATION_SCRIPT = "tools/migrate_runs.py"


class LegacyRunError(ValueError):
    """A run.json written before identity version 2; the migration script converts it."""


def require_current_identity(path: object, version: object) -> None:
    """Raise `LegacyRunError` unless `version` is the identity version the lab writes."""
    if version != IDENTITY_VERSION:
        raise LegacyRunError(
            f"{path} has run identity version {version or 1}, the lab needs "
            f"{IDENTITY_VERSION}; run `uv run python {MIGRATION_SCRIPT} --apply` "
            "once to convert the old runs"
        )
