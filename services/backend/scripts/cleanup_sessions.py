"""Delete expired sessions, codes and old rate-limit counters: `scripts/cleanup_sessions.py`."""

import asyncio
from collections.abc import Sequence

from _env import build_parser, load_settings, say
from pharma_agent.api.composition.upkeep import open_account_upkeep
from pharma_agent.domain.account.ports import AccountCleanup
from pharma_agent.shared.settings import Settings


async def _clean(settings: Settings) -> AccountCleanup:
    async with open_account_upkeep(settings) as upkeep:
        return await upkeep.cleaner.clean(
            session_lifetime_seconds=settings.auth.session_lifetime_seconds
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Clean the account tables and report what was deleted."""
    args = build_parser(
        "Delete expired sessions, OTP codes and rate-limit buckets"
    ).parse_args(argv)
    settings = load_settings(args.env_file)
    lifetime = settings.auth.session_lifetime_seconds
    cleanup = asyncio.run(_clean(settings))
    say(f"deleted {cleanup.sessions} sessions older than {lifetime} seconds")
    say(
        f"deleted {cleanup.codes} codes and {cleanup.rate_limit_buckets} rate limit buckets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
