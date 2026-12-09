"""Corpus operations: `scripts/corpus.py import|releases|publish|rollback|gc|reindex|purge-deleted`."""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from pathlib import Path

from _env import build_parser, load_settings, say
from pharma_agent.api.composition.corpus import CorpusServices, open_corpus_services
from pharma_agent.application.corpus.import_bundle import ImportPlan, ImportReport
from pharma_agent.domain.corpus.bundle import BundleValidationError
from pharma_agent.domain.corpus.models import ReleaseSummary
from pharma_agent.domain.shared.errors import DomainError
from pharma_agent.infra.corpus.bundle_files import read_bundle, read_bundle_embeddings
from pharma_agent.shared.settings import Settings

CorpusAction = Callable[[CorpusServices], Awaitable[None]]
INVALID_USAGE = 2
DECLINED = 1


def _run(action: CorpusAction, settings: Settings) -> int:
    async def with_services() -> None:
        async with open_corpus_services(settings) as services:
            await action(services)

    try:
        asyncio.run(with_services())
    except DomainError as exc:
        say(f"!! {exc.code}: {exc}", err=True)
        return 1
    return 0


def _echo_import(report: ImportReport) -> None:
    release = report.release
    published = " published" if report.published else ""
    say(
        f"{report.outcome.value}: {report.collection_key} release {release.number} "
        f"{release.id} [{release.status.value}]{published}"
    )
    stats = release.stats
    if stats is not None:
        say(
            f"chunks {stats.chunks} | embeddings bundle {stats.embeddings_from_bundle} "
            f"computed {stats.embeddings_computed} "
            f"| points new {stats.points_upserted} updated {stats.points_updated}"
        )


def _confirm_embedding(plan: ImportPlan, model: str, *, assume_yes: bool) -> int | None:
    """Show the plan and ask before anything is embedded; an exit code means stop.

    Nothing is asked when no chunk needs embedding or `assume_yes` is set. Without a
    terminal there is nobody to ask, so the import stops instead of waiting or embedding.
    """
    say(
        f"plan: chunks {plan.chunks} | vectors from bundle {plan.from_bundle} "
        f"in index {plan.in_index} to embed {plan.to_embed} (~{plan.to_embed_tokens} tokens)"
    )
    if plan.to_embed == 0 or assume_yes:
        return None
    if not sys.stdin.isatty():
        say(
            f"!! {plan.to_embed} chunks need embedding with {model} and there is no "
            "terminal to ask; run again with --yes to embed them",
            err=True,
        )
        return INVALID_USAGE
    answer = input(
        f"Embed {plan.to_embed} chunks (~{plan.to_embed_tokens} tokens) with {model}? [y/N] "
    )
    if answer != "y":
        say("stopped, nothing embedded")
        return DECLINED
    return None


def _release_line(summary: ReleaseSummary) -> str:
    release = summary.release
    marker = "*" if summary.current else " "
    published = release.published_at.isoformat() if release.published_at else "-"
    return (
        f"{marker} {summary.collection_key} #{release.number} {release.id} "
        f"{release.status.value} chunks={summary.chunk_count} published={published}"
    )


def _purge_deleted(_: argparse.Namespace, settings: Settings) -> int:
    async def action(services: CorpusServices) -> None:
        say(f"purged {await services.collections.purge_deleted()} deleted collections")

    return _run(action, settings)


def _import(args: argparse.Namespace, settings: Settings) -> int:
    bundle_dir: Path = args.bundle_dir
    try:
        bundle = read_bundle(bundle_dir)
    except BundleValidationError as exc:
        say(f"!! {exc.code}: {bundle_dir}", err=True)
        for problem in exc.problems:
            say(f"   - {problem}", err=True)
        return INVALID_USAGE
    if bundle.manifest.collection.key != args.collection:
        say(
            f"!! bundle collection is {bundle.manifest.collection.key}, not {args.collection}",
            err=True,
        )
        return INVALID_USAGE

    stopped: list[int] = []

    async def action(services: CorpusServices) -> None:
        embeddings = partial(read_bundle_embeddings, bundle_dir, bundle.manifest)
        plan = await services.importer.plan(bundle, embeddings=embeddings)
        code = _confirm_embedding(plan, services.embedder.model, assume_yes=args.yes)
        if code is not None:
            stopped.append(code)
            return
        report = await services.importer(
            bundle, embeddings=embeddings, publish=args.publish
        )
        _echo_import(report)

    code = _run(action, settings)
    return stopped[0] if code == 0 and stopped else code


