# ShelfFolio

A platform where business owners create an account, manage their products, variants and prices,
pick a storefront template and publish a shareable link.

- **Create an account:** `/signup/` (business name, email, contact number, password,
  confirm password, business type: Services, E-commerce, Food & Beverage, or Others with a
  description).
- **Manage products:** the owner area at `/owner/` (everything below). Each business sees only its own data.
- **Pick a template and publish:** `/owner/publish/`. Publishing gives a link like
  `http://127.0.0.1:8000/shelffolio/your-business/`. Until a business is published, only its
  owner can open the link (as a preview).
- **First business:** *Emel James Store* is kept as the original account. Its storefront is the
  first template ("Classic") and lives at `/shelffolio/emel-james-store/`. The ShelfFolio home page
  (landing page) is the main site, at `/`. Old addresses such as `/shop/`, `/product/<name>/`,
  `/shelffolio/` and `/shelffolio/signup/` forward to the new ones.

ShelfFolio used to be called TindaTrack. The text below describes the shop and owner tools,
which are unchanged.

| Customer shop | Product page |
|---|---|
| ![Home](docs/screenshots/home.jpg) | ![Product page](docs/screenshots/product-page.jpg) |
| ![Filters](docs/screenshots/shop-filters.jpg) | ![Phone](docs/screenshots/phone.jpg) |

| Owner area | |
|---|---|
| ![Dashboard](docs/screenshots/owner-dashboard.jpg) | ![No price yet](docs/screenshots/owner-no-price.jpg) |

## What it does

**Customers (no login)**
- Home page, category pages, search that forgives typos, filters (category, brand, in stock) and sorting.
- Product pages with a size dropdown: the price changes with the size. Pack price and price per piece.
- Prices that the store did not state are blank ("Ask the store"). They are never 0 and never guessed.
- Works on a phone. Pictures load lazily and have alt text.

**Owner (login required, owner role only)**
- Add, edit, soft-remove and restore products and sizes. Hard delete asks for confirmation.
- Stocks: every variant is Normal Quantity, Low Quantity or Out of Stock, with a Low Quantity tab, an Out of Stock tab, checkboxes, bulk toggles and printable / savable "To Buy" lists (editable amounts, paper sizes). Work lists: no price yet (type a price inline), needs review, no picture, recently changed, removed.
- Upload or replace a product picture (checked, resized to WebP, thumbnail made).
- CSV backup and the last import report.

**Data**
- `import_pricelist` reads the price list, drops the "(N items)" category rows, parses `₱1,050.00`, and never stores the retail column.
- Similar names become one product with variants. Brands are kept in their own field.
- Running the import twice creates nothing new.

## Set up on Windows (one command)

You need Python 3.12 or newer and Git. Put your price list at
`data\Emel_James_Store_Price_List_-_All_Items.tsv`, then in PowerShell from this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

This creates the `.venv`, installs the pinned packages, writes `.env` (with a fresh secret key and a
strong owner password), creates the database, imports the catalog, draws illustrations, creates the
owner account and runs the tests. Everything stays inside this folder. It is safe to run again.

Start the shop:

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

- Shop: http://127.0.0.1:8000/
- Owner area: http://127.0.0.1:8000/owner/ (username and password are `OWNER_USERNAME` and `OWNER_PASSWORD` in `.env`)

Restart the server after changing `.env`. It is only read at start-up.

## Everyday commands

| What | Command (after `cd` to this folder) |
|---|---|
| Run the tests | `.\.venv\Scripts\python.exe -m pytest` |
| Check the code style | `.\.venv\Scripts\ruff.exe check .` |
| Re-import the price list (safe to repeat) | `.\.venv\Scripts\python.exe manage.py import_pricelist` (add `--business SLUG` for another business) |
| Re-apply brands/category rules after editing `brands.txt` or `category_fixes.txt` | `.\.venv\Scripts\python.exe manage.py regroup_products` (add `--dry-run` to preview) |
| Draw illustrations for products with no picture | `.\.venv\Scripts\python.exe manage.py generate_illustrations` |
| Attach a picture you are allowed to use | `.\.venv\Scripts\python.exe manage.py attach_image SLUG file.jpg --source-url URL --license "note"` |
| Change the owner password | edit `OWNER_PASSWORD` in `.env`, then `manage.py create_owner --reset-password` |
| Change the owner username | edit `OWNER_USERNAME` in `.env`, then `manage.py create_owner --rename-from OLDNAME` |

## Settings (`.env`)

