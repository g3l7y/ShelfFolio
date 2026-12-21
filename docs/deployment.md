# Putting ShelfFolio online (deploy guide)

The code is ready for a host. Nothing here has been deployed yet. This guide lists what
**you** need to do once you pick a host.

## What the code now does for you
- With `DEBUG` unset, the site runs in safe production mode.
- CSS/JS are served by WhiteNoise, uploaded pictures by Django, so no extra file server is needed.
- The database and uploaded pictures live under one folder, `DATA_DIR`, so you can put it on
  the host's persistent disk.
- `gunicorn` is the web server. Your own computer keeps working as before (`.env` with `DEBUG=True`).

## 1. Settings to enter on the host
Hosts have an "Environment variables" page. Enter these (see `.env.example`):

| Name | Value |
|---|---|
| `SECRET_KEY` | A new long random string. Make one with `python -c "import secrets; print(secrets.token_urlsafe(60))"` |
| `DEBUG` | `False` |
| `ALLOWED_HOSTS` | Your domain, e.g. `shop.example.com` (comma-separate more than one) |
| `CSRF_TRUSTED_ORIGINS` | `https://shop.example.com` (with `https://`) |
| `SECURE_COOKIES` | `True` |
| `BEHIND_HTTPS_PROXY` | `True` (Render, Railway, Fly and most hosts end HTTPS for you) |
| `SITE_URL` | `https://shop.example.com` |
| `DATA_DIR` | The path of the host's persistent disk, e.g. `/var/data` |
| `OWNER_USERNAME`, `OWNER_PASSWORD` | Used once to create the owner account |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | From Google Cloud Console (step 3) |
| `EMAIL_BACKEND` + `EMAIL_*` | Real email settings, or order emails only print to the log |
| `SHOP_NAME`, `DEFAULT_FROM_EMAIL` | As in `.env.example` |

## 2. On the host
1. Connect the host to your code (usually your GitHub repository). **Do not upload `.env`,
   `db.sqlite3`, `media/` or `data/`**; they are private and are not in git.
2. Add a **persistent disk/volume** and mount it at the path you used for `DATA_DIR`.
   Without it, the database and pictures are erased at every redeploy.
3. Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput`
4. Start command: `python manage.py migrate && gunicorn config.wsgi --bind 0.0.0.0:$PORT`
   (some hosts set the port differently; use whatever port they tell you).
5. Run **one** gunicorn process or a few workers on one machine only. SQLite is a single file,
   so don't run the site on several servers at once.
6. Create the owner login once: `python manage.py create_owner` (in the host's shell/console).
7. Move your existing shop data: copy your local `db.sqlite3` to `DATA_DIR/db.sqlite3` and your
   `media/` folder to `DATA_DIR/media/` (use the host's file upload/SFTP/shell). Do this *before*
   the first start, or run `create_owner` and re-import afterwards.
8. Add your domain in the host's "Custom domain" settings and follow its DNS instructions.
   HTTPS certificates are normally automatic.

## 3. Google Cloud Console (Google sign-in)
1. Open <https://console.cloud.google.com/> > **APIs & Services > Credentials** and open your
   OAuth client.
2. Under **Authorized JavaScript origins** add `https://shop.example.com`.
3. Under **Authorized redirect URIs** add exactly:
   `https://shop.example.com/accounts/google/login/callback/`
   (keep the localhost one for development).
4. On the **OAuth consent screen**, add your domain and set the app to **In production**,
   otherwise only test users can sign in.
5. Save. Changes can take a few minutes.

## 4. Check it after launch
- The home page loads over `https://` and pictures and styling appear.
- Owner login works; add a product picture and redeploy the host: it must still be there.
- "Continue with Google" works.
- Place a test order and see the email arrive.

## 5. Backups
If you use the hosted database and picture storage, see [hosted-data.md](hosted-data.md) instead.
The whole shop is `DATA_DIR/db.sqlite3` plus `DATA_DIR/media/`. Download a copy regularly.
