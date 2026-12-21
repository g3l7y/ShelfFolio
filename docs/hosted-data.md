# Keeping the shop's data online (Supabase)

One free Supabase account holds the database (products, prices, accounts, orders) and the
pictures. Without the settings below, everything stays on this computer.

## 1. Create the project
1. Sign up at <https://supabase.com> and press **New project**.
2. Choose the region **Southeast Asia (Singapore)**.
3. Set a long database password made of **letters and numbers only** (symbols break the address
   in step 3). Save it somewhere safe.

## 2. Create the picture bucket
Open **Storage**, press **New bucket**, name it `shop` and switch **Public bucket** on.
Shoppers must be able to see the pictures.

## 3. Copy the connection details into `.env`
Open the `.env` file in the ShelfFolio folder and add these lines. Never commit this file or
send these values to anyone.

```
DATABASE_URL=
S3_BUCKET=shop
S3_ENDPOINT_URL=
S3_REGION=
S3_ACCESS_KEY_ID=
S3_SECRET_ACCESS_KEY=
```

- `DATABASE_URL`: press **Connect** at the top of the project, choose **Session pooler** and copy
  the address. Replace `[YOUR-PASSWORD]` with your database password.
- `S3_ENDPOINT_URL` and `S3_REGION`: **Storage**, then **S3** settings.
- `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`: on the same page, create a new access key.
  The secret is shown only once.

## 4. Move the data
```
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe manage.py copy_to_cloud
```

It backs up `db.sqlite3`, copies every table, compares the record counts and uploads the
pictures. It ends with "All record counts match" and "Pictures are in the hosted storage".
The pictures take several minutes. If the upload stops, run the command again.

Restart the site afterwards. It now reads and writes the online data.

## Good to know
- A free Supabase project is **paused after about a week without use**. Open the Supabase
  dashboard and restore it. A paid plan does not pause.
- The free plan has no automatic backups.
- To go back to the data on this computer, empty `DATABASE_URL` and `S3_BUCKET` in `.env`.
  Changes made while online are not copied back.
- Running `copy_to_cloud` again only adds missing pictures. `--replace` erases the online
  database and copies this computer's data over it, so anything entered online is lost.
- On a web host, set the same six values as environment variables there.
