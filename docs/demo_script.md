# Demo script (about 8 minutes)

Before you start: run `setup.ps1`, then `.\.venv\Scripts\python.exe manage.py runserver`. Open `.env` to read the owner login.

**1. The shop (customer view, 3 min)**
1. Open http://127.0.0.1:8000/. Point out: shop name from `.env`, search box, category tiles, featured products.
2. Search `balpen` (a typo). It still finds ballpens.
3. Open a category, tick "In stock only", change the sort to price low to high. The page updates without reloading (HTMX).
4. Use the Brand filter, for example HBW.
5. Open BONUS BOND PAPER. Change the size in the dropdown: the price changes. A size with no price says "Ask the store" (never a made-up number).
6. Shrink the browser window to phone width: the layout adapts.

**2. The owner area (3 min)**
1. Go to /owner/ and log in. Show the dashboard counts: no price yet, needs review.
2. Open "No price yet". Type a pack price on one row and press Save: the row disappears and the count drops.
3. Open a product, tick a size "out of stock", save. Open "Out of stock" and press "Back in stock".
4. Edit a product, upload a photo: it is checked, resized and replaces the illustration (the "Illustration" tag goes away).
5. Remove a product (soft remove), then restore it from "Removed".
6. Download the CSV backup.

**3. The data side (2 min)**
1. Open `reports\latest_import_report.md`: 1,021 rows, category counts match the file.
2. Run `manage.py import_pricelist` again: nothing new is created (the import is repeatable).
3. Open `image_manifest.csv`: every picture has a source or a "generated illustration" note.
4. Run `.\.venv\Scripts\python.exe -m pytest`: all tests pass.

**Questions to be ready for**
- *Why are blank prices blank?* The list does not state them. A guessed price would mislead customers.
- *Why are the pictures illustrations?* Real product photos are copyrighted and no image tool was available. The owner can upload real photos.
- *Why SQLite?* One small store, one owner. PostgreSQL is a settings change if it ever grows.
