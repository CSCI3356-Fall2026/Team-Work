# The Heights documentation proposals

**Status:** Pre Delivery 5's Completion


|
| Local configuration | After **Run locally** | **Configure Google OAuth** says `.env` files are ignored. The project loads a root `.env`, and values in it override the shell environment. |
| Campus features and access | After **Architecture** | Update the project layout, authentication flow, and **Next Django steps** to reflect the existing connections, profiles, and events. **Clubs & Communities** remains a placeholder. Add `Connection`, `Event`, and `EventRSVP` to the model overview. |
| Campus integrations | After **Events campus map** | Update the introduction to distinguish signed-in campus pages from the public shuttle JSON endpoint. |
| Development checks and smoke test | After **Run locally** | Update the existing test descriptions. The suite exercises signed-in behavior with Django test sessions, and a live OAuth callback requires a browser smoke test. |
| Troubleshooting | Near the end of the README | Use the same loopback host and callback URI throughout the setup instructions. |

## Local configuration

Run commands from the repository root with your Python virtual environment active. Use the settings below for local development. Environment variables can come from the shell or a `.env` file beside `manage.py`. When both define the same variable, `.env` wins. Keep local secrets in the ignored `.env` file or your shell environment. [Django settings](campusconnect/settings.py) · [Git ignore rules](.gitignore)

| Variable | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_CLIENT_ID` | Empty | Google OAuth web application client ID. Required for campus sign-in. |
| `GOOGLE_CLIENT_SECRET` | Empty | Secret that pairs with the OAuth client ID. Required for campus sign-in. |
| `GOOGLE_REDIRECT_URI` | `http://127.0.0.1:8000/auth/google/callback/` | Callback registered on the same Google OAuth client. Match the scheme, host, port, path, and trailing slash. |
| `DJANGO_SECRET_KEY` | Built-in development value | Django signing key. Supply a unique secret in any deployed environment. |

The landing page and Django checks work without Google credentials. Browser sign-in requires the OAuth client and a verified BC Google Workspace account. The checked-in settings enable debug mode, allow the loopback hosts `127.0.0.1` and `localhost`, and store application data in `db.sqlite3` and uploads in `media/`.  [OAuth views](social/oauth.py) · [Project URL configuration](campusconnect/urls.py) · [Django settings](campusconnect/settings.py)

## Campus features and access

| Page | Behavior |
| --- | --- |
| **Profile** (`/profile/`) | After Google sign-in, students with incomplete profiles go to `/profile/edit/`. Class year and major are required to finish setup. **Save draft** preserves form answers across sessions. Add an optional profile photo when submitting the form. |
| **Connections** (`/connections/`) | Search students by name, email, or major. Suggestions use shared majors or class year. Students can send, accept, decline, or cancel requests and remove accepted connections. An accepted connection unlocks additional details on the other student's profile, including their email, bio, interests, recent posts, and listings. |
| **Campus Events** (`/events/`) | Browse **Suggested for you**, **Upcoming**, **My events**, **Going & interested**, and **Past events**. Suggestions include upcoming events with at least one matching profile interest. Choose **Upcoming** to browse across interests. Event times use Boston time. Organizers can edit or delete their own events. Students can choose Going, Interested, or Not going, and can update or remove their own RSVP. |
| **Home Feed** (`/home/`) | Browse posts and events together. Search feed content, filter by interest or hashtag, and use event categories to narrow results to events and posts linked to matching events. |
| **Clubs & Communities** (`/communities/`) | Placeholder page accessible from the sidebar. |

`Profile` stores onboarding and interests, `Connection` stores the relationship between two users, and `EventRSVP` connects one user to one `Event`. Each user has at most one RSVP per event. Event edits preserve RSVPs, and deleting an event removes its RSVPs. [Routes](social/urls.py) · [Views](social/views.py) · [Profile completion middleware](social/middleware.py) · [Models](social/models.py) · [Forms](social/forms.py)

## Campus integrations

