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