| Name | Meaning |
|---|---|
| `SECRET_KEY` | Long random string. Required. Never share or commit. |
| `DEBUG` | `True` while developing, `False` when deployed. |
| `ALLOWED_HOSTS` | Comma-separated domains the site answers to, e.g. `shelffolio.example.com`. |
| `CSRF_TRUSTED_ORIGINS` | Full origins for forms when deployed, e.g. `https://shelffolio.example.com`. |
| `SECURE_COOKIES` | `True` on HTTPS: secure cookies, HSTS and redirect to HTTPS. |
| `BEHIND_HTTPS_PROXY` | `True` when the host ends HTTPS for you (most platforms), so Django sees requests as HTTPS. |
| `SHOP_NAME` | Name given to the original store when a brand-new database is created. After that, a business name is changed in the database, not here. |
| `DEFAULT_BUSINESS_SLUG` | Link name of the original store (default `emel-james-store`). |
| `OWNER_USERNAME`, `OWNER_PASSWORD` | Used by `create_owner`. Password needs 12+ characters. |
| `SECURE_COOKIES` | `True` only when served over HTTPS. |

## Pictures: what is real and what is not

Every product has a picture, but **most are our own simple illustrations, not photos**. They carry a small
"Illustration" label in the shop and never show logos or brand names. No product photos were downloaded
from other websites. To show real photos, upload them in the owner area (Products, edit, Picture).
`image_manifest.csv` lists every picture with its source and licence note.

## Documents

- [Architecture diagram](docs/architecture.md)
- [Database diagram (ERD)](docs/erd.md)
- [Demo script](docs/demo_script.md)
- [Keeping the data online (Supabase)](docs/hosted-data.md)

## Security notes

Hashed passwords, CSRF protection, owner-only permissions (tests prove customers get redirected or a 403),
upload checks (real image type, size limit, resized), `DEBUG` off by default, no secrets in Git
(`.env` is ignored; see `.env.example`). There are no payments and no customer data.

## Not done / honest limits

- Pictures are illustrations until real photos are uploaded.
- Bootstrap and HTMX load from a CDN, so the styled shop needs internet.
- Phase 6 (cart, pickup reservations, analytics) was not requested and is not built.
- Brand recognition comes from the list in `brands.txt`. A brand missing from it is not recognised.
- The setup script's Python detection and virtual-environment creation were not tested on a machine
  without an existing `.venv`.

## Google sign-in (business owners and shoppers)

"Continue with Google" is built with django-allauth. It appears on the owner login page, the ShelfFolio
business sign-up page, and the storefront login and sign-up pages.

- Owner button: a new Google email gets an Owner account and a starter store ("<Name>'s Store") to rename
  and fill in. An existing owner with the same email is logged in and linked to Google, with no duplicate.
- Shopper button: a new email gets a shopper account for THAT storefront only (no Django user and no
  Google social account is created). An existing shopper of that store is logged in.
- Shopper accounts and owner accounts are separate systems. A shopper account belongs to one store, has its
  own password and its own login session, and cannot open the owner area or ShelfFolio login. The same email
  can have a separate account in each store and a separate owner account. Someone who wants both signs up twice.
- The owner Google button only works for owner accounts: an email that belongs to a non-owner user is refused.
- Google is offered on the login and sign-up pages only (not in the storefront account menu).
- Only Google emails that Google marks as verified are accepted.

Setup (once):

1. In Google Cloud Console create an OAuth client ID of type Web application.
2. Authorised redirect URIs: `http://localhost:8000/accounts/google/login/callback/` and
   `http://127.0.0.1:8000/accounts/google/login/callback/` (add your `https://your-domain/...` one when the site goes online).
3. While the consent screen is in Testing mode, add your Gmail under Audience > Test users.
4. Put `GOOGLE_CLIENT_ID=` and `GOOGLE_CLIENT_SECRET=` in `.env`, then restart the server.

Never commit `.env`; it is listed in `.gitignore`.

## Orders and notifications

Shoppers can check out as guests (no account). Each order has a number and a private tracking link
(`/shelffolio/<store>/order/<token>/`). Owners manage orders under **Orders** in the owner area, and set
delivery areas, fees and where they are told about new orders under **Order Settings**.

After pulling these changes run `python manage.py migrate` once.

- **Email** is fully built. In development it prints in the terminal. For real emails set the `EMAIL_*`,
  `DEFAULT_FROM_EMAIL` and `SITE_URL` values in `.env` (see `.env.example`).
- **Social media** is links only. Owners (Settings > Account Details) and shoppers (My Account, checkout) paste profile links, one per line.
  `accounts/socials.py` finds out which site each link is (Facebook, Instagram, X, TikTok, YouTube, Telegram and more), tidies it and
  shows that site's icon. One icon per pasted link, and tapping it just opens the profile (paste an m.me link for a Messenger icon). Nothing is sent or tracked
  automatically, and no Meta app, Page or review is needed. ShelfFolio sends no paid text messages.
- Public forms (checkout, contact, order lookup) have a hidden trap field and per-visitor hourly limits
  (`orders/ratelimit.py`).
