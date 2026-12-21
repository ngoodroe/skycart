"""Run saved Raiser's Edge NXT queries through the SKY API Query API.

Running a query is a three-step dance, because big queries can take a while
and Blackbaud doesn't want to hold a web request open that long:

    1. start_query(query_id)      POST  -> Blackbaud starts a background job
                                           and hands back a job ID
    2. wait_for_query_job(job_id) GET   -> ask "is it done yet?" every so often,
                                           until the status is "Completed"
    3. _download(sas_uri)         GET   -> the finished job includes a
                                           download link for the results file

Most of the time you won't call those yourself. These do all three for you:

    skycart.query(80140)                       # -> list of dicts (all text)
    skycart.query_to_dataframe(80140)          # -> pandas DataFrame
    skycart.save_query(80140, "gifts.csv")     # -> CSV file on disk

And to see what you can run:

    skycart.show_queries()        # your queries, as a readable table
    skycart.show_queries("trip")  # just the ones with "trip" in the name
    skycart.show_queries(all_queries=True)   # everyone's, not just yours
    skycart.list_queries()        # the same queries as data (a list of dicts)
    skycart.pick_query()          # a searchable menu; returns the one you pick
    skycart.browse_queries()      # pick one, run it, get a DataFrame back

About the download link (sas_uri)
---------------------------------
The link Blackbaud gives you is a "pre-signed" link to a file in Microsoft
Azure storage, not to the SKY API. The signature in the link IS the
permission, and it expires on its own. So we download it with a plain
requests.get() -- no Blackbaud token or subscription key. Sending those along
to a server that isn't Blackbaud's API would be handing your login to
someone who doesn't need it.
"""

import csv
import io
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import requests

from . import client, config

# Every Query API call needs these. "RE" = Raiser's Edge NXT. Module "None"
# means "not a specific module" -- it's the string "None", not Python's None.
PRODUCT = "RE"
MODULE = "None"

# How results are formatted. "UI" formats like Raiser's Edge does on screen,
# e.g. gift amounts come back as "$25,000.00".
FORMATTING_MODE = "UI"

# How long we'll wait for a query job before giving up (in seconds).
DEFAULT_TIMEOUT_SECONDS = 30 * 60

# We check quickly at first (small queries finish in seconds), then back off
# to checking every 30 seconds, which is what Blackbaud asks for.
FIRST_CHECK_SECONDS = 2
MAX_CHECK_SECONDS = 30

# Running a query prints a short, timestamped note at each step. To turn
# that off (say, in a script where you only want to hear about errors):
#
#     skycart.queries.SHOW_PROGRESS = False
SHOW_PROGRESS = True

# How many queries to ask Blackbaud for at a time when listing them. Bigger
# pages mean fewer trips to the API, which is most of the waiting. Blackbaud
# allows at most 200 (and sends 50 if you don't ask).
QUERY_LIST_PAGE_SIZE = 200

# Query tables show at most this many rows at once, so they stay readable.
# Searching narrows the list down.
MAX_ROWS_SHOWN = 100

# list_queries() saves the list of queries to a file, and reuses it for this
# many minutes instead of asking Blackbaud again. Set it to 0 to always ask.
QUERY_LIST_SAVE_MINUTES = 60


def _say(message: str) -> None:
    """Print a progress message with the time in front, like:

        [2026-12-04 09:12:03] Starting query 80140...

    flush=True makes the line show up immediately. Without it, when output
    goes to a file (like a cron log) instead of your screen, Python saves
    lines up and writes them in batches -- so the log can look stuck while
    the query is actually running fine.
    """
    if SHOW_PROGRESS:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{timestamp}] {message}", flush=True)


# --- Finding queries -------------------------------------------------------