| Integration | Where it runs | Expected behavior |
| --- | --- | --- |
| BC Dining | Django on the Home Feed | Reads BC's dining-hours feed and caches successful results for five minutes. Featured dining hours can show as unknown when the source is unavailable. [Dining integration](social/dining.py) |
| BC TransLoc | Django on the Home Feed and shuttle endpoint | Displays supported routes, stops, and arrival estimates. Route data is cached for 60 seconds, and arrival data for 15 seconds. Out-of-service routes return an empty arrivals list. [Shuttle integration](social/shuttles.py) |
| OpenFreeMap | Browser on Home and Campus Events | MapLibre renders the campus map using network-loaded tiles and WebGL. Event markers use the curated location list. [Map script](social/static/social/js/events-map.js) · [Event locations](social/locations.py) |

### Shuttle JSON endpoint

The `/api/shuttles/` route is accessible without signing in. Use `GET` for read requests. Both `route` and `stop` must be present and nonempty to request arrivals. Use IDs from the route-list response. [Route configuration](social/urls.py) · [Shuttle view](social/views.py#L1059)

| Request or condition | HTTP status | JSON fields |
| --- | --- | --- |
| `GET /api/shuttles/` or either parameter omitted | `200` | `routes`. Each route has `id`, `name`, `running`, and `stops`. |
| Both IDs supplied and the stop belongs to the route | `200` | `route` and `arrivals`. Each arrival has `label`, `timestamp`, `live`, `arriving`, and `vehicle_id`. |
| Either ID cannot be parsed as an integer, or the stop does not belong to the route | `400` | `error` |
| Route ID is unknown | `404` | `error` |
| Upstream request fails or a handled response-parsing error occurs | `503` | `error` |

## Development checks and smoke test

From the repository root, after installing `requirements.txt`, run the following commands before submitting a change. [Django tests](social/tests.py) · [Migrations](social/migrations/)

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test social
```

| Command | Expected result |
| --- | --- |
| `check` | No Django system check issues. |
| `makemigrations --check --dry-run` | No model changes missing a migration. |
| `test social` | The app suite passes against Django's test database. It covers profile setup, connections, marketplace, messaging, events, and feed discovery. |

The suite uses Django test sessions for authenticated workflows. Some tests render Home and may contact live campus services. The root scripts `test_routes.py` and `test_transloc.py` make live HTTP requests and are standalone diagnostics. Use the app-scoped test command for the Django suite. [Django tests](social/tests.py) · [Route diagnostic](test_routes.py) · [TransLoc diagnostic](test_transloc.py)

### Verify sign-in and account permissions in a browser

1. Apply migrations with `python manage.py migrate` and start the server with `python manage.py runserver`.
2. Open `http://127.0.0.1:8000/` and sign in with a verified BC account that has a new local profile. Expect the profile setup form at `/profile/edit/`.
3. Submit a class year and major. Expect the Home Feed. Sign out and back in to confirm the completed profile goes directly to Home.
4. With two configured BC test accounts, create an event with one account and RSVP with the other. Confirm the attendee can change their RSVP and the event creator can edit the event.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| The landing page says Google login is unconfigured | Check `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in the shell and in the root `.env`, then restart Django. |
| Google reports a redirect URI mismatch | Compare `GOOGLE_REDIRECT_URI` and the client's authorized redirect URI character by character. Start the flow on the matching host, such as `127.0.0.1`. |
| A signed-in student keeps reaching profile setup | Submit the form with a valid class year and major. **Save draft** stores answers for later completion. |
| The map is blank or an event marker is missing | Check network access and WebGL first. For a single missing marker, confirm that the event uses a mapped location and is included in the current Events filters. |
| Django reports a missing table or column after pulling | Run `python manage.py showmigrations social` to inspect applied migrations, then `python manage.py migrate` against your local database. |
| Shuttle arrivals are empty | Confirm the selected route is running. Choose a stop on that route and retry after the 15-second arrival cache expires. |

[Settings](campusconnect/settings.py) · [OAuth](social/oauth.py) · [Views](social/views.py) · [Event locations](social/locations.py) · [Shuttle integration](social/shuttles.py)
