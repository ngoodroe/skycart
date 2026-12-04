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

    skycart.list_queries()        # every query you're allowed to run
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
import time
from datetime import datetime
from pathlib import Path

import requests

from . import client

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


def list_queries(my_queries_only: bool = False) -> list:
    """Every saved query you're allowed to run. Each one looks like:

        {
          "id": 78526,
          "name": "10-8 PM Trip List",
          "type": "Constituent",
          "category": "NG Queries",
          "num_records": 1277,
          "date_last_run": "2025-10-08T00:00:00",
          "can_execute": True,
          ...
        }

    Pass my_queries_only=True for just the ones you created.

    Paging: this endpoint is different from most SKY endpoints. Instead of a
    "value" list and a "next_link", it sends a "queries" list plus "count"
    (the total). So we can't use client.get_all() -- we ask for the next page
    with `offset` ourselves until we have them all.
    """
    queries = []
    while True:
        page = client.get(
            "/query/queries",
            params={
                "product": PRODUCT,
                "module": MODULE,
                "my_queries_only": str(my_queries_only).lower(),
                "offset": len(queries),
            },
        )
        page_of_queries = page.get("queries", [])
        queries.extend(page_of_queries)

        # Stop when we have them all, or if a page came back empty (so a
        # surprise from the API can never make this loop forever).
        if len(queries) >= page.get("count", 0) or not page_of_queries:
            break

    # Only keep queries you can actually run, sorted by name.
    runnable = [q for q in queries if q.get("can_execute", True)]
    return sorted(runnable, key=lambda q: (q.get("name") or "").lower())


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
    return list(reader)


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


def print_query_table(queries: list) -> None:
    """Print queries as a numbered table. Uses Rich, which looks nice both in
    a terminal and in a Jupyter notebook."""
    from rich.console import Console
    from rich.table import Table

    table = Table(title=f"{len(queries)} queries")
    table.add_column("#", justify="right")
    table.add_column("Name")
    table.add_column("Type")
    table.add_column("Category")
    table.add_column("Records", justify="right")
    table.add_column("Last run")
    table.add_column("ID", justify="right")

    for number, q in enumerate(queries, start=1):
        table.add_row(
            str(number),
            q.get("name") or "",
            q.get("type") or "",
            q.get("category") or "",
            str(q.get("num_records") or ""),
            (q.get("date_last_run") or "")[:10],  # just the date part
            str(q.get("id")),
        )

    Console().print(table)


def pick_query(my_queries_only: bool = False) -> dict | None:
    """Show a menu of the queries you can run and let you choose one. Returns
    that query's record (use its ["id"] to run it), or None if you cancel.

    At the prompt you can:
    - type a number from the # column to pick that query
    - type any words to narrow the list to names containing them
    - type "all" to see the full list again
    - press Enter on an empty line to cancel

    Questionary and pick are nicer arrow-key menus, but they need a real
    terminal and don't work inside Jupyter. Plain input() works everywhere.
    """
    all_queries = list_queries(my_queries_only=my_queries_only)
    showing = all_queries

    while True:
        print_query_table(showing)
        answer = input(
            "Type a # to pick, words to filter, 'all' to reset, or Enter to cancel: "
        ).strip()

        if answer == "":
            return None

        if answer.isdigit() and 1 <= int(answer) <= len(showing):
            return showing[int(answer) - 1]

        if answer.lower() == "all":
            showing = all_queries
            continue

        matches = [q for q in all_queries if answer.lower() in (q.get("name") or "").lower()]
        if matches:
            showing = matches
        else:
            print(f"No query names contain '{answer}'. Try again.")


def browse_queries(my_queries_only: bool = False):
    """Pick a query from a menu, run it, optionally save it as a CSV, and get
    the results back as a DataFrame:

        df = skycart.browse_queries()

    Returns None if you cancel.
    """
    chosen = pick_query(my_queries_only=my_queries_only)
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
