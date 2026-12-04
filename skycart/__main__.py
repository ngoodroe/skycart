"""Skycart's terminal commands. Python runs this file when you use `-m` with a
package name:

    python -m skycart                     log in (same as `login`)
    python -m skycart login [--paste]     log in; --paste for Docker/remote servers
    python -m skycart setup               save your Blackbaud credentials to a .env
    python -m skycart queries             list the saved queries you made
    python -m skycart queries trip        ...just the ones with "trip" in the name
    python -m skycart queries --all       everyone's queries, not just yours
    python -m skycart query               pick a query from a menu and save it as a CSV
    python -m skycart query 80140 --out gifts.csv
                                          run query 80140 and save it, no questions
                                          asked -- this is the one for cron jobs

Add --help to any of them for details, e.g. `python -m skycart query --help`.

argparse (built into Python) reads the words after `python -m skycart` and
turns them into the `args` object below: args.command, args.query_id, etc.
"""

import argparse
import sys

from .auth import login
from .queries import pick_query, save_query, show_queries
from .setup_wizard import setup


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m skycart", description="Skycart commands")
    commands = parser.add_subparsers(dest="command", required=True)

    login_command = commands.add_parser("login", help="log in to Blackbaud (opens your browser)")
    login_command.add_argument(
        "--paste", action="store_true",
        help="paste the redirect URL yourself (for Docker, remote servers, Colab)",
    )

    commands.add_parser("setup", help="save your Blackbaud credentials to a .env file")

    queries_command = commands.add_parser("queries", help="list the saved queries you can run")
    queries_command.add_argument("search", nargs="?", help="only show queries with these words in the name or category")
    queries_command.add_argument("--all", action="store_true", help="everyone's queries, not just yours")

    query_command = commands.add_parser("query", help="run a saved query and save it as a CSV")
    query_command.add_argument("query_id", nargs="?", help="the query's ID (leave out to pick from a menu)")
    query_command.add_argument("--out", help="CSV file to save to (default: query_<ID>.csv)")
    query_command.add_argument("--all", action="store_true", help="menu shows everyone's queries, not just yours")

    return parser


def main(argv: list) -> None:
    # Plain `python -m skycart` (or `python -m skycart --paste`) still means
    # "log in", the way it worked before there were other commands.
    if not argv or argv == ["--paste"]:
        argv = ["login"] + argv

    args = build_parser().parse_args(argv)

    if args.command == "login":
        login(paste=args.paste)

    elif args.command == "setup":
        setup()

    elif args.command == "queries":
        show_queries(args.search or "", all_queries=args.all)

    elif args.command == "query":
        query_id = args.query_id
        out = args.out

        if query_id is None:
            chosen = pick_query(all_queries=args.all)
            if chosen is None:
                print("No query picked.")
                return
            query_id = chosen["id"]
            if out is None:
                # A "/" in a query name would look like a folder, so swap it out.
                suggested = f"{chosen['name'].replace('/', '-')}.csv"
                out = input(f"Save to (press Enter for '{suggested}'): ").strip() or suggested

        if out is None:
            out = f"query_{query_id}.csv"

        save_query(query_id, out)  # prints its progress as it goes


main(sys.argv[1:])