def _releases(args: argparse.Namespace, settings: Settings) -> int:
    async def action(services: CorpusServices) -> None:
        summaries = await services.releases.list_releases(args.collection)
        if not summaries:
            say("no releases")
        for summary in summaries:
            say(_release_line(summary))

    return _run(action, settings)


def _publish(args: argparse.Namespace, settings: Settings) -> int:
    async def action(services: CorpusServices) -> None:
        release = await services.releases.publish(args.release_id)
        say(f"published release {release.number} {release.id}")

    return _run(action, settings)


def _rollback(args: argparse.Namespace, settings: Settings) -> int:
    async def action(services: CorpusServices) -> None:
        release = await services.releases.rollback(args.collection)
        say(f"rolled back {args.collection} to release {release.number} {release.id}")

    return _run(action, settings)


def _gc(args: argparse.Namespace, settings: Settings) -> int:
    retained = args.keep if args.keep is not None else settings.corpus.gc_keep

    async def action(services: CorpusServices) -> None:
        report = await services.releases.gc(args.collection, retained)
        say(
            f"retired {len(report.retired)} releases (keep {retained}) | points updated "
            f"{report.points_updated} deleted {report.points_deleted} orphaned "
            f"{report.points_orphaned} | chunk versions "
            f"deleted {report.purge.chunk_versions_deleted} kept "
            f"{report.purge.chunk_versions_kept} | sections deleted "
            f"{report.purge.sections_deleted} | documents deleted "
            f"{report.purge.documents_deleted}"
        )

    return _run(action, settings)


def _reindex(args: argparse.Namespace, settings: Settings) -> int:
    async def action(services: CorpusServices) -> None:
        report = await services.releases.reindex(args.collection)
        say(f"points upserted {report.points_upserted}")
        for release_id, count in report.release_points.items():
            say(f"release {release_id}: {count} points")
        for release_id in report.skipped:
            say(f"skipped release {release_id} (other embedding model)")

    return _run(action, settings)


def _parser() -> argparse.ArgumentParser:
    parser = build_parser("Corpus: import a knowledge bundle, manage releases")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "purge-deleted", help="Retire deleted collections"
    ).set_defaults(run=_purge_deleted)
    importer = commands.add_parser(
        "import", help="Import a knowledge bundle as a new release"
    )
    importer.add_argument("bundle_dir", type=Path)
    importer.add_argument(
        "--collection", required=True, help="Collection key; must match the manifest"
    )
    importer.add_argument(
        "--publish", action="store_true", help="Make the new release current"
    )
    importer.add_argument(
        "--yes", action="store_true", help="Embed without asking first"
    )
    importer.set_defaults(run=_import)
    releases = commands.add_parser(
        "releases", help="List releases; * marks the current one"
    )
    releases.add_argument("--collection", default=None)
    releases.set_defaults(run=_releases)
    publish = commands.add_parser("publish", help="Make a ready release current")
    publish.add_argument("release_id", type=uuid.UUID)
    publish.set_defaults(run=_publish)
    for name, run, help_text in (
        ("rollback", _rollback, "Point back to the release published before"),
        (
            "reindex",
            _reindex,
            "Rebuild Qdrant points from Postgres; re-embeds every chunk",
        ),
    ):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--collection", required=True)
        sub.set_defaults(run=run)
    gc = commands.add_parser("gc", help="Retire old releases and clean up unused data")
    gc.add_argument("--collection", required=True)
    gc.add_argument(
        "--keep",
        type=int,
        default=None,
        help="Releases to keep (default from settings)",
    )
    gc.set_defaults(run=_gc)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one corpus command and return its exit code."""
    args = _parser().parse_args(argv)
    return int(args.run(args, load_settings(args.env_file)))


if __name__ == "__main__":
    raise SystemExit(main())
