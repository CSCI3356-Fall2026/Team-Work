# The Heights — BC social app starter

A Django project with a screenshot-inspired landing page and Google OAuth sign-in restricted to verified Boston College Google Workspace accounts (`@bc.edu`). Credentials are entered on Google’s website; this app does not collect passwords.

Signed-in students can browse the campus feed, trade on Marketplace, send private or group messages, connect with other students, and create or RSVP to events. **Clubs & Communities** includes a searchable club directory, membership and officer management, club memberships on profiles, and club hosts on events. The shuttle JSON endpoint is public.

## Run locally

Requires Python 3.11+ (Django 5.2+). On macOS/Linux use `python3` if `python` isn't found.

```bash
python -m venv venv
# Windows PowerShell: .\venv\Scripts\Activate.ps1
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Visit http://127.0.0.1:8000/. No build step is needed. In Django, `social/templates/social/` contains HTML templates, `social/static/social/css/` contains CSS, and `social/static/social/img/` contains the campus photo. `social/urls.py` maps each route to `social/views.py`. `base.html` owns shared document markup and `landing.html` is the landing page.

### Local configuration

Set variables in the shell or in a `.env` file beside `manage.py`. For each variable present in both places, the `.env` value takes precedence. The landing page and Django checks work without OAuth credentials. [Django settings](campusconnect/settings.py)

| Variable | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_CLIENT_ID` | Empty | OAuth web application client ID. Required for campus sign-in. |
| `GOOGLE_CLIENT_SECRET` | Empty | Secret paired with the OAuth client ID. Required for campus sign-in. |
| `GOOGLE_REDIRECT_URI` | `http://127.0.0.1:8000/auth/google/callback/` | Match the scheme, host, port, path, and trailing slash registered with Google. |
| `DJANGO_SECRET_KEY` | Built-in development value | Django signing key. Required when debug mode is off. |
| `DJANGO_DEBUG` | `true` | Set to `false` for deployment. This also turns on secure session and CSRF cookies. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Empty | Comma-separated origins, such as `https://example.com`. Set it when a proxy handles HTTPS, or forms return a 403 error. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated hosts the app may be served from. |

Keep secrets in your shell or the ignored `.env` file. [Ignore rules](.gitignore)

### Development checks

From the repository root with your virtual environment active, run the following checks.

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test social
```

The first two commands should report no system check issues and no migration changes. The app suite uses Django test sessions and a test database. Some Home Feed tests can reach out to campus services. The root-level `test_routes.py` and `test_transloc.py` scripts are standalone live HTTP diagnostics. [App suite](social/tests.py) · [Route diagnostic](test_routes.py) · [TransLoc diagnostic](test_transloc.py)

### Browser smoke test

1. Configure Google OAuth, apply migrations, and start the local server.
2. Open `http://127.0.0.1:8000/` and sign in with a verified BC account that has a new local profile. Expect to land at `/profile/edit/`.
3. Submit a class year and major. Expect the Home Feed. Sign out and in again to confirm that completed profiles go directly to Home.
4. With two BC test accounts, create a club as the first account. Join it as the second account and check that **My clubs** and each account's profile show the membership. The first account should have the **Officer** label.
5. Publish an event with the club selected as host. Open the host link from the card and event details. As the second account, check that the club is absent from the event form choices, then RSVP to the first account's event and change the response.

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
| `campusconnect/` | Project configuration: `settings.py` (installed apps, SQLite database, media paths, `LOGIN_URL`), the root `urls.py`, and the ASGI/WSGI entry points. The root URLconf mounts the admin at `/admin/`, serves uploaded images at `/media/` for signed-in users, and delegates app routes to `social.urls`. |
| `social/` | The one Django app, which holds all features. |
| `social/urls.py` | Maps routes to their views, including a dedicated club directory at `/communities/`. |
| `social/views.py` | Function-based views for the feed, profile, connections, marketplace, messaging, events, clubs, and the shuttle endpoint. Signed-in views use `@login_required`. Multi-step writes can use `transaction.atomic`. |
| `social/oauth.py` | Google OAuth sign-in, the callback, and sign-out. `views.py` re-exports these views, so `urls.py` references them all through `views`. |
| `social/reports.py` | Views for reporting content and viewing your own reports. |
| `social/forms.py` | Forms for posts, comments, listings, profiles, events, and clubs. Includes image type, size, and dimension checks. |
| `social/models.py` | The data model (see below). |
| `social/templates/social/` | Django templates arranged in an inheritance chain (see below). |
| `social/static/social/` | Plain CSS split by feature (`styles.css`, `feed.css`, `marketplace.css`, `messages.css`) plus static images. |
| `social/tests.py` | Tests for profile setup, connections, marketplace, messaging, events, feed discovery, and clubs. Run them with `python manage.py test social`. |

### Authentication

