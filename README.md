# SewaLink

**SewaLink** is a simplified handyman service platform built with Django 5, SQLite, and standard Django templates with HTML, CSS, and vanilla JavaScript.

## Scope

Implemented features:
- **Custom User Model** (`accounts.User`) with a `role` field (`CUSTOMER` or `HANDYMAN`), a unique `mobile_number`, `profile_photo`, and `address_text`
- **HandymanProfile** (`accounts.HandymanProfile`) linked 1-to-1 with `User`, storing `skills`, `hourly_rate`, `location`, `latitude`, `longitude`, and `is_available`
- **HandymanDocument** (`accounts.HandymanDocument`) storing verification documents uploaded during handyman signup
- **Multi-step signup wizard**:
  - Step 1 (`/signup/`) chooses Customer or Handyman, collects a unique mobile number, and requires the Terms of Service
  - Handyman flow: general details (including password) ? map address ? documents ? review (`/signup/handyman/.../`)
  - Customer flow: general details (including password) ? map address ? review (`/signup/customer/.../`)
  - Progress indicator, Back/Next controls, validation on every step, and session-based guards that block skipped steps
  - Changing role clears any data already entered for the previous role
- **ServiceRequest** (`services.ServiceRequest`) created by customers with `title`, optional `skill_type`, `description`, `location_text`, `latitude`, `longitude`, `preferred_date`, `status` (`OPEN` / `ASSIGNED` / `COMPLETED`), and nullable `assigned_handyman`
- **Geolocation & Maps (Leaflet + OpenStreetMap)**:
  - `ServiceRequest` detail page (`/requests/<id>/`) displays an OpenStreetMap marker at the request's coordinates
  - Handyman dashboard (`/`) displays all filtered `OPEN` requests (plus the handyman's coordinates, if set) on a Leaflet map
  - Python Haversine distance calculation (`services/geo.py`) sorts `OPEN` requests nearest-first from the handyman's coordinates
  - Skill type filter (`?skill=...`) on the handyman dashboard filters both the request list and map markers
- **Light / dark theme toggle** in the navigation bar, with the choice saved in the browser and the system preference used as the default
- **Core Web Flows**:
  - Sign up through the wizard, then log in / log out as a Customer or Handyman
  - Handyman profile editor (`/accounts/profile/`)
  - Customer request creation (`/requests/new/`)
  - One-click handyman request acceptance (`/requests/<id>/accept/`) setting `status` to `ASSIGNED` and `assigned_handyman` to the accepting handyman
  - Mark assigned requests as `COMPLETED` (`/requests/<id>/complete/`)

Deferred features:
- Email verification and SMS OTP
- Bidding / quoting system
- Real-time updates / WebSockets / chat
- Payment integration

## Project Structure

```text
handymen/
├── accounts/
│   ├── migrations/
│   ├── admin.py
│   ├── apps.py
│   ├── forms.py
│   ├── models.py          # User, HandymanProfile, HandymanDocument
│   ├── signals.py         # Auto-create HandymanProfile for handymen
│   ├── tests.py
│   ├── urls.py
│   ├── signup_urls.py     # /signup/ wizard routes
│   └── views.py
├── services/
│   ├── migrations/
│   ├── admin.py
│   ├── forms.py
│   ├── geo.py             # Haversine distance calculation
│   ├── models.py          # ServiceRequest
│   ├── tests.py
│   ├── urls.py
│   └── views.py           # home, request_detail, create_request, accept_request, complete_request
├── sewalink/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── static/
│   ├── css/style.css
│   └── js/main.js
├── templates/
│   ├── base.html
│   ├── accounts/
│   │   ├── login.html
│   │   ├── profile.html
│   │   ├── register.html
│   │   ├── signup_base.html
│   │   └── signup/
│   │       ├── start.html
│   │       ├── general.html
│   │       ├── address.html
│   │       ├── documents.html
│   │       └── overview.html
│   └── services/
│       ├── create_request.html
│       ├── home.html
│       └── request_detail.html
├── media/                 # Uploaded profile photos and documents (created at runtime)
├── manage.py
├── requirements.txt
└── README.md
```

## Setup & Running Locally

1. **Create and activate a virtual environment**

   On Windows (PowerShell):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   On macOS / Linux:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Apply database migrations**

   ```bash
   python manage.py migrate
   ```

4. **Create an admin user (optional)**

   ```bash
   python manage.py createsuperuser
   ```

5. **Run the development server**

   ```bash
   python manage.py runserver
   ```

   Open `http://127.0.0.1:8000/` in your browser.

## Signup Wizard Notes

The signup flow lives at `/signup/` and replaces the old single-page registration form.
`/accounts/register/` now redirects to the wizard for backwards compatibility.

Wizard routes:

| Step | Customer | Handyman |
| --- | --- | --- |
| 1. Account | `/signup/` | `/signup/` |
| 2. Details | `/signup/customer/general/` | `/signup/handyman/general/` |
| 3. Address | `/signup/customer/address/` | `/signup/handyman/address/` |
| 4. Documents | — | `/signup/handyman/documents/` |
| 5. Review | `/signup/customer/overview/` | `/signup/handyman/overview/` |

Step data is kept in the Django session (`signup_role`, `signup_mobile`, `signup_general`,
`signup_location`, `signup_documents`). Visiting a later step without completing the earlier
ones redirects back to the missing step, and switching role clears previously entered data.

Uploaded photos and documents are stored under `MEDIA_ROOT` (`media/` by default) while the
wizard is in progress. During development Django serves these files at `/media/`.

### Passwords and verification

The wizard collects a password (`password1`/`password2`) on the details step and sets a normal
usable password on the new account. After the review step the user is logged in automatically.

Email verification and SMS OTP are still intentionally out of scope for this version.

## Running Tests

```bash
python manage.py test
```