class QueryList(list):
    """A normal list of query records that displays itself as a table.

    Same idea as client.PrettyList: Python calls __repr__ whenever it shows
    an object (Jupyter's display, print(), the terminal), so writing our own
    turns 30-field records into one readable row each. The data inside is
    untouched -- q[0]["id"], len(q), loops, and to_dataframe(q) all work.
    """

    def __repr__(self):
        return query_table_text(self, numbered=False)


def list_queries(all_queries: bool = False, refresh: bool = False) -> QueryList:
    """The saved queries you can run, as data. Each one looks like:

        {
          "id": 78526,
          "name": "10-8 PM Trip List",
          "type": "Constituent",
          "category": "NG Queries",
          "num_records": 1277,
          "date_last_run": "2025-10-08T00:00:00",
          "added_by": "NathanGoodroe",
          ...about 30 fields in all
        }

    By default, only the queries YOU made. Pass all_queries=True for every
    query in your organization you're allowed to run -- that can be many
    thousands, and the first load takes a while.

    The result displays as a table, so `skycart.list_queries()` on the last
    line of a cell shows something readable.

    The list is saved to a file and reused for QUERY_LIST_SAVE_MINUTES (60),
    so asking again is instant -- even after restarting your notebook. If
    you've added or changed queries in Raiser's Edge since, pass refresh=True
    to fetch it fresh.

    Paging: this endpoint is different from most SKY endpoints. Instead of a
    "value" list and a "next_link", it sends a "queries" list plus "count"
    (the total). So we can't use client.get_all() -- we ask for the next page
    with `offset` ourselves until we have them all.
    """
    if not refresh:
        saved = _load_saved_query_list(all_queries)
        if saved is not None:
            return QueryList(saved)

    queries = []
    while True:
        page = client.get(
            "/query/queries",
            params={
                "product": PRODUCT,
                "module": MODULE,
                # Blackbaud's switch is the opposite way round from ours.
                "my_queries_only": "false" if all_queries else "true",
                "limit": QUERY_LIST_PAGE_SIZE,
                "offset": len(queries),
            },
        )
        page_of_queries = page.get("queries", [])
        queries.extend(page_of_queries)
        total = page.get("count", 0)

        # Stop when we have them all, or if a page came back empty (so a
        # surprise from the API can never make this loop forever).
        if len(queries) >= total or not page_of_queries:
            break
        _say(f"Loading queries... {len(queries):,} of {total:,}")

    # Only keep queries you can actually run. Sort them by category, then by
    # name, so they're grouped the same way as the folders in Raiser's Edge.
    runnable = [q for q in queries if q.get("can_execute", True)]
    runnable.sort(key=lambda q: ((q.get("category") or "").lower(), (q.get("name") or "").lower()))

    _save_query_list(all_queries, runnable)
    return QueryList(runnable)


def _saved_query_list_path(all_queries: bool) -> Path:
    """Where the saved list lives: next to your saved login, normally
    ~/.skycart/query_list_mine.json (or query_list_all.json).

    A mock API (SKYCART_API_URL) gets its own files, so its pretend queries
    never show up when you switch back to your real Raiser's Edge."""
    file_name = "query_list_all.json" if all_queries else "query_list_mine.json"
    if config.mock_api_url():
        file_name = "mock_" + file_name
    return config.token_cache_path().parent / file_name


def _save_query_list(all_queries: bool, queries: list) -> None:
    """Save the list along with the time we got it, so we know its age later.
    Like tokens.json, only your user account can read it (chmod 600)."""
    path = _saved_query_list_path(all_queries)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"saved_at": time.time(), "queries": queries}))
    path.chmod(0o600)


def _load_saved_query_list(all_queries: bool) -> list | None:
    """The saved list, if there is one younger than QUERY_LIST_SAVE_MINUTES.
    Otherwise None, which tells list_queries() to ask Blackbaud."""
    path = _saved_query_list_path(all_queries)
    if not path.exists():
        return None

    try:
        saved = json.loads(path.read_text())
    except ValueError:
        return None  # the file got mangled somehow; just fetch a fresh list

    minutes_old = (time.time() - saved["saved_at"]) / 60
    if minutes_old > QUERY_LIST_SAVE_MINUTES:
        return None

    _say(f"Using the query list saved {minutes_old:.0f} minutes ago "
         "(list_queries(refresh=True) gets a fresh one)")
    return saved["queries"]


