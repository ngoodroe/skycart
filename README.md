# Skycart

**A small Python client for Blackbaud's SKY API, built for Jupyter notebooks.**

Raiser's Edge NXT holds a lot of data that its built-in queries and exports
can't reach. Prospect status is a good example: RE will tell you someone is in
*Cultivation*, but not that they've been sitting there for 224 days. The SKY API
has that data. The hard part is getting connected: OAuth2 logins, expiring
tokens, subscription keys, paging, rate limits.

Skycart handles all of that, so a notebook cell can just ask for data:

```python
import skycart

skycart.login()                          # once -- opens your browser

skycart.get_prospect_status("280")
# {'constituent_id': '280', 'status': 'Cultivation',
#  'start': '2026-03-02T00:00:00', 'days_elapsed': 224, 'comments': None}
```

It's deliberately small (a handful of short files) and commented so you can read
exactly what it does with your credentials before you run it.

---

## 1. Install

Python 3.10 or newer.

```bash
pip install "skycart[pandas] @ git+https://github.com/ngoodroe/skycart.git"
```

The `[pandas]` part is optional. It adds pandas so you can turn results into
DataFrames with `skycart.to_dataframe()`. Leave it off for plain scripts:

```bash
pip install git+https://github.com/ngoodroe/skycart.git
```

## 2. Get Blackbaud credentials