Students authenticate through Google OAuth. `google_login` creates a one-time `state`, a nonce, and a PKCE verifier, stores them in the session, and redirects to Google. `google_callback` exchanges the authorization code, verifies the ID token, and enforces the `@bc.edu` and `hd=bc.edu` rules. It then gets or creates a Django `User` keyed on Google's subject ID, updates the user's `Profile` picture, and starts a standard Django session. `@login_required` redirects anonymous visitors to the landing page. `ProfileCompletionMiddleware` sends authenticated students with incomplete profiles to profile setup when they visit campus pages. [OAuth views](social/oauth.py) · [Profile middleware](social/middleware.py)

### Data model

All models use Django's built-in `User` (`settings.AUTH_USER_MODEL`).

```text
User ─1:1─ Profile                 (onboarding, interests, and avatar)
User ─1:N─ Connection ─N:1─ User   (pending or accepted)
User ─1:N─ Post ─1:N─ PostImage    (feed posts with optional photos)
           Post ─1:N─ Comment ─N:1─ User
User ─1:N─ Listing                 (marketplace items; seller = User)
Listing ─1:N─ Conversation         (optional link; SET_NULL so threads survive deletion)
Conversation ─1:N─ ConversationMember ─N:1─ User
Conversation ─1:N─ Message ─N:1─ User (sender)
Club ─1:N─ ClubMembership ─N:1─ User   (role: member or officer)
User ─1:N─ Event                   (organizer)
Club ─1:N─ Event                   (optional host club; SET_NULL so events survive deletion)
Event ─1:N─ EventRSVP ─N:1─ User    (one RSVP per user and event)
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
        └── clubs.html      searchable club directory
```

The view helper `app_context` supplies each signed-in page with its title, heading, and intro text, and marks the active sidebar item.

### Storage

- **Database:** SQLite at `db.sqlite3`. The schema lives in `social/migrations/`, so run `python manage.py migrate` after pulling.
- **Migration conflicts:** when two branches each add a migration with the same number, `migrate` fails with "Conflicting migrations detected; multiple leaf nodes". Pages may then crash with errors like `no such column`. Run `python manage.py makemigrations --merge`, commit the generated merge file, and run `migrate` again. `0015_merge_0014_clubs_0014_conversation_is_marketplace` is an example.
- **Uploaded media:** post images and listing photos are saved under `MEDIA_ROOT` (`media/`) and served at `/media/` for signed-in users. When a listing's photo is replaced or the listing is deleted, the old file is removed after the database transaction commits, so a rolled-back write never deletes a photo that is still in use.
- **Production:** configure a production database, persistent media storage, and static asset serving together with the deployment settings below.

## Campus features and access

| Page | Behavior |
| --- | --- |
| **Home Feed** (`/home/`) | Browse posts and events together. Search feed content or filter by interest, hashtag, and event category. The category filter includes events and posts linked to matching events. |
| **Profile** (`/profile/`) | Class year and major are required to finish setup. **Save draft** preserves form answers across sessions. A photo is optional and can be uploaded when submitting the form. Profiles show club memberships and officer roles. |
| **Connections** (`/connections/`) | Search by name, email, or major. Suggestions use shared majors or class year. Students can send, accept, decline, or cancel requests and remove accepted connections. An accepted connection unlocks additional profile details, including bio, interests, recent posts, and listings. |
| **Campus Events** (`/events/`) | **Suggested for you** shows upcoming events that match at least one profile interest. **Upcoming** shows events across interests. Other views include **My events**, **Going & interested**, and **Past events**. Only the organizer can edit or delete an event. Students can add, update, or remove their own RSVP. Edits preserve RSVPs and deleting an event removes them. Event times use Boston time. |

[Routes](social/urls.py) · [Views](social/views.py) · [Models](social/models.py)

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

Open **http://127.0.0.1:8000/** using the same host as the redirect URI. If using a root `.env`, follow the precedence described under **Local configuration**.

The backend verifies Google’s ID token signature, audience, issuer, expiry, and nonce. It requires `email_verified=true`, an exact `@bc.edu` email suffix, and `hd=bc.edu`. The `hd` parameter on the login screen is only a hint; the server enforces the restriction. Users are identified by Google’s immutable subject ID, not their email address. OAuth state expires after ten minutes and is consumed once; PKCE protects the authorization-code exchange. Tokens are not persisted.

Successful login creates a Django session. Students go to `/profile/edit/` to finish onboarding or directly to `/home/` if their profile is complete. Sign-out uses a CSRF-protected POST. Non-BC accounts return to the landing page with an error. BC organizational policy may require administrator approval for the OAuth client.