def _matches(query_record: dict, search_text: str) -> bool:
    """True if every word you typed appears in the query's name or category.
    So "trip 2026" finds "2026 Spring Trip List", in any order."""
    haystack = f"{query_record.get('name') or ''} {query_record.get('category') or ''}".lower()
    return all(word in haystack for word in search_text.lower().split())


def find_queries(search_text: str, all_queries: bool = False) -> QueryList:
    """The queries whose name or category contains every word in search_text.
    Displays as a table, like list_queries()."""
    return QueryList(q for q in list_queries(all_queries) if _matches(q, search_text))


def show_queries(search_text: str = "", all_queries: bool = False) -> None:
    """Print queries as a readable table, grouped by category:

        skycart.show_queries()                    # the queries you made
        skycart.show_queries("trip")              # names/categories containing "trip"
        skycart.show_queries(all_queries=True)    # everyone's, not just yours

    Use the ID column to run one: skycart.query_to_dataframe(78526)
    """
    queries = find_queries(search_text, all_queries) if search_text else list_queries(all_queries)
    if not queries:
        print(f"No queries match '{search_text}'.")
        return
    print(query_table_text(queries, numbered=False))
    print("To run one, use its ID:  df = skycart.query_to_dataframe(ID)")


# --- Running a query, step by step ----------------------------------------


def start_query(query_id: int) -> str:
    """Step 1: ask Blackbaud to start running a saved query. Returns the job ID
    to check on with get_query_job()."""
    _say(f"Starting query {query_id}...")
    job = client.post(
        "/query/queries/executebyid",
        params={"product": PRODUCT, "module": MODULE},
        json={
            "id": int(query_id),
            "ux_mode": "Asynchronous",
            "output_format": "Csv",
            "formatting_mode": FORMATTING_MODE,
        },
    )
    _say(f"Blackbaud accepted it. Job ID: {job['id']}")
    return job["id"]


def get_query_job(job_id: str) -> dict:
    """Step 2 (once): check on a query job. While it's running you get
    something like {"id": "...", "status": "Pending"}. When it's done:

        {
          "id": "410eeb4d-...",
          "status": "Completed",
          "row_count": 2621,
          "file_name": "AthleticGifts.csv",
          "sas_uri": "https://...AthleticGifts.csv?sv=...&sig=..."
        }
    """
    return client.get(
        f"/query/jobs/{job_id}",
        params={"product": PRODUCT, "module": MODULE, "include_read_url": "OnceCompleted"},
    )


