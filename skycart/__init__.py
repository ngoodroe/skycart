"""Skycart: a small Python client for Blackbaud's Raiser's Edge NXT SKY API.

    import skycart

    skycart.setup()                                   # once, saves your credentials
    skycart.login()                                   # once, opens your browser
    skycart.get("/constituent/v1/constituents/280")   # any endpoint, as JSON
    skycart.get_prospect_status("280")                # named helpers
    skycart.to_dataframe(skycart.get_all("/constituent/v1/constituents", limit=100))
    skycart.browse_queries()                          # pick a saved query, run it

See README.md for setup.
"""

from .auth import login, run_login_flow
from .client import SkyAPIError, get, get_all, post, request, to_dataframe
from .endpoints import (
    get_constituent,
    get_fundraiser_assignments,
    get_head_of_household,
    get_prospect_status,
    get_prospect_statuses,
    get_relationships,
    lookup_person,
    search_constituents,
)
from .queries import (
    browse_queries,
    get_query_job,
    list_queries,
    pick_query,
    query,
    query_to_dataframe,
    run_query_csv,
    save_query,
    start_query,
    wait_for_query_job,
)
from .setup_wizard import setup

__version__ = "0.2.0"

__all__ = [
    # setting up and logging in
    "setup",
    "login",
    "run_login_flow",
    # general-purpose calls
    "get",
    "post",
    "get_all",
    "request",
    "to_dataframe",
    "SkyAPIError",
    # named endpoint helpers
    "get_constituent",
    "search_constituents",
    "lookup_person",
    "get_relationships",
    "get_head_of_household",
    "get_prospect_status",
    "get_prospect_statuses",
    "get_fundraiser_assignments",
    # saved queries
    "list_queries",
    "pick_query",
    "browse_queries",
    "query",
    "query_to_dataframe",
    "save_query",
    "run_query_csv",
    "start_query",
    "get_query_job",
    "wait_for_query_job",
]
