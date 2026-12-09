"""Grant, revoke or list superadmins: `scripts/superadmin.py grant|revoke EMAIL`, `list`."""

import asyncio
from collections.abc import Sequence

from _env import build_parser, load_settings, say
from pharma_agent.api.composition.upkeep import open_account_upkeep
from pharma_agent.shared.settings import Settings


async def _list(settings: Settings) -> list[str]:
    async with open_account_upkeep(settings) as upkeep:
        return await upkeep.superadmins.emails()


async def _set(settings: Settings, email: str, *, granted: bool) -> bool:
    async with open_account_upkeep(settings) as upkeep:
        return await upkeep.superadmins.set(email, granted=granted)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one superadmin action; only ever run on the server."""
    parser = build_parser("Superadmin rights: grant or revoke only on the server")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("grant", "revoke"):
        actions.add_parser(name).add_argument("email", help="Account email")
    actions.add_parser("list")
    args = parser.parse_args(argv)
    settings = load_settings(args.env_file)
    if args.action == "list":
        for email in asyncio.run(_list(settings)):
            say(email)
        return 0
    granted = args.action == "grant"
    if not asyncio.run(_set(settings, args.email, granted=granted)):
        say(f"!! no account with email {args.email}", err=True)
        return 1
    say(f"{args.email}: superadmin {'granted' if granted else 'revoked'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
