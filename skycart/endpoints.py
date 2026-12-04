"""Named helpers for specific SKY API endpoints.

Each one is a small function that calls client.get() / client.get_all() with
the right path. They're useful on their own, but they're also meant as
templates: when you find an endpoint you want in Blackbaud's API reference
(https://developer.blackbaud.com/skyapi/products/renxt), copy one of these,
change the path, and add it to __init__.py.
"""

from . import client
from .client import SkyAPIError


def get_constituent(constituent_id: str) -> dict:
    """One constituent record: name, address, email, lookup ID, and so on."""
    return client.get(f"/constituent/v1/constituents/{constituent_id}")


def search_constituents(
    search_text: str,
    limit: int | None = None,
    include_non_constituents: bool = False,
) -> list:
    """Search constituents by name, email, or lookup ID -- the same kind of
    search as the box at the top of Raiser's Edge NXT.

    Set include_non_constituents=True to also search non-constituent records
    (for example, a spouse who was added as a relationship but never got their
    own constituent record).

    We pass search_text through `params` instead of gluing it onto the URL, so
    requests handles spaces, apostrophes, and "&" in names for us.
    """
    params = {"search_text": search_text}
    if include_non_constituents:
        params["include_non_constituents"] = "true"

    return client.get_all("/constituent/v1/constituents/search", params=params, limit=limit)


def get_relationships(constituent_id: str) -> list:
    """Everyone a constituent is related to: spouse, children, employer, and
    so on. Each relationship looks something like:

        {
          "relation_id": "199920",      # the OTHER person's constituent ID
          "name": "Mary Branno",
          "type": "Spouse",
          "is_spouse": True,
          "is_constituent_head_of_household": False,
          ...
        }
    """
    return client.get_all(f"/constituent/v1/constituents/{constituent_id}/relationships")


def get_head_of_household(constituent_id: str):
    """Work out who the head of household is for a constituent.

    Returns three things: (is_head_of_household, head_of_household_id, head_of_household_name)

        is_hoh, hoh_id, hoh_name = skycart.get_head_of_household("280")

    The rules:
    - Find their spouse relationship. If they're marked as the head of
      household on it, it's them.
    - If they have a spouse and they're NOT marked as head of household, the
      spouse is.
    - No spouse at all? They're their own head of household.

    When the answer is the constituent themselves, the name comes back as
    None (you already know who they are).
    """
    for relationship in get_relationships(constituent_id):
        if relationship.get("is_spouse"):
            is_hoh = bool(relationship.get("is_constituent_head_of_household"))
            if is_hoh:
                return True, constituent_id, None
            else:
                return False, relationship.get("relation_id"), relationship.get("name")

    # No spouse found -> constituent is their own Head of Household
    return True, constituent_id, None


def _class_year(name: str) -> str | None:
    """Alumni names in RE end with their class year, like "Paul J. Hogg 1997".
    Return that year, or None if the name doesn't end in 4 digits."""
    name = name or ""
    if len(name) >= 4 and name[-4:].isdigit():
        return name[-4:]
    return None


def lookup_person(search_text: str, include_non_constituents: bool = True) -> list:
    """Search for someone and print a friendly summary -- the interactive
    version of search_constituents(), made for poking around in a notebook.

    - Exactly one match: prints their name, lookup ID, and head of household.
    - Several matches: prints each one, pointing out alumni and their class year.
    - No matches: if include_non_constituents is True (the default), searches
      again including non-constituent records. Pass False to skip that.

    It also returns the list of matching records, so you can keep using them:

        people = skycart.lookup_person("Mary Branno")
        people = skycart.lookup_person("Mary Branno", include_non_constituents=False)
    """
    results = search_constituents(search_text)

    if len(results) == 0 and include_non_constituents:
        print("I couldn't find anyone with a name like that. Let me try searching deeper.")
        results = search_constituents(search_text, include_non_constituents=True)

    if len(results) == 0:
        print("No results found!")

    elif len(results) == 1:
        person = results[0]
        print(f"I found {person.get('name')} \n Their bio_id: {person.get('lookup_id')}")
        try:
            is_hoh, hoh_id, hoh_name = get_head_of_household(person.get("id"))
        except SkyAPIError as error:
            # Non-constituent records may not have relationships to look up.
            print(f"(Couldn't check their head of household: {error.status_code})")
        else:
            print(f"Is {person.get('name')} the head of household? {'Yes' if is_hoh else 'No'}")
            if not is_hoh:
                print(f"Their head of household is {hoh_name} (ID: {hoh_id})")

    else:
        print(f"There were {len(results)} results. Here they are: \n")
        for each in results:
            name = each.get("name") or ""
            year = _class_year(name)
            print(f"{name}: {each.get('lookup_id')}{f' - Alumni class of {year}' if year else ''}")

    return results


def get_prospect_status(constituent_id: str) -> dict:
    """A constituent's current prospect status, including how long they've
    been in it. Blackbaud sends back:

        {
          "constituent_id": "280",
          "status": "Cultivation",
          "start": "2026-03-02T00:00:00",
          "days_elapsed": 224,          # days in the current status
          "comments": "..."
        }

    days_elapsed is something RE queries can't easily give you -- this is one of
    the main reasons Skycart exists.
    """
    return client.get(f"/constituent/v1/constituents/{constituent_id}/prospectstatus")


def get_prospect_statuses(constituent_ids: list) -> list:
    """Prospect status for a whole list of constituents (say, one gift officer's
    portfolio). Blackbaud has no bulk version of this endpoint, so this is one
    API call per constituent.

    Constituents with no prospect status get a row with status None instead of
    stopping the whole loop. Pass the result to skycart.to_dataframe().
    """
    results = []
    for constituent_id in constituent_ids:
        try:
            results.append(get_prospect_status(constituent_id))
        except SkyAPIError as error:
            if error.status_code != 404:
                raise
            results.append({"constituent_id": str(constituent_id), "status": None})
    return results


def get_fundraiser_assignments(fundraiser_id: str) -> list:
    """Everyone assigned to a fundraiser (gift officer) -- their portfolio.
    The fundraiser ID is that fundraiser's own constituent system record ID."""
    return client.get_all(f"/fundraising/v1/fundraisers/{fundraiser_id}/assignments")

