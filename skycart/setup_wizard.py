"""skycart.setup(): asks for your Blackbaud credentials and saves them in a
.env file for you, for people who'd rather not create one by hand.

    import skycart
    skycart.setup()          # in a notebook
    python -m skycart setup  # in a terminal

Is this safe? It is, if it follows these rules (it does):

- Secrets are typed at a hidden prompt (getpass), never passed as arguments
  like skycart.setup(secret="...") -- notebooks save the code in every cell
  in the .ipynb file, so a secret typed into a cell would end up in that
  file, and maybe in git.
- Secrets are never printed back.
- By default the file goes in ~/.skycart/.env -- your home folder, outside
  every project, so it can't get committed to git by accident. (Skycart
  always looks there; see config.py.)
- The file is made readable by your user account only (chmod 600), the same
  as the saved login in tokens.json.
"""

import os
from getpass import getpass
from pathlib import Path

from . import config

DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"
APPS_PAGE = "https://developer.blackbaud.com/skyapi/apps"


def _ask(prompt: str, secret: bool = False) -> str:
    """Ask until we get a non-empty answer. getpass() is like input() but
    doesn't show what you type -- it works in terminals and in Jupyter."""
    while True:
        answer = (getpass(prompt) if secret else input(prompt)).strip()
        if answer:
            return answer
        print("  This one is required -- please paste it in.")


def setup(env_path=None) -> Path:
    """Ask for your Blackbaud SKY API credentials and save them to a .env
    file. Returns the path it saved to.

    Saves to ~/.skycart/.env unless you give a different env_path, e.g.
    skycart.setup(".env") to save into the current folder instead. If you do
    that, make sure .env is in that project's .gitignore.
    """
    path = Path(env_path).expanduser() if env_path else config.user_env_path()

    print("Skycart setup: let's save your Blackbaud SKY API credentials.")
    print("You need 3 values from Blackbaud's developer site. This walks you")
    print("through where each one is. Keep that site open in another tab.\n")

    if path.exists():
        replace = input(f"{path} already exists. Replace it? (y/N): ").strip().lower()
        if replace != "y":
            print("OK, nothing changed.")
            return path

    print("STEP 1 of 3: Client ID and Client secret")
    print(f"  1. Go to {APPS_PAGE} and sign in.")
    print("  2. Click your application. (No application yet? Create one there first.)")
    print("  3. The Client ID and Client secret are both on your application's page.")
    print("     The secret may be hidden until you click to show it.\n")
    client_id = _ask("Paste your Client ID: ")
    client_secret = _ask("Paste your Client secret (it stays hidden as you paste): ", secret=True)

    print("\nSTEP 2 of 3: Subscription key")
    print("  This one is NOT on your application's page. It belongs to your")
    print("  developer account:")
    print("  1. Open your developer account menu and go to My subscriptions.")
    print("  2. Copy the Primary access key.\n")
    subscription_key = _ask("Paste your Primary access key (it stays hidden): ", secret=True)

    print("\nSTEP 3 of 3: Redirect URI")
    print("  This is where Blackbaud sends you back after you log in. It must be")
    print("  listed, exactly, under Redirect URIs on your application's page.")
    print(f"  If you're not sure, use the default and add {DEFAULT_REDIRECT_URI}")
    print("  to your application.\n")
    redirect_uri = input(
        f"Redirect URI (press Enter for {DEFAULT_REDIRECT_URI}): "
    ).strip() or DEFAULT_REDIRECT_URI

    values = {
        "BB_CLIENT_ID": client_id,
        "BB_CLIENT_SECRET": client_secret,
        "BB_SUBSCRIPTION_KEY": subscription_key,
        "BB_REDIRECT_URI": redirect_uri,
    }

    lines = ["# Written by skycart.setup(). Keep this file private -- never commit it."]
    for name, value in values.items():
        lines.append(f"{name}={value}")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)  # only your user account can read it

    # Also set them for the Python session that's running right now, so you
    # can go straight to skycart.login() without restarting your notebook.
    os.environ.update(values)

    print(f"\nSaved to {path}")
    print("(The folder starts with a dot, so it's hidden. On a Mac, press")
    print(" Cmd + Shift + . in Finder to see it.)\n")
    print("Next step: skycart.login()  (or `python -m skycart login` in a terminal)")
    print("If login works but you get errors getting data, your organization's")
    print("Raiser's Edge admin may need to connect your application first, in")
    print("Control panel > Applications.")
    return path
