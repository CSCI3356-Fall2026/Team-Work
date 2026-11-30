# The Heights — BC social app starter

A Django project with a screenshot-inspired landing page and Google OAuth sign-in restricted to verified Boston College Google Workspace accounts (`@bc.edu`). Credentials are entered on Google’s website; this app does not collect passwords.

All campus pages require login. Home supports feed posts, Marketplace supports student listings, and Messages supports private and group conversations. Connections supports friend requests, Profile supports student profiles, and Events supports event management and RSVPs. Clubs & Communities supports club pages, membership, and officer roles (the club directory is still in progress; see **Clubs & Communities** below).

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

## Architecture

The Heights is a single server-rendered Django project. It has no separate frontend build and no JavaScript framework. Each request goes from Django's URL router to a function-based view, which reads or writes models through the ORM and renders an HTML template.

```text
Browser ──► campusconnect/urls.py ──► social/urls.py ──► social/views.py ──► templates/social/*.html
                                                              │    ▲
                                                 social/oauth.py   social/forms.py
                                                              ▼
                                                     social/models.py ──► SQLite (db.sqlite3)
                                                                       └► MEDIA_ROOT (uploaded photos)
```

### Project layout

| Path | Role |
| --- | --- |
| `campusconnect/` | Project configuration: `settings.py` (installed apps, SQLite database, media paths, `LOGIN_URL`), the root `urls.py`, and the ASGI/WSGI entry points. The root URLconf mounts the admin at `/admin/`, delegates everything else to `social.urls`, and serves `/media/` only when `DEBUG=True`. |
| `social/` | The one Django app, which holds all features. |
| `social/urls.py` | Maps every route to a view. Home and the `communities/` directory (still a placeholder) share one generic `page` view. |
| `social/views.py` | Function-based views for the feed, marketplace, and messaging. All campus views use `@login_required`. Views that change data use `@require_POST` or `@require_http_methods`, and multi-step writes run inside `transaction.atomic`. |
| `social/oauth.py` | Google OAuth sign-in, the callback, and sign-out. `views.py` re-exports these views, so `urls.py` references them all through `views`. |
| `social/forms.py` | `PostForm` (supports uploading multiple images), `CommentForm`, and the `ListingForm` ModelForm, including the image type, size, and dimension checks. |
| `social/models.py` | The data model (see below). |
| `social/templates/social/` | Django templates arranged in an inheritance chain (see below). |
| `social/static/social/` | Plain CSS split by feature (`styles.css`, `feed.css`, `marketplace.css`, `messages.css`) plus static images. |
| `social/tests.py` | Tests for authentication (with Google mocked), the feed, the marketplace, and messaging. Run them with `python manage.py test social`. |

### Authentication

Users authenticate only through Google OAuth; the project has no username/password login. `google_login` creates a one-time `state`, a nonce, and a PKCE verifier, stores them in the session, and redirects to Google. `google_callback` exchanges the authorization code, verifies the ID token, and enforces the `@bc.edu` and `hd=bc.edu` rules. It then gets or creates a Django `User` keyed on Google's subject ID, updates the user's `Profile` picture, and starts a standard Django session. After that, Django's built-in auth middleware and `@login_required` (which redirects to `LOGIN_URL = "landing"`) protect every campus page. The **Configure Google OAuth** section below covers setup and the security details.

### Data model

All models use Django's built-in `User` (`settings.AUTH_USER_MODEL`).

```text
User ─1:1─ Profile                 (Google profile picture URL)
User ─1:N─ Post ─1:N─ PostImage    (feed posts with optional photos)
           Post ─1:N─ Comment ─N:1─ User
User ─1:N─ Listing                 (marketplace items; seller = User)
Listing ─1:N─ Conversation         (optional link; SET_NULL so threads survive deletion)
Conversation ─1:N─ ConversationMember ─N:1─ User
Conversation ─1:N─ Message ─N:1─ User (sender)
Club ─1:N─ ClubMembership ─N:1─ User   (role: member or officer)
Club ─1:N─ Event                  (optional host club; SET_NULL so events survive deletion)
```

- **Feed:** `Post`, `PostImage`, and `Comment` back the Home page.
- **Marketplace:** `Listing` stores the title, price, category, description, photo, seller, and sold status. Only the seller can edit it, mark it sold, or delete it.
- **Messaging:** a `Conversation` has members through `ConversationMember`, so direct and group threads share one model, and it holds `Message` rows. A conversation started from a listing keeps a nullable link to that listing and sets `is_marketplace=True`; the flag stays set if the listing is later deleted, so the thread stays in the Marketplace inbox tab. The view helpers `_conversation_queryset` and `_listing_conversation` restrict users to conversations they belong to and reuse the existing buyer–seller thread for a listing.
- **Clubs:** `Club` stores the name (unique, case-insensitive), category, description, interest tags, meeting info, contact email, and an optional banner. `ClubMembership` links a `User` to a `Club` with a `role` of `member` or `officer`. `Event.club` is an optional link to the host club. See **Clubs & Communities** below.

