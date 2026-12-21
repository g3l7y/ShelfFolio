# Architecture

ShelfFolio is one Django project with three apps. `accounts` is the ShelfFolio home page and business sign-up. Customers use `catalog` (no login), at `/shelffolio/<business>/`. The ShelfFolio landing page and sign-up are the main site (`/`, `/signup/`); old root store paths such as `/shop/` redirect to the original store's link. Each business owner uses `dashboard` (login, owner role only) and only ever sees their own business.

```mermaid
flowchart LR
    subgraph Inputs
        TSV[/"Price list (TSV, in data/)"/]
        FIX[/"brands.txt<br/>category_fixes.txt"/]
        PHOTOS[/"Owner photos"/]
    end

    subgraph Commands["Management commands"]
        IMP[import_pricelist]
        REG[regroup_products]
        ILL[generate_illustrations]
        ATT[attach_image]
    end

    subgraph Django["Django project (config/)"]
        subgraph catalog["catalog app (customers)"]
            VIEWS[views + selectors<br/>search, filters, sorting]
            IMG[images.py<br/>validate, resize, WebP, thumbnails]
        end
        subgraph dashboard["dashboard app (owner)"]
            OWN[owner views<br/>products, variants, work lists, CSV]
            AUTH[owner_required<br/>Owner group only]
        end
        MODELS[(Models:<br/>Business, Category, Product,<br/>Variant, ImageRecord, ImportRun)]
    end

    DB[(SQLite db.sqlite3)]
    MEDIA[/"media/products/ (WebP + thumbs)"/]
    OUT[/"reports/, image_manifest.csv"/]
    HTMX[HTMX: partial page updates]

    TSV --> IMP --> MODELS
    FIX --> IMP
    FIX --> REG --> MODELS
    ILL --> IMG
    ATT --> IMG
    PHOTOS --> OWN
    OWN --> AUTH
    OWN --> IMG --> MEDIA
    IMG --> MODELS
    MODELS <--> DB
    VIEWS --> MODELS
    OWN --> MODELS
    IMP --> OUT
    IMG --> OUT
    Customer((Customer<br/>phone or PC)) --> VIEWS
    Owner((Owner)) --> AUTH
    VIEWS <--> HTMX
```

## How a request flows

1. A customer opens `/shop/?q=bond+paper`. `catalog.views.product_list` asks `catalog.selectors` for products (name, brand and variant-name search, with typo tolerance as a fallback).
2. One query counts each product's variants and finds its lowest price, so the page needs only a handful of database queries however many products it lists.
3. The template draws cards. When a filter changes, HTMX asks for the same URL and the view returns only the results part.
4. Owner pages go through `owner_required`: not logged in goes to the login page; logged in but not an owner gets a 403 page.

## Where things live

| Folder / file | What it does |
|---|---|
| `config/` | Settings (read from `.env`), URL routes |
| `catalog/models.py` | The tables |
| `catalog/importer.py`, `grouping.py` | Reads the TSV; merges similar names into variants; finds brands |
| `catalog/images.py`, `illustrations.py` | Picture checks and resizing; our own illustrations |
| `dashboard/` | The owner area |
| `templates/`, `static/` | Pages and styling (Bootstrap 5, HTMX) |
| `brands.txt`, `category_fixes.txt` | Editable rules the owner can change without touching code |
| `tests/` | pytest tests, one or more per feature |

## Businesses, templates and publishing

- `Business` is the tenant. Category and Product point to a Business; Variants belong to a Product.
- `owner_required` sets `request.business`; every owner query goes through `my_products`,
  `my_variants` and `my_categories` in `dashboard/views.py`.
- Storefront pages are served by `catalog.views` under `/shelffolio/<business-slug>/`. A business that is
  not published returns 404, except for its own logged-in owner (preview).
- Templates are listed in `catalog/storefront_templates.py`. The chosen key becomes the CSS class
  `sf-theme-<key>` on the page (see `static/css/site.css`).
