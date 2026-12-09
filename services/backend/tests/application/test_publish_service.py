import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from typing import override

import pytest

from pharma_agent.application.corpus.collections import CollectionService
from pharma_agent.application.corpus.content import ContentService, DocumentInput
from pharma_agent.application.corpus.errors import (
    CollectionNotFoundForActor,
    PublishInProgress,
)
from pharma_agent.application.corpus.jobs import PublishService
from pharma_agent.application.errors import ForbiddenRole, InvalidInput
from pharma_agent.domain.access.models import Actor, Role
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.corpus.models import CollectionNotFound, Visibility
from pharma_agent.domain.corpus.policy import QuotaPolicy
from pharma_agent.domain.corpus.source import IngestJob, JobStatus, JobStep
from pharma_agent.domain.organizations.models import Organization
from pharma_agent.domain.retrieval.ports import RetrievalError
from pharma_agent.domain.shared.transaction import Transaction
from tests.account_fakes import START, InMemoryAccounts, MutableClock
from tests.collection_fakes import (
    InMemoryCollections,
    InMemoryJobs,
    InMemorySources,
    RecordingDispatcher,
)
from tests.corpus_memory import CorpusAdapters, build_importer, build_release_service
from tests.fakes import FakeEmbedder
from tests.organization_fakes import (
    InMemoryAuditLog,
    InMemoryOrganizations,
    InMemoryTransactions,
    actor,
)

STALE_AFTER = timedelta(seconds=330)


class BrokenEmbedder(FakeEmbedder):
    @override
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise RetrievalError("embedding endpoint unavailable")


class World:
    def __init__(
        self, embedder: FakeEmbedder | None = None, jobs: InMemoryJobs | None = None
    ) -> None:
        self.clock = MutableClock()
        self.accounts = InMemoryAccounts()
        self.organizations = InMemoryOrganizations(self.accounts)
        self.adapters = CorpusAdapters()
        self.collections = InMemoryCollections(self.adapters.repository)
        self.sources = InMemorySources(self.collections)
        self.jobs = jobs or InMemoryJobs()
        self.audit = InMemoryAuditLog()
        self.dispatcher = RecordingDispatcher()
        self.embedder = embedder or FakeEmbedder()
        self.me = self.accounts.add(email="me@example.com").id
        self.org = Organization(uuid.uuid4(), "Org", None, None, START, START)
        self.organizations.organizations[self.org.id] = self.org
        self.organizations.seed_member(self.org.id, self.me, Role.EDITOR)
        tx = InMemoryTransactions()
        common = {
            "organizations": self.organizations,
            "accounts": self.accounts,
            "audit": self.audit,
            "tx": tx,
            "clock": self.clock,
            "quotas": QuotaPolicy(),
        }
        self.collection_service = CollectionService(
            collections=self.collections,
            corpus=self.adapters.repository,
            index=self.adapters.index,
            sources=self.sources,
            **common,
        )
        self.content = ContentService(
            collections=self.collections, sources=self.sources, **common
        )
        self.service = PublishService(
            collections=self.collections,
            sources=self.sources,
            jobs=self.jobs,
            corpus=self.adapters.repository,
            importer=build_importer(self.adapters, self.embedder, clock=self.clock),
            releases=build_release_service(
                self.adapters, self.embedder, clock=self.clock
            ),
            dispatcher=self.dispatcher,
            audit=self.audit,
            tx=tx,
            clock=self.clock,
            max_attempts=2,
            stale_after=STALE_AFTER,
        )

    def editor(self) -> Actor:
        return actor(self.me, {self.org.id: Role.EDITOR})

    async def collection_with_a_document(self) -> uuid.UUID:
        view = await self.collection_service.create(
            self.editor(), title="Chung", owner_organization_id=self.org.id
        )
        await self.collection_service.set_visibility(
            self.editor(), view.id, Visibility.ORGANIZATION
        )
        await self.content.create_document(
            self.editor(),
            view.id,
            DocumentInput(title="Paracetamol", markdown="# Liều\n\nNgười lớn 500 mg."),
        )
        return view.id


async def test_publish_queues_a_job_and_running_it_publishes_a_release() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    queued = await w.service.publish(w.editor(), collection)
    assert queued.status is JobStatus.QUEUED
    assert w.dispatcher.enqueued == [queued.id]

    done = await w.service.run(queued.id)
    assert done.status is JobStatus.READY and done.progress == 100
    assert done.step is JobStep.PUBLISH and done.release_number == 1
    view = await w.collection_service.get(w.editor(), collection)
    assert view.current_release_number == 1
    assert w.audit.actions()[-1] is AuditAction.COLLECTION_PUBLISHED
    assert w.adapters.index.points