### Templates

```text
base.html                    shared <html>/<head> document shell
├── landing.html             public sign-in page
└── app_base.html            signed-in layout: sidebar navigation + content area
    ├── home.html            feed (uses includes/post_card.html)
    ├── messages.html, conversation.html, new_conversation.html
    ├── marketplace_base.html   marketplace header, search, and category filters
    │   └── marketplace.html, listing_detail.html, listing_form.html
    └── clubs_base.html      loads marketplace, events, profile, and clubs CSS
        ├── club_detail.html (uses includes/club_member.html, includes/event_card.html)
        ├── club_form.html, club_confirm_delete.html
        └── TODO: clubs.html  club directory
```

The view helper `app_context` supplies each signed-in page with its title, heading, and intro text, and marks the active sidebar item.

### Storage

- **Database:** SQLite at `db.sqlite3`. The schema lives in `social/migrations/`, so run `python manage.py migrate` after pulling.
- **Migration conflicts:** when two branches each add a migration with the same number, `migrate` fails with "Conflicting migrations detected; multiple leaf nodes". Pages may then crash with errors like `no such column`. Run `python manage.py makemigrations --merge`, commit the generated merge file, and run `migrate` again. `0015_merge_0014_clubs_0014_conversation_is_marketplace` is an example.
- **Uploaded media:** post images and listing photos are saved under `MEDIA_ROOT` (`media/`) and served at `/media/` only in development. When a listing's photo is replaced or the listing is deleted, the old file is removed after the database transaction commits, so a rolled-back write never deletes a photo that is still in use.
- **Production:** move to a production database, persistent media storage, and environment-based settings (see **Next Django steps** and the deployment notes below).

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

The inbox has two tabs, **Messages** and **Marketplace** (`?tab=messages` or
`?tab=marketplace`), split by `Conversation.is_marketplace`. Each tab has its own
unread badge, and search only covers the current tab. A marketplace thread whose
listing was deleted shows a "Listing removed" tag, and its header reads
"Marketplace message" instead of "Direct message".

## Clubs & Communities

Students can start a club, join or leave clubs, and run them as officers. All club
code lives under `# --- Clubs ---` at the bottom of `social/views.py` and
`social/tests.py`, with routes under `communities/` in `social/urls.py`.

### Routes

| URL | Name | Method | Who |
| --- | --- | --- | --- |
| `communities/` | `communities` | GET | TODO: club directory (still the placeholder `page` view) |
| `communities/new/` | `club_create` | GET/POST | Any student; the creator becomes the first officer |
| `communities/<club_id>/` | `club_detail` | GET | Any student |
| `communities/<club_id>/edit/` | `club_edit` | GET/POST | Officers |
| `communities/<club_id>/delete/` | `club_delete` | GET confirm, POST delete | Officers |
| `communities/<club_id>/join/` | `club_join` | POST | Any student; joining twice does nothing |
| `communities/<club_id>/leave/` | `club_leave` | POST | Members and officers |
| `communities/<club_id>/members/<user_id>/role/` | `club_member_role` | POST `role=officer` or `role=member` | Officers |

### Rules

- Officer-only views look the club up with `officer_club(user, club_id)`, which
  returns a 404 for anyone else, the same way events and listings hide edit pages from non-owners.
- A club always has at least one officer. The last officer cannot leave or be made a
  member (`is_last_officer`); they must promote someone first or delete the club.
- Deleting a club deletes its memberships and banner, but keeps its events with `club` cleared.
- `ClubForm` limits tags to `Profile.INTERESTS` (six at most) and validates banners
  with the same `validate_photo` check as listings. A replaced banner is deleted
  after the transaction commits.

### Useful lookups

- A user's clubs: `user.club_memberships.select_related("club")`; each row has `club` and `role`.
- A club's members: `club.memberships`; officers are `club.memberships.filter(role=ClubMembership.Role.OFFICER)`.
- Is someone an officer: `club.is_officer(user)`.
- A club's events: `club.events`. The `Event.club` field and its migration (`0014_clubs`, merged with the messaging branch in `0015_merge_…`) already exist.

### TODO

- [ ] **Club directory** at `communities/`: replace the placeholder with a view and
  `clubs.html` (extending `clubs_base.html`) that lists club cards with member
  counts, search, a category filter, a "My clubs" filter, pagination, and a
  "Start a club" link to `club_create`. Remove the `communities` entry from the generic `page` view.
- [ ] **Clubs on profiles**: show each person's clubs, with officer roles marked, on
  `profile.html` and person profiles.
- [ ] **Host club on events**: add an optional club dropdown to `EventForm` limited
  to clubs where the user is an officer, and show "Hosted by <club>" with a link on
  `event_detail.html` and `includes/event_card.html`. No migration is needed.
- [ ] Tests for the items above, in `ClubTests` or a new class under `# --- Clubs ---`.
- [ ] Update this section and the summary at the top of the README when done.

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
