# The Heights — BC social app starter

A Django project with a screenshot-inspired landing/sign-in page. The sign-in form is a visual demo only. It does **not** authenticate users or validate BC credentials. Do not enter a real password.

Other pages (Home, Connections, Marketplace, Communities & Clubs, Events, Profile) are routed in `social/urls.py` but their templates aren't built yet.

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

1. Replace the demo form with Django authentication or your institution's approved SSO integration. Never collect BC account passwords in a custom form.
2. Add models for profiles, connections, listings, clubs, and events in `social/models.py` (or split into dedicated apps as features grow).
3. Replace the placeholder sections with database-backed views, forms, and templates.
4. Move `SECRET_KEY`, `DEBUG`, and hosts to environment-based production settings before deployment.

## Where Bootstrap helps

Bootstrap's `container`, `row`, `col-lg-6`, spacing utilities, `form-control`, `btn`, `card`, and responsive navbar can replace much of the custom layout and form CSS. Keep a short stylesheet for the maroon overlay, typography, and photo treatment to match the mockup. This version uses plain CSS so the layout is easy to learn and customize.

## Photo credit

“Gasson Hall in Spring” by BCLicious, [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Gasson_Hall_in_Spring.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Displayed with a maroon CSS overlay and cropped responsively. The concept and wording are an unofficial student project, not a Boston College sign-in service. Demo statistics are illustrative.