async def test_running_a_finished_job_again_changes_nothing() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    job = await w.service.publish(w.editor(), collection)
    await w.service.run(job.id)
    stage_calls = w.adapters.repository.stage_calls
    again = await w.service.run(job.id)
    assert again.status is JobStatus.READY
    assert w.adapters.repository.stage_calls == stage_calls


async def test_only_one_job_per_collection_even_in_parallel() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    results = await asyncio.gather(
        w.service.publish(w.editor(), collection),
        w.service.publish(w.editor(), collection),
        return_exceptions=True,
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert sum(isinstance(r, PublishInProgress) for r in results) == 1
    assert len(w.jobs.rows) == 1


async def test_failures_retry_then_give_up() -> None:
    w = World(embedder=BrokenEmbedder())
    collection = await w.collection_with_a_document()
    job = await w.service.publish(w.editor(), collection)
    with pytest.raises(RetrievalError):
        await w.service.run(job.id)
    retried = w.jobs.rows[job.id]
    assert retried.status is JobStatus.QUEUED and retried.attempts == 1
    assert retried.error and "unavailable" in retried.error
    failed = await w.service.run(job.id)
    assert failed.status is JobStatus.FAILED and failed.attempts == 2


async def test_publishing_needs_documents_and_edit_rights() -> None:
    w = World()
    empty = await w.collection_service.create(
        w.editor(), title="Trống", owner_organization_id=None
    )
    with pytest.raises(InvalidInput):
        await w.service.publish(w.editor(), empty.id)
    collection = await w.collection_with_a_document()
    member = actor(uuid.uuid4(), {w.org.id: Role.MEMBER})
    with pytest.raises(ForbiddenRole):
        await w.service.publish(member, collection)


async def test_rollback_returns_to_the_previous_release() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    await w.service.run((await w.service.publish(w.editor(), collection)).id)
    w.clock.advance(minutes=1)
    [document] = await w.content.list_documents(w.editor(), collection)
    await w.content.update_document(
        w.editor(),
        collection,
        document.id,
        DocumentInput(title="Paracetamol", markdown="# Liều\n\nNgười lớn 1 g."),
    )
    w.clock.advance(minutes=1)
    second = await w.service.run((await w.service.publish(w.editor(), collection)).id)
    assert second.release_number == 2
    back = await w.service.rollback(w.editor(), collection)
    assert back.number == 1 and back.current
    releases = await w.service.releases(w.editor(), collection)
    assert [(r.number, r.current) for r in releases] == [(2, False), (1, True)]
    assert w.audit.actions()[-1] is AuditAction.COLLECTION_ROLLED_BACK


async def test_a_job_no_runner_finished_stops_blocking_after_it_goes_stale() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    stuck = await w.service.publish(w.editor(), collection)
    with pytest.raises(PublishInProgress):
        await w.service.publish(w.editor(), collection)

    w.clock.advance(seconds=STALE_AFTER.total_seconds() - 1)
    with pytest.raises(PublishInProgress):
        await w.service.publish(w.editor(), collection)
    w.clock.advance(seconds=2)
    fresh = await w.service.publish(w.editor(), collection)
    assert fresh.id != stuck.id
    old = await w.jobs.get(stuck.id)
    assert old is not None and old.status is JobStatus.FAILED
    assert old.error is not None and old.error.startswith("STALE")


class FailingDispatcher(RecordingDispatcher):
    @override
    async def enqueue(self, job_id: uuid.UUID) -> None:
        raise RuntimeError("job queue unavailable")


class RunningDispatcher(RecordingDispatcher):
    """Runs the job before `enqueue` returns, like the inline dispatcher."""

    def __init__(self, service: PublishService) -> None:
        super().__init__()
        self._service = service

    @override
    async def enqueue(self, job_id: uuid.UUID) -> None:
        await super().enqueue(job_id)
        await self._service.run(job_id)


async def test_publish_answers_with_the_state_an_inline_run_reached() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    w.service._dispatcher = RunningDispatcher(w.service)
    done = await w.service.publish(w.editor(), collection)
    assert done.status is JobStatus.READY and done.release_number == 1
    assert done.attempts == 1 and done.finished_at is not None


async def test_a_job_that_could_not_be_dispatched_fails_at_once() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    w.service._dispatcher = FailingDispatcher()
    with pytest.raises(RuntimeError):
        await w.service.publish(w.editor(), collection)
    jobs = await w.jobs.list_recent(limit=5)
    assert [job.status for job in jobs] == [JobStatus.FAILED]

    w.service._dispatcher = w.dispatcher
    retried = await w.service.publish(w.editor(), collection)
    assert retried.status is JobStatus.QUEUED


async def test_a_table_only_document_publishes() -> None:
    w = World()
    view = await w.collection_service.create(
        w.editor(), title="Bảng", owner_organization_id=w.org.id
    )
    await w.content.create_document(
        w.editor(),
        view.id,
        DocumentInput(
            title="Liều",
            markdown="| Thuốc | Liều |\n| --- | --- |\n| Paracetamol | 500 mg |",
        ),
    )
    job = await w.service.publish(w.editor(), view.id)
    done = await w.service.run(job.id)
    assert done.status is JobStatus.READY and done.release_number == 1


async def test_a_publish_requested_by_a_deleted_account_has_no_audit_actor() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    job = await w.service.publish(w.editor(), collection)
    stored = await w.jobs.get(job.id)
    assert stored is not None
    w.jobs.rows[job.id] = replace(stored, requested_by=None)
    done = await w.service.run(job.id)
    assert done.status is JobStatus.READY
    assert w.audit.events[-1].actor_user_id is None


async def test_authored_collection_publish_embeds_without_bundle_vectors() -> None:
    w = World()
    collection = await w.collection_with_a_document()
    job = await w.service.publish(w.editor(), collection)

    done = await w.service.run(job.id)

    assert done.status is JobStatus.READY
    embedded = [text for batch in w.embedder.batches for text in batch]
    assert embedded and all("Người lớn 500 mg." in text for text in embedded)
    assert len(w.adapters.index.points) == len(embedded)
    (summary,) = await w.adapters.repository.list_releases(
        next(iter(w.adapters.repository.collections))
    )
    assert summary.release.stats is not None
    assert summary.release.stats.embeddings_from_bundle == 0
    assert summary.release.stats.embeddings_computed == len(embedded)


class GatedEmbedder(FakeEmbedder):
    """Holds every embedding call until `gate` opens; `entered` tells it started."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    @override
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.entered.set()
        await self.gate.wait()
        return await super().embed(texts)


async def test_a_stale_runner_stops_once_a_newer_job_took_over() -> None:
    embedder = GatedEmbedder()
    w = World(embedder=embedder)
    collection = await w.collection_with_a_document()
    old = await w.service.publish(w.editor(), collection)
    runner = asyncio.create_task(w.service.run(old.id))
    await embedder.entered.wait()
    w.clock.advance(seconds=STALE_AFTER.total_seconds() + 1)
    new = await w.service.publish(w.editor(), collection)
    embedder.gate.set()

    finished = await runner

    assert finished.status is JobStatus.FAILED
    stored_old = await w.jobs.get(old.id)
    assert stored_old is not None and stored_old.status is JobStatus.FAILED
    assert stored_old.error is not None and stored_old.error.startswith("STALE")
    stored_new = await w.jobs.get(new.id)
    assert stored_new is not None and stored_new.status is JobStatus.QUEUED
    view = await w.collection_service.get(w.editor(), collection)
    assert view.current_release_id is None


class VanishingCollectionJobs(InMemoryJobs):
    """The collection is deleted between the publish checks and the job insert."""

    @override
    async def create(self, job: IngestJob, tx: Transaction) -> None:
        raise CollectionNotFound(str(job.collection_id))


async def test_a_job_for_a_collection_deleted_meanwhile_is_not_found() -> None:
    w = World(jobs=VanishingCollectionJobs())
    collection = await w.collection_with_a_document()
    with pytest.raises(CollectionNotFoundForActor):
        await w.service.publish(w.editor(), collection)


async def test_recent_jobs_read_their_releases_in_one_call() -> None:
    w = World()
    for _ in range(2):
        collection = await w.collection_with_a_document()
        await w.service.run((await w.service.publish(w.editor(), collection)).id)
    reads = w.adapters.repository.release_reads

    views = await w.service.recent(actor(w.me, superadmin=True), limit=10)

    assert [view.release_number for view in views] == [1, 1]
    assert w.adapters.repository.release_reads - reads == 1
