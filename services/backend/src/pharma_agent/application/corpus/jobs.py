"""Publishing authored content through a background job (spec §5.1, §5.3).

`publish` records a queued job and hands it to the dispatcher, which runs it later or,
inline, before `publish` answers. `run` does the work when the dispatcher calls back: it
is idempotent, so a retry after a failure resumes the same release, and a call for a
finished job changes nothing.
"""

import logging
import uuid
from dataclasses import replace
from datetime import datetime, timedelta

from pydantic import BaseModel

from pharma_agent.application.corpus.access import CollectionAccess
from pharma_agent.application.corpus.errors import (
    CollectionNotFoundForActor,
    PublishInProgress,
)
from pharma_agent.application.corpus.import_bundle import ImportKnowledgeBundle
from pharma_agent.application.corpus.service import CorpusService
from pharma_agent.application.errors import ForbiddenRole, InvalidInput
from pharma_agent.domain.access.models import Actor
from pharma_agent.domain.audit.models import AuditAction
from pharma_agent.domain.audit.ports import AuditLog
from pharma_agent.domain.corpus.authoring import build_bundle
from pharma_agent.domain.corpus.models import (
    Collection,
    CollectionNotFound,
    NoEarlierRelease,
    Release,
    ReleaseStatus,
)
from pharma_agent.domain.corpus.ports import CollectionRepository, CorpusRepository
from pharma_agent.domain.corpus.source import (
    IngestJob,
    IngestJobRepository,
    JobConflict,
    JobDispatcher,
    JobStatus,
    JobStep,
    SourceRepository,
)
from pharma_agent.domain.shared.clock import Clock
from pharma_agent.domain.shared.transaction import TransactionFactory

STEP_PROGRESS = {
    JobStep.BUNDLE: 5,
    JobStep.CHUNK: 15,
    JobStep.EMBED: 30,
    JobStep.INDEX: 80,
    JobStep.PUBLISH: 95,
}
ERROR_MAX_CHARS = 500


logger = logging.getLogger(__name__)


class JobSuperseded(Exception):
    """Another writer changed the job first: this runner stops without writing."""


class JobView(BaseModel):
    """A publish job as returned to the client; `progress` is a percentage."""

    id: uuid.UUID
    collection_id: uuid.UUID
    status: JobStatus
    step: JobStep
    progress: int
    error: str | None
    attempts: int
    release_number: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ReleaseView(BaseModel):
    """A release of a collection; `current` marks the one being served."""

    id: uuid.UUID
    number: int
    status: ReleaseStatus
    created_at: datetime
    published_at: datetime | None
    current: bool