For deployment, register your HTTPS callback URI, set `GOOGLE_REDIRECT_URI` accordingly, and provide `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false`, `DJANGO_ALLOWED_HOSTS`, and `DJANGO_CSRF_TRUSTED_ORIGINS`. Run `python manage.py collectstatic`, then configure the host to serve `staticfiles/` at `/static/`. Django serves uploaded images at `/media/` with debug mode off. Set `DJANGO_MEDIA_ROOT` to an absolute path on a persistent disk to preserve uploads across deployments. A live OAuth check needs your own configured client and a BC test account.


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

Open **Clubs & Communities** to browse the directory. Search names, descriptions,
meeting information, or interest tags. Combine search with a category and **My clubs**
to find clubs you belong to. The directory lists 12 clubs per page and shows the
total membership count on each card. Select **Start a club** to create one.

Club pages show the roster and upcoming events. Students can join or leave, and
officers manage club details and roles. Your own profile and other students' profiles
show linked club memberships, with **Officer** marked where applicable.

When creating or editing an event, use **Host club** to select a club where you
are an officer. The club name links back to the club page from event cards and
the event detail. Events without a club display the organizer as host. If the
organizer later loses officer status, editing defaults to keeping the existing
host, and a replacement must be a club where the organizer is an officer.

The club views and tests are under `# --- Clubs ---`. [Routes](social/urls.py) · [Views](social/views.py) · [Forms](social/forms.py) · [Tests](social/tests.py)

### Routes

| URL | Name | Method | Who |
| --- | --- | --- | --- |
| `communities/` | `communities` | GET | Any student with a completed profile |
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
- A club's events: `club.events`. The nullable host field is defined in migration `0014_clubs`.

## Reporting and moderation

Students can report posts, comments, listings, events, clubs, profiles, and messages
they can see, up to 10 per day. **My reports** on the profile page shows the status of each
one. Reported students are never told who reported them.

Each report saves a copy of the reported text, so it can still be reviewed after the author edits
or deletes it. Staff with permission to change reports review them at `/admin/social/report/`:

| Action | Result |
| --- | --- |
| **Dismiss** | Closes the report with no action. |
| **Mark as action taken** | Closes the report, for example after suspending the account from **Users**. |
| **Remove the reported content** | Deletes the content and closes every open report about it. Also needs delete permission for that content. |

Posts, comments, listings, and events from suspended accounts are hidden until the account is reactivated.
From **Users**, only superusers can edit staff accounts or change permissions. Don't give moderators
permission to change groups, since that would let them add permissions to their own.

### Cooldowns

| Action | Limit |
| --- | --- |
| Feed posts | One every 60 seconds |
| Comments and messages | One every 15 seconds, shared |
| Marketplace listings | One every 5 minutes, four per day |

Run `python manage.py test social.test_moderation` for the related tests.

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

## Campus integrations

| Integration | Where it runs | Behavior |
| --- | --- | --- |
| BC Dining | Django, for the Home Feed | Caches the dining-hours feed for five minutes. Featured dining hours can display as unknown when the feed is unavailable. [Dining integration](social/dining.py) |
| BC TransLoc | Django, for the Home Feed and shuttle endpoint | Caches route data for 60 seconds and arrival data for 15 seconds. Routes that are out of service return an empty arrivals list. [Shuttle integration](social/shuttles.py) |

### Shuttle JSON endpoint

Use `GET /api/shuttles/`. The endpoint is public. Supply both `route` and `stop` for arrival estimates, using IDs from the route list. [Shuttle view](social/views.py)

| Request or condition | Status | JSON response |
| --- | --- | --- |
| Either parameter is empty or omitted | `200` | `routes`, with `id`, `name`, `running`, and `stops` for each route |
| Both IDs are valid and the stop belongs to the route | `200` | `route` and `arrivals`, with `label`, `timestamp`, `live`, `arriving`, and `vehicle_id` for each estimate |
| An ID is nonnumeric, or the stop does not belong to the route | `400` | `error` |
| Route ID is unknown | `404` | `error` |
| The upstream request fails or a handled parsing error occurs | `503` | `error` |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Google login is unconfigured | Check the client ID and secret in the shell and root `.env`, then restart Django. |
| Google reports a redirect URI mismatch | Compare `GOOGLE_REDIRECT_URI` and the authorized redirect URI character by character. Start the flow on the matching host. |
| A signed-in student keeps reaching profile setup | Submit a valid class year and major. **Save draft** stores answers for later completion. |
| **Suggested for you** is empty | Browse **Upcoming** or save a profile interest that matches a tag on an upcoming event. |
| A club is missing from **Host club** | Check that you are an officer of that club. The club page shows your membership role. |
| The campus map is blank or an event marker is missing | Check network access and WebGL. For an individual marker, check the event's location and the current Events filters. |
| A table or column is missing after pulling | Inspect `python manage.py showmigrations social`, then run `python manage.py migrate` against your local database. |
| There are no shuttle arrivals | Check that the route is running and the stop belongs to that route. Retry after the 15-second arrival cache expires. |
