# Entity relationship diagram

```mermaid
erDiagram
    Business ||--o{ Category : "owns"
    Business ||--o{ Product : "owns"
    Category ||--o{ Product : "has"
    Product ||--o{ Variant : "has sizes"
    Product ||--o{ ImageRecord : "picture history"

    Business {
        int id PK
        int owner_id FK "login account, nullable"
        string name
        string slug "used in the shelffolio link"
        string email
        string contact_number
        string business_type "services | ecommerce | food_beverage | others"
        string business_type_other
        string template "classic | fresh | midnight"
        bool is_published
        datetime published_at
    }
    Category {
        int id PK
        int business_id FK
        string name
        string slug
        int sort_order
    }
    Product {
        int id PK
        int business_id FK
        string name
        string slug
        int category_id FK
        string brand "nullable"
        text description
        image image
        image thumbnail
        string image_kind "brand_sourced | generated | uploaded | placeholder"
        bool is_active "false = removed (can be restored)"
        datetime removed_at
    }
    Variant {
        int id PK
        int product_id FK
        string variant_name "e.g. LONG #16"
        string source_name "name as written in the price list"
        string pack_unit
        string contents
        int pieces_per_pack "nullable"
        decimal pack_price "nullable, never 0"
        decimal piece_price "nullable, never 0"
        bool in_stock
        int stock_qty "nullable, 0 = out of stock"
        text internal_note "owner only"
        bool needs_review
        bool is_active
    }
    ImageRecord {
        int id PK
        int product_id FK
        string source_url
        string license_note
        datetime retrieved_at
    }
    ImportRun {
        int id PK
        datetime timestamp
        string source_file
        int rows_read
        int products_created
        int variants_created
        int rows_skipped
        text warnings
    }
```

Notes
- A variant is unique per product + variant name + pack unit + contents. That is what makes the import repeatable.
- The retail-price column of the price list has no field anywhere. It is never stored.
- `ImportRun` stands alone: it is a log of each import.
- Changed from the original plan: `Variant` gained `variant_name` and `source_name` (to merge similar products and still match the price list on re-import), `is_active`/`removed_at` for soft removal, and `Product.thumbnail`.
