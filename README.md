# The Heights — BC social app starter

A Django project with a screenshot-inspired landing page and Google OAuth sign-in restricted to verified Boston College Google Workspace accounts (`@bc.edu`). Credentials are entered on Google’s website; this app does not collect passwords.

Home, Connections, Marketplace, Communities & Clubs, Events, and Profile require login and currently show placeholder content.

## Run locally

Requires Python 3.10+ (Django 5.2+). On macOS/Linux use `python3` if `python` isn't found.

```bash
python -m venv venv
# Windows PowerShell: .\venv\Scripts\Activate.ps1
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Visit http://127.0.0.1:8000/. No build step is needed. In Django, `social/templates/social/` contains HTML templates, `social/static/social/css/` contains CSS, and `social/static/social/img/` contains the campus photo. `social/urls.py` maps each route to `social/views.py`. `base.html` owns shared document markup and `landing.html` is the landing page.

## Next Django steps

1. Configure Google OAuth as described below.
2. Add models for profiles, connections, listings, clubs, and events in `social/models.py` (or split into dedicated apps as features grow).
3. Replace the placeholder sections with database-backed views, forms, and templates.
4. Move `SECRET_KEY`, `DEBUG`, and hosts to environment-based production settings before deployment.

## Where Bootstrap helps

Bootstrap's `container`, `row`, `col-lg-6`, spacing utilities, `form-control`, `btn`, `card`, and responsive navbar can replace much of the custom layout and form CSS. Keep a short stylesheet for the maroon overlay, typography, and photo treatment to match the mockup. This version uses plain CSS so the layout is easy to learn and customize.

## Photo credit

“Gasson Hall in Spring” by BCLicious, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Gasson_Hall_in_Spring.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Displayed with a maroon CSS overlay and cropped responsively. The concept and wording are an unofficial student project, not a Boston College sign-in service. Demo statistics are illustrative.

## Configure Google OAuth

Create an OAuth client in the Google Cloud Console with application type **Web application**. Configure the consent screen and add BC test users if the app is in testing mode (or configure it as internal if your BC organization permits that).

Add this exact **Authorized redirect URI**:

```text
http://127.0.0.1:8000/auth/google/callback/
```

Set these environment variables in the terminal before starting Django:

```bash
export GOOGLE_CLIENT_ID="your-client-id.apps.googleusercontent.com"
export GOOGLE_CLIENT_SECRET="your-client-secret"
export GOOGLE_REDIRECT_URI="http://127.0.0.1:8000/auth/google/callback/"
source .venv/bin/activate  # or venv/bin/activate if that is your environment
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open **http://127.0.0.1:8000/** using the same host as the redirect URI. Environment variables are read directly; `.env` files are not automatically loaded. Never commit the client secret.

The backend verifies Google’s ID token signature, audience, issuer, expiry, and nonce. It requires `email_verified=true`, an exact `@bc.edu` email suffix, and `hd=bc.edu`. The `hd` parameter on the login screen is only a hint; the server enforces the restriction. Users are identified by Google’s immutable subject ID, not their email address. OAuth state expires after ten minutes and is consumed once; PKCE protects the authorization-code exchange. Tokens are not persisted.

Successful login creates a Django session and redirects to `/home/`. Sign-out uses a CSRF-protected POST. Non-BC accounts return to the landing page with an error. BC organizational policy may require administrator approval for the OAuth client.

For deployment, register your HTTPS callback URI, set `GOOGLE_REDIRECT_URI` accordingly, provide `DJANGO_SECRET_KEY`, disable `DEBUG`, configure `ALLOWED_HOSTS`, and enable secure session/CSRF cookies.

Run the mocked authentication tests with `python manage.py test social`. Real Google login requires your own configured OAuth client.
