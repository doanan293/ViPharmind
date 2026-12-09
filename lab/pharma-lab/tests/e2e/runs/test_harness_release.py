import uuid

import pytest
from tests.e2e.factories import RELEASE, FakeRetriever, make_hit, retrieval_service

from pharma_lab.e2e.runs.harness import check_bundle_indexed


async def test_bundle_release_with_hits_passes() -> None:
    service = retrieval_service(FakeRetriever([make_hit("a", "s")]))

    await check_bundle_indexed(service, "paracetamol", RELEASE)


async def test_no_hits_names_the_missing_release() -> None:
    service = retrieval_service(FakeRetriever([]))

    with pytest.raises(RuntimeError, match=str(RELEASE)):
        await check_bundle_indexed(service, "paracetamol", RELEASE)


async def test_hits_of_another_release_are_refused() -> None:
    service = retrieval_service(FakeRetriever([make_hit("a", "s")]))
    other = uuid.uuid4()

    with pytest.raises(RuntimeError, match=str(other)):
        await check_bundle_indexed(service, "paracetamol", other)
