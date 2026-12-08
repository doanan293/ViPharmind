"""Grant, revoke or list superadmins: `scripts/superadmin.py grant|revoke EMAIL`, `list`."""

import asyncio
from collections.abc import Sequence

from _env import build_parser, load_settings, say
from pharma_agent.infra.auth.superadmin import list_superadmins, set_superadmin


def main(argv: Sequence[str] | None = None) -> int:
    """Run one superadmin action; only ever run on the server."""
    parser = build_parser("Superadmin rights: grant or revoke only on the server")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("grant", "revoke"):
        actions.add_parser(name).add_argument("email", help="Account email")
    actions.add_parser("list")
    args = parser.parse_args(argv)
    conninfo = load_settings(args.env_file).postgres.conninfo
    if args.action == "list":
        for email in asyncio.run(list_superadmins(conninfo)):
            say(email)
        return 0
    granted = args.action == "grant"
    if not asyncio.run(set_superadmin(conninfo, args.email, granted=granted)):
        say(f"!! no account with email {args.email}", err=True)
        return 1
    say(f"{args.email}: superadmin {'granted' if granted else 'revoked'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