Skycart needs three values from a Blackbaud SKY API app, which you (or your
organization's Blackbaud admin) create at the
[SKY API developer dashboard](https://developer.blackbaud.com/skyapi/apps):

1. Create an app (or use an existing one).
2. Register a **redirect URI** of `http://localhost:8765/callback`. This must
   match exactly, including the port. See `BB_REDIRECT_URI` below if you need
   a different port.
3. From that app, note down:
   - **Client ID**
   - **Client secret**
   - **Subscription key**. This is separate from the client ID and secret.
     It's tied to your Blackbaud developer account, not the individual app.
     Find it under *My subscriptions*.

Your app also has to be connected to your organization's environment before it
can read real data. In RE NXT, an admin does this under *Control panel →
Applications*.

## 3. Configure

The easy way: let Skycart ask you for them.

```python
import skycart
skycart.setup()
```

Or from a terminal: `python -m skycart setup`

The secrets are typed at a hidden prompt, so they never end up in your
notebook. Skycart saves them to `~/.skycart/.env`, in your home folder and
outside every project, so they can't be committed to git by accident. Only
your user account can read that file.

**Or by hand:** create a file named `.env` in the folder you'll run your notebook from (or any
folder above it):

```
BB_CLIENT_ID=your-client-id
BB_CLIENT_SECRET=your-client-secret
BB_SUBSCRIPTION_KEY=your-subscription-key
BB_REDIRECT_URI=http://localhost:8765/callback
```

There's a copy of this in [`.env.example`](.env.example). `BB_REDIRECT_URI` is
optional if you're using the default port.

If both exist, the project `.env` wins, and `~/.skycart/.env` fills in
anything it's missing.

**Never commit `.env` to git.** Add it to your `.gitignore`.

## 4. Log in (one time)

```python
import skycart
skycart.login()
```

Or from a terminal: `python -m skycart login` (plain `python -m skycart` works too)

This opens your browser to Blackbaud's approval screen. Approve it and
Blackbaud redirects back to a tiny web server Skycart runs for a moment on your
machine. You'll see:

```
Success! Tokens saved to /Users/you/.skycart/tokens.json
```

From then on Skycart refreshes your access automatically, so you only log in
again if that saved login eventually expires (Skycart will tell you when).

**Running in Docker, on a remote Jupyter server, or in Colab?** Your browser
can't reach Skycart's little web server there, so use
`skycart.login(paste=True)` (or `python -m skycart --paste`). After approving,
your browser lands on a localhost page that won't load. That's expected. Copy
the whole URL from the address bar and paste it into the prompt.

**Keep `~/.skycart/tokens.json` private.** Anyone with that file can act as you
against the SKY API. It lives in your home folder, outside your projects, so it
can't get committed by accident. Set `SKYCART_TOKEN_CACHE` to store it
somewhere else.

## 5. Use it

### Any endpoint

Find what you want in the
[SKY API reference](https://developer.blackbaud.com/skyapi/products/renxt) and
pass its path:

```python
skycart.get("/constituent/v1/constituents/280")
skycart.get("/constituent/v1/constituents/280/relationships")
skycart.post("/some/endpoint", json={"field": "value"})
```

`get()` and `post()` return plain Python data (dicts and lists). If Blackbaud
answers with an error, you get a `skycart.SkyAPIError` that includes
Blackbaud's own message and a `.status_code`.

### Lists, with paging handled

SKY list endpoints come back one page at a time. `get_all()` follows the pages
and gives you one list. `limit` stops early, so you don't accidentally pull
your whole database while exploring:

```python
constituents = skycart.get_all("/constituent/v1/constituents", limit=200)
```

### Straight into pandas

```python
df = skycart.to_dataframe(constituents)
```

Nested fields are flattened into columns. For example, `address.city`.

### Named helpers

| Function | What it gets you |
| --- | --- |
| `skycart.get_constituent(id)` | One constituent record |
| `skycart.search_constituents(text)` | Search by name, email, or lookup ID. Add `include_non_constituents=True` to search non-constituent records too |
| `skycart.lookup_person(text)` | Search and print a friendly summary: head of household if there's one match, alumni class years if there are several. If nothing matches, it searches non-constituents (turn that off with `include_non_constituents=False`) |
| `skycart.get_relationships(id)` | Everyone a constituent is related to |
| `skycart.get_head_of_household(id)` | `(is_hoh, hoh_id, hoh_name)`: who heads this constituent's household |
| `skycart.get_prospect_status(id)` | Current prospect status and **days in status** |
| `skycart.get_prospect_statuses(ids)` | The same for a whole list (one call each) |
| `skycart.get_fundraiser_assignments(id)` | A gift officer's assigned portfolio |

Putting them together, here's a portfolio sorted by who's been stuck the
longest:

```python
assignments = skycart.get_fundraiser_assignments("123")
ids = [a["constituent_id"] for a in assignments]

statuses = skycart.to_dataframe(skycart.get_prospect_statuses(ids))
statuses.sort_values("days_elapsed", ascending=False)
```

There's a runnable version in
[`examples/quickstart.ipynb`](examples/quickstart.ipynb).

### Finding people

`lookup_person()` is for poking around in a notebook. It prints what it finds:

```python
skycart.lookup_person("Mary Branno")
# I found Mary Branno
#  Their bio_id: 12345
# Is Mary Branno the head of household? No
# Their head of household is John Branno (ID: 199920)
```

It also returns the matching records, so you can keep working with them. When
you just want the data without the printing, use the pieces it's built from:

```python
people = skycart.search_constituents("Branno", include_non_constituents=True)

is_hoh, hoh_id, hoh_name = skycart.get_head_of_household(people[0]["id"])
if not is_hoh:
    print(f"Head of household: {hoh_name} ({hoh_id})")
```

### Saved queries

Run any saved Raiser's Edge NXT query you have permission to run:

```python
skycart.list_queries()                      # what you can run (my_queries_only=True for yours)
skycart.query_to_dataframe(80140)           # run one -> pandas DataFrame
skycart.save_query(80140, "gifts.csv")      # run one -> CSV file
skycart.query(80140)                        # run one -> list of dicts, no pandas needed
```

Or pick from a menu. Type a number to choose, or words to filter by name:

```python
df = skycart.browse_queries()   # pick, run, optionally save a CSV, get a DataFrame
q = skycart.pick_query()        # just pick; returns the query's record
```

Blackbaud runs queries as a background job, so Skycart starts the job, checks
on it until it's finished, and then downloads the results. Big queries can
take a few minutes. It tells you what it's doing as it goes:

```
[2026-12-04 10:06:00] Starting query 80140...
[2026-12-04 10:06:01] Blackbaud accepted it. Job ID: 410eeb4d-945f-...
[2026-12-04 10:06:03] Query is Pending... checking again in 2 seconds
[2026-12-04 10:06:07] Query finished in 6 seconds: 2621 rows (AthleticGifts.csv)
[2026-12-04 10:06:07] Downloading the results file...
[2026-12-04 10:06:08] Downloaded 293 KB
[2026-12-04 10:06:08] Saved to /Users/you/exports/gifts.csv
```

It checks quickly at first, then every 30 seconds for long-running queries.
To turn the messages off (errors still show):

```python
skycart.queries.SHOW_PROGRESS = False
```

### From a terminal, or on a schedule

```bash
python -m skycart queries                        # list them
python -m skycart query                          # pick one from a menu, save as CSV
python -m skycart query 80140 --out gifts.csv    # no questions asked
```

The last one is meant for scheduled jobs. Here's a cron entry that saves a
query every weekday at 6am (`crontab -e` to edit yours):

```
0 6 * * 1-5  /path/to/your/venv/bin/python -m skycart query 80140 --out /path/to/exports/gifts.csv >> /path/to/skycart.log 2>&1
```

Or from your own script, which is the better fit if you need to do more with
the data afterwards:

```python
import skycart
df = skycart.query_to_dataframe(80140)
# ...clean it up, save it, load it into a database...
```

Things to know for scheduled jobs:

- **Use full paths.** cron runs from your home folder, not your project. It
  won't find a project `.env`, which is a good reason to use `skycart.setup()`:
  `~/.skycart/.env` is found from anywhere.
- **Log in once by hand first** (`python -m skycart login`) as the same user
  the job runs as. After that, Skycart refreshes the login by itself. Blackbaud's
  saved logins do eventually expire if they go unused for a long time. If that
  happens the job fails with a message telling you to log in again.
- **On a server with no browser**, use `python -m skycart login --paste`, or
  log in on your own computer and copy `~/.skycart/tokens.json` over (keep it
  private).
- **Run one job at a time.** Blackbaud swaps in a new refresh token each time
  the login is refreshed, so two jobs refreshing at the same moment can trip
  over each other.

### Rate limits

Blackbaud limits how fast you can call the API. If you go over, Skycart waits
the amount of time Blackbaud asks for and tries again, so a loop over a few
hundred constituents just runs a little slower instead of crashing. Keep an
eye on your daily quota for big loops.

## 6. Add your own endpoint helpers

Every named helper in [`skycart/endpoints.py`](skycart/endpoints.py) is a few
lines long. Copy one, change the path, and you're done:

```python
def get_gift(gift_id: str) -> dict:
    """One gift record."""
    return client.get(f"/gift/v1/gifts/{gift_id}")
```

Add it to the imports in `skycart/__init__.py` so `skycart.get_gift(...)` works.
You never need to think about tokens or headers. `client.get` handles them.

## How it's put together

```
skycart/
  config.py        reads .env, knows Blackbaud's URLs and where the login is saved
  auth.py          the OAuth2 login, saving tokens, refreshing them when they expire
  client.py        get / post / get_all / to_dataframe, plus retries for 401 and 429
  endpoints.py     small named helpers: constituents, search, relationships, prospects
  queries.py       run saved RE queries, list them, pick one from a menu
  setup_wizard.py  skycart.setup(): asks for your credentials, writes the .env
  __main__.py      the `python -m skycart ...` terminal commands
```

## Working on Skycart itself

```bash
git clone https://github.com/ngoodroe/skycart.git
cd skycart
pip install -e ".[dev]"   # -e: your edits take effect without reinstalling
pytest                    # offline tests, no Blackbaud account needed
```

## Real-world example

[Job Checker](https://github.com/ngoodroe/bbdevdays-2026-job-checker), my
BBDevDays 2026 project, reads constituent employment data from the SKY API and
checks it against the public web using small AI models that run entirely on
your own computer.

---

Built by [Nathan Goodroe](https://www.linkedin.com/in/nathan-goodroe/), a
nonprofit data person who got tired of not being able to get the data out. If
you're working on something in Raiser's Edge and want help, or want to build
something together, [get in touch](https://minecartdata.com/#contact).

Skycart isn't affiliated with or endorsed by Blackbaud. Raiser's Edge NXT and
SKY API are Blackbaud trademarks. MIT licensed.