class PublishService:
    """Publishes authored collections through background jobs, and rolls them back."""

    def __init__(
        self,
        *,
        collections: CollectionRepository,
        sources: SourceRepository,
        jobs: IngestJobRepository,
        corpus: CorpusRepository,
        importer: ImportKnowledgeBundle,
        releases: CorpusService,
        dispatcher: JobDispatcher,
        audit: AuditLog,
        tx: TransactionFactory,
        clock: Clock,
        max_attempts: int = 3,
        stale_after: timedelta,
    ) -> None:
        """Wire the service; `stale_after` is how long an open job may run before it counts as abandoned."""
        self._collections = collections
        self._sources = sources
        self._jobs = jobs
        self._corpus = corpus
        self._importer = importer
        self._releases = releases
        self._dispatcher = dispatcher
        self._audit = audit
        self._tx = tx
        self._clock = clock
        self._max_attempts = max_attempts
        # An open job older than this has no runner left (crash, lost task, timeout).
        self._stale_after = stale_after
        self._access = CollectionAccess(collections, clock)

    async def _view(self, job: IngestJob) -> JobView:
        [view] = await self._views([job])
        return view

    async def _views(self, jobs: list[IngestJob]) -> list[JobView]:
        """Views of `jobs`; their releases are read in one call."""
        releases = await self._corpus.get_releases(
            [job.release_id for job in jobs if job.release_id is not None]
        )
        return [self._job_view(job, releases) for job in jobs]

    @staticmethod
    def _job_view(job: IngestJob, releases: dict[uuid.UUID, Release]) -> JobView:
        release = None if job.release_id is None else releases.get(job.release_id)
        number = None if release is None else release.number
        return JobView(
            id=job.id,
            collection_id=job.collection_id,
            status=job.status,
            step=job.step,
            progress=job.progress,
            error=job.error,
            attempts=job.attempts,
            release_number=number,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )

    async def _visible(self, actor: Actor, collection_id: uuid.UUID) -> Collection:
        return await self._access.visible(actor, collection_id)

    async def _writable(self, actor: Actor, collection_id: uuid.UUID) -> Collection:
        # The system corpus is imported, never published from authored content.
        return await self._access.writable(actor, collection_id)

    async def _write(self, job: IngestJob, *, expected: IngestJob) -> IngestJob:
        """Store `job` over `expected`, or raise JobSuperseded if someone else wrote first."""
        if not await self._jobs.update(job, expected=expected):
            raise JobSuperseded(str(job.id))
        return job

    async def publish(self, actor: Actor, collection_id: uuid.UUID) -> JobView:
        """Queue a publish job for the collection and hand it to the dispatcher.

        An open job older than `stale_after` is marked failed and replaced. If the
        dispatcher cannot queue the job, it is marked failed and the error is raised.

        Returns:
            The job's state after the dispatcher took it (it may have finished inline).

        Raises:
            CollectionNotFoundForActor: If the collection is missing or not visible.
            SystemCollectionReadOnly: If it is the system corpus.
            ForbiddenRole: If the actor's role cannot edit it.
            InvalidInput: If the collection has no document.
            PublishInProgress: If another job for it is still open.
        """
        await self._writable(actor, collection_id)
        if await self._sources.count_documents(collection_id) == 0:
            raise InvalidInput("add a document before publishing")
        open_job = await self._jobs.open_for(collection_id)
        if open_job is not None:
            if not self._is_stale(open_job):
                raise PublishInProgress("the collection is already being published")
            stale = replace(
                open_job,
                status=JobStatus.FAILED,
                error="STALE: no runner finished the job",
                finished_at=self._clock.now(),
            )
            if not await self._jobs.update(stale, expected=open_job):
                # Its runner wrote in the meantime, so the job is not abandoned.
                raise PublishInProgress("the collection is already being published")
        job = IngestJob(
            id=uuid.uuid4(),
            collection_id=collection_id,
            release_id=None,
            status=JobStatus.QUEUED,
            step=JobStep.BUNDLE,
            progress=0,
            error=None,
            requested_by=actor.user_id,
            attempts=0,
            created_at=self._clock.now(),
            started_at=None,
            finished_at=None,
        )
        try:
            async with self._tx.begin() as tx:
                await self._jobs.create(job, tx)
        except JobConflict as exc:
            raise PublishInProgress(
                "the collection is already being published"
            ) from exc
        except CollectionNotFound as exc:
            # Deleted between the checks above and the insert.
            raise CollectionNotFoundForActor(str(collection_id)) from exc
        # After the commit, so the runner always finds the job. A job nothing will run must
        # not hold the collection's single open slot.
        try:
            await self._dispatcher.enqueue(job.id)
        except Exception:
            # Unless a runner took the job already: then its state stands.
            await self._jobs.update(
                replace(
                    job,
                    status=JobStatus.FAILED,
                    error="DISPATCH_FAILED: the job could not be queued",
                    finished_at=self._clock.now(),
                ),
                expected=job,
            )
            raise
        # The dispatcher may have started or, inline, finished the job: report its state.
        return await self._view(await self._jobs.get(job.id) or job)

    def _is_stale(self, job: IngestJob) -> bool:
        started = job.started_at or job.created_at
        return self._clock.now() - started > self._stale_after

    async def recent(self, actor: Actor, *, limit: int) -> list[JobView]:
        """Return the most recent jobs of every collection.

        Raises:
            ForbiddenRole: If the actor is not a superadmin.
        """
        if not actor.is_superadmin:
            raise ForbiddenRole("only superadmins list every job")
        return await self._views(await self._jobs.list_recent(limit=limit))

    async def get_job(self, actor: Actor, job_id: uuid.UUID) -> JobView:
        """Return one job of a collection the actor can see.

        Raises:
            CollectionNotFoundForActor: If the job or its collection is missing or not visible.
        """
        job = await self._jobs.get(job_id)
        if job is None:
            raise CollectionNotFoundForActor(str(job_id))
        await self._visible(actor, job.collection_id)
        return await self._view(job)

    async def run(self, job_id: uuid.UUID) -> JobView:
        """Do the job. Raises while retries remain, so the dispatcher runs it again.

        Every write is a compare-and-set over the job's last state: once another writer
        changed it (a publish marked it stale and queued a newer job), this runner stops
        and writes nothing more.
        """
        job = await self._jobs.get(job_id)
        if job is None:
            raise InvalidInput(f"job {job_id} does not exist")
        if not job.is_open:
            return await self._view(job)
        try:
            return await self._run(job)
        except JobSuperseded:
            logger.warning("job %s was taken over; its runner stops", job_id)
            current = await self._jobs.get(job_id)
            return await self._view(current or job)

    async def _run(self, queued: IngestJob) -> JobView:
        job = await self._write(
            replace(
                queued,
                status=JobStatus.RUNNING,
                step=JobStep.BUNDLE,
                progress=STEP_PROGRESS[JobStep.BUNDLE],
                attempts=queued.attempts + 1,
                started_at=queued.started_at or self._clock.now(),
                error=None,
            ),
            expected=queued,
        )
        progress = [job]
        try:
            job = await self._import(job, progress)
        except JobSuperseded:
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:ERROR_MAX_CHARS]
            last = progress[-1]
            if last.attempts < self._max_attempts:
                await self._write(
                    replace(last, status=JobStatus.QUEUED, error=error), expected=last
                )
                raise
            failed = await self._write(
                replace(
                    last,
                    status=JobStatus.FAILED,
                    error=error,
                    finished_at=self._clock.now(),
                ),
                expected=last,
            )
            return await self._view(failed)
        return await self._view(job)

    async def _import(self, job: IngestJob, progress: list[IngestJob]) -> IngestJob:
        """Publish the job's collection; `progress` ends with the job as last stored."""
        collection = await self._collections.get(job.collection_id)
        if collection is None:
            raise InvalidInput("the collection was deleted")
        bundle = build_bundle(
            collection,
            await self._sources.load_documents(collection.id),
            await self._sources.glossary(collection.id),
            await self._sources.colloquial(collection.id),
        )

        async def on_step(step: JobStep) -> None:
            last = progress[-1]
            progress.append(
                await self._write(
                    replace(last, step=step, progress=STEP_PROGRESS[step]),
                    expected=last,
                )
            )

        report = await self._importer(
            bundle, embeddings=lambda _model, _dims: {}, publish=True, on_step=on_step
        )
        last = progress[-1]
        done = await self._write(
            replace(
                last,
                status=JobStatus.READY,
                step=JobStep.PUBLISH,
                progress=100,
                release_id=report.release.id,
                finished_at=self._clock.now(),
            ),
            expected=last,
        )
        event = self._access.event(
            Actor(
                job.requested_by or uuid.UUID(int=0),
                is_superadmin=False,
                memberships={},
            ),
            AuditAction.COLLECTION_PUBLISHED,
            collection,
            release=report.release.number,
            outcome=report.outcome.value,
        )
        if job.requested_by is None:
            # The requester's account is gone; the event keeps no actor.
            event = replace(event, actor_user_id=None)
        try:
            async with self._tx.begin() as tx:
                await self._audit.record(event, tx)
        except Exception:
            # The release is live; a lost log line must not turn the job back to a retry.
            logger.exception("could not record the publish of job %s", job.id)
        return done

    async def releases(
        self, actor: Actor, collection_id: uuid.UUID
    ) -> list[ReleaseView]:
        """List the releases of a collection the actor can see.

        Raises:
            CollectionNotFoundForActor: If the collection is missing or not visible.
        """
        collection = await self._visible(actor, collection_id)
        return [
            ReleaseView(
                id=summary.release.id,
                number=summary.release.number,
                status=summary.release.status,
                created_at=summary.release.created_at,
                published_at=summary.release.published_at,
                current=summary.current,
            )
            for summary in await self._corpus.list_releases(collection.key)
        ]

    async def rollback(self, actor: Actor, collection_id: uuid.UUID) -> ReleaseView:
        """Serve the release before the current one again, and audit it.

        Raises:
            CollectionNotFoundForActor: If the collection is missing or not visible.
            SystemCollectionReadOnly: If it is the system corpus.
            ForbiddenRole: If the actor's role cannot edit it.
            InvalidInput: If there is no earlier release.
        """
        collection = await self._writable(actor, collection_id)
        try:
            release = await self._releases.rollback(collection.key)
        except NoEarlierRelease as exc:
            raise InvalidInput("there is no earlier release to go back to") from exc
        async with self._tx.begin() as tx:
            await self._audit.record(
                self._access.event(
                    actor,
                    AuditAction.COLLECTION_ROLLED_BACK,
                    collection,
                    release=release.number,
                ),
                tx,
            )
        return ReleaseView(
            id=release.id,
            number=release.number,
            status=release.status,
            created_at=release.created_at,
            published_at=release.published_at,
            current=True,
        )
