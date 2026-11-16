# The Heights — BC social app starter

A Django project with a screenshot-inspired landing page and Google OAuth sign-in restricted to verified Boston College Google Workspace accounts (`@bc.edu`). Credentials are entered on Google’s website; this app does not collect passwords.

All campus pages require login. Home supports feed posts, Marketplace supports student listings, and Messages supports private and group conversations. Connections supports friend requests, Profile supports student profiles, and Events supports event management and RSVPs. Communities & Clubs currently shows placeholder content.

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
2. Add models for connections, clubs, and events in `social/models.py` (or split into dedicated apps as features grow).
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


## Marketplace

Visit `/marketplace/` after signing in. Students can post a title, nonnegative price,
category, description, and required photo; browse available items newest first;
search titles and descriptions; and filter by category. Listing detail pages show
the item and seller. Only the seller can edit, delete, or mark an item as sold.
Sold items disappear from browsing, search, and buyer detail pages; sellers can
still access their own sold detail page by its URL.

Buyers can contact a seller from any listing: **Message seller** on a marketplace
card jumps to the listing's message box, prefilled with a short "is this still
available?" note. Sending it opens a private buyer–seller conversation linked to
that listing; messaging the same seller about the same item again continues the
existing thread. Sellers cannot message their own listings, sold listings no longer
accept new conversations, and existing threads survive if the listing is sold or
deleted.

Run `python manage.py migrate` before using the marketplace. Photos use the existing
`MEDIA_ROOT` / `MEDIA_URL` configuration, with JPEG, PNG, and WebP uploads limited
to 5 MB and 20 megapixels. Django serves media locally with `DEBUG=True`; configure
persistent media storage and serving for deployment. Replacing or deleting a
listing removes its old photo after the database transaction commits.

Run marketplace acceptance and permission tests with `python manage.py test social`.


## Messaging

Open **Messages** from the sidebar to view conversations or search message text,
conversation titles, listing titles, and participant email addresses. Start a
conversation by entering one or more registered campus account email addresses
separated by commas; an optional title names group conversations. Conversations
started from a marketplace listing show the item at the top of the thread and as a
tag in the inbox. Only conversation members can view or send messages.

## Events campus map

The events list includes a 3D Boston College campus map using MapLibre GL JS and
[OpenFreeMap](https://openfreemap.org/quick_start/). No API key is required.
The map needs an internet connection and a browser with WebGL support. Event
locations come from the curated dropdown in `social/locations.py`. Markers group
events at each location, with links to event details. The events map follows the
selected filters; the home map shows upcoming events. Older unrecognized locations
need to be updated through the event editor before they appear on a map.

Browser assets are checked into Django static files. To refresh them after changing
MapLibre (use Node.js 22 or newer):

```bash
npm ci
npm run build:maps
```