def wait_for_query_job(job_id: str, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> dict:
    """Step 2 (repeatedly): check on a job until it's "Completed", then
    return the finished job (which has the sas_uri download link).

    The wait between checks doubles each time -- 2s, 4s, 8s, 16s, 30s, 30s... --
    so small queries come back fast without hammering the API on big ones.
    """
    started = time.time()
    deadline = started + timeout_seconds
    wait = FIRST_CHECK_SECONDS

    while True:
        job = get_query_job(job_id)
        status = job.get("status")

        if status == "Completed":
            seconds_taken = round(time.time() - started)
            _say(f"Query finished in {seconds_taken} seconds: {job.get('row_count')} rows "
                 f"({job.get('file_name')})")
            return job

        if status in ("Failed", "Canceled", "Cancelled"):
            raise RuntimeError(f"Query job {job_id} ended with status {status!r}: {job}")

        if time.time() + wait > deadline:
            raise RuntimeError(
                f"Gave up after {timeout_seconds // 60} minutes waiting for query job "
                f"{job_id} (last status: {status!r}). It may still finish -- you can "
                f"check it later with skycart.get_query_job({job_id!r})."
            )

        _say(f"Query is {status}... checking again in {wait} seconds")
        time.sleep(wait)
        wait = min(wait * 2, MAX_CHECK_SECONDS)


def _download(sas_uri: str) -> bytes:
    """Step 3: download the finished results file. Deliberately plain
    requests.get() -- see "About the download link" at the top of this file."""
    _say("Downloading the results file...")
    response = requests.get(sas_uri, timeout=300)
    response.raise_for_status()
    _say(f"Downloaded {len(response.content) / 1024:,.0f} KB")
    return response.content


def run_query_csv(query_id: int) -> bytes:
    """Steps 1-3 together: run a saved query and return the raw CSV file
    contents (as bytes, exactly as Blackbaud sent them).

    query(), query_to_dataframe(), and save_query() are all built on this --
    they just do different things with the CSV at the end.
    """
    job_id = start_query(query_id)
    finished_job = wait_for_query_job(job_id)
    return _download(finished_job["sas_uri"])


# --- The easy versions ----------------------------------------------------


def _csv_text(csv_bytes: bytes) -> str:
    """Bytes -> text. "utf-8-sig" is UTF-8 that also quietly drops the
    invisible marker (a "BOM") Windows-flavored CSV files often start with --
    otherwise your first column name would come out as "\\ufeffGift Import ID"."""
    return csv_bytes.decode("utf-8-sig")


def query(query_id: int) -> list:
    """Run a saved query and return its rows as a list of dicts, one per row,
    keyed by column name:

        [{"Gift Import ID": "01244-545-0000310108", "Gift Amount": "$25,000.00", ...}, ...]

    Every value is text (that's all a CSV knows). Use query_to_dataframe() if
    you want pandas to work out which columns are numbers and dates.
    """
    reader = csv.DictReader(io.StringIO(_csv_text(run_query_csv(query_id))))
    return client.PrettyList(reader)  # a list that displays readably


def _to_dataframe(csv_bytes: bytes):
    try:
        import pandas as pd
    except ImportError as error:
        raise ImportError(
            "This needs pandas. Install it with `pip install pandas`."
        ) from error
    return pd.read_csv(io.StringIO(_csv_text(csv_bytes)))


def query_to_dataframe(query_id: int):
    """Run a saved query and return the results as a pandas DataFrame."""
    return _to_dataframe(run_query_csv(query_id))


def save_query(query_id: int, path) -> Path:
    """Run a saved query and save the results to a CSV file. Returns the path
    it saved to. Handy for scheduled jobs:

        skycart.save_query(80140, "exports/athletic_gifts.csv")

    Folders in the path are created if they don't exist yet.
    """
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(run_query_csv(query_id))
    _say(f"Saved to {path.resolve()}")
    return path


# --- Picking a query from a menu ------------------------------------------


def query_table_text(queries: list, numbered: bool = True, max_rows: int | None = MAX_ROWS_SHOWN) -> str:
    """Lay queries out as a table, grouped by category with a line between
    each group, and return it as text.

    numbered=True adds a # column for picking from a menu. max_rows stops a
    huge list from flooding the screen (None means show them all).

    Rich draws the table. We have it write into a string (io.StringIO acts
    like a file that lives in memory) instead of straight to the screen, so
    the same table works in print(), in a terminal, and in Jupyter.
    """
    from rich.console import Console
    from rich.table import Table

    shown = queries if max_rows is None else queries[:max_rows]

    title = "1 query" if len(queries) == 1 else f"{len(queries):,} queries"
    table = Table(title=title, title_justify="left")
    if numbered:
        table.add_column("#", justify="right")
    table.add_column("Category")
    table.add_column("Name")
    table.add_column("Records", justify="right")
    table.add_column("Last run")
    table.add_column("Made by")
    table.add_column("ID", justify="right")

    previous_category = None
    for number, q in enumerate(shown, start=1):
        category = q.get("category") or "(no category)"

        # Only write the category name on the first row of each group, with a
        # dividing line above it -- much easier to scan than repeating it.
        if category != previous_category:
            if previous_category is not None:
                table.add_section()
            category_cell = category
        else:
            category_cell = ""
        previous_category = category

        row = [
            category_cell,
            q.get("name") or "",
            f"{q.get('num_records'):,}" if q.get("num_records") is not None else "",
            (q.get("date_last_run") or "")[:10],  # just the date part
            q.get("added_by") or "",
            str(q.get("id")),
        ]
        if numbered:
            row.insert(0, str(number))
        table.add_row(*row)

    # Use the terminal's width; in Jupyter there's no terminal, so use 120.
    width = shutil.get_terminal_size(fallback=(120, 24)).columns
    # force_jupyter=False: in a notebook, Rich would otherwise skip our string
    # and draw straight into the notebook itself.
    # color_system=None: plain text only, no hidden color/bold codes, so the
    # table reads the same in a notebook, a terminal, or a log file.
    console = Console(file=io.StringIO(), width=width, force_jupyter=False, color_system=None)
    console.print(table)
    text = console.file.getvalue().rstrip()

    if len(shown) < len(queries):
        text += f"\nShowing the first {len(shown)} of {len(queries):,}. Search to narrow it down."
    return text


def print_query_table(queries: list, numbered: bool = True, max_rows: int | None = MAX_ROWS_SHOWN) -> None:
    print(query_table_text(queries, numbered=numbered, max_rows=max_rows))


def pick_query(all_queries: bool = False) -> dict | None:
    """A menu for choosing a query. Returns that query's record (use its
    ["id"] to run it), or None if you cancel.

    Shows the queries you made, unless you pass all_queries=True.

    It starts by asking what you're looking for, so you don't have to scroll
    through hundreds of queries. Then, at the prompt, you can:
    - type a number from the # column to pick that query
    - type words to search again (matches names and categories)
    - type "all" to see everything
    - press Enter on an empty line to cancel

    Questionary and pick are nicer arrow-key menus, but they need a real
    terminal and don't work inside Jupyter. Plain input() works everywhere.
    """
    everything = list_queries(all_queries=all_queries)
    print(f"You can run {len(everything):,} queries.")

    search_text = input("Type part of a query's name or category (or press Enter to see them all): ").strip()
    showing = find_queries(search_text, all_queries) if search_text else everything

    while True:
        if showing:
            print_query_table(showing)
        else:
            print(f"No queries match '{search_text}'.")

        answer = input("Type a # to pick, words to search again, 'all' to see everything, or Enter to cancel: ").strip()

        if answer == "":
            return None

        if answer.isdigit() and 1 <= int(answer) <= len(showing):
            return showing[int(answer) - 1]

        if answer.lower() == "all":
            showing = everything
        else:
            search_text = answer
            showing = find_queries(search_text, all_queries)


def browse_queries(all_queries: bool = False):
    """Pick a query from a menu, run it, optionally save it as a CSV, and get
    the results back as a DataFrame:

        df = skycart.browse_queries()
        df = skycart.browse_queries(all_queries=True)   # everyone's queries

    Returns None if you cancel.
    """
    chosen = pick_query(all_queries=all_queries)
    if chosen is None:
        print("No query picked.")
        return None

    csv_path = input(
        "Also save it as a CSV? Type a file name (like gifts.csv), or press Enter to skip: "
    ).strip()

    _say(f"You picked '{chosen['name']}'")
    csv_bytes = run_query_csv(chosen["id"])

    if csv_path:
        path = Path(csv_path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(csv_bytes)
        _say(f"Saved to {path.resolve()}")

    df = _to_dataframe(csv_bytes)
    _say(f"Loaded {len(df)} rows into a DataFrame")
    return df
