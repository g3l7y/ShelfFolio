# Product image refresh progress

## Latest status

Of 501 active products, 82 have updated images meeting the current reference
instructions. Another 419 need work. Eight of those have earlier generated
images awaiting a new render with online references. The image generation service
reached its usage limit during the replacement batch.

`remaining_product_images.csv` lists outstanding products and brands found in
their variants. `variant_brand_audit.csv` lists all 1,017 active variants with
brand matches from the original price-list names. Chalk and poster paint were
updated using the Eagle/Pinoy and HBW/Mightee names in their variants. Their
named variants also have images. Other listings with brand names only in variants
include spiral composition notebooks, tahi notebooks, university notebooks,
writing notebooks, and spray bottles. Review these names when generating their
images. Some words in the brand list can also be ordinary product terms.

Reference downloads are in `work/online_refs/`, with source information in
`work/online_references.json`. Generic replacements are in `work/generic_generated/`.
The import records are in `work/reference_redo_*.csv` and
`work/variant_brand_import_*.csv`.

## Earlier batch

The configured hosted catalog has 501 active products. This pass updated 30
product pictures from the owner's `PRODUCTS` folder, plus four variant pictures,
and generated 25 new transparent cutouts. The same updates were applied to the
local SQLite catalog. The 446 remaining active products are listed in
`remaining_product_images.csv`.

`BANDERAS STRIPE XL` was renamed to `BANDERAS STRIPE XL PLASTIC BAG` and given
a description identifying it as an extra-large striped plastic shopping bag.
It was already in `PLASTICS, BAGS & ID`, so its category did not need moving.

The generated PNG sources are in `work/generated/`. Import logs containing old
and new image paths are in `work/product_photo_import_*.csv` and
`work/generated_image_import_*.csv`. Old media objects were kept when pictures
were replaced.

## Prompt set used

Mode: built-in image generation, one call per new product image. No existing
product image was supplied as a reference. Every prompt requested a
photorealistic e-commerce product cutout, genuine transparent alpha, soft even
lighting, the whole arrangement in frame, realistic materials and proportions,
and no scenery, background, watermark, or unrelated props. For ordinary store
goods, the prompt requested a natural loose pile or overlap. Paper, folders,
binders, and boards used three to five pieces. Small stationery that benefits
from a fuller display used about twelve pieces.

Generated unbranded subjects: bond paper, black pencils, blackboard erasers,
brown envelopes, cardboard, cartolina, cellophane, chalk, clear folders, crochet
hooks, gift bags, blank receipts, carbon paper, colored paper, construction
paper, crepe paper, drawing compasses, whiteboards, globes, clear books, and
colored folders.

The following branded subjects used appearance descriptions checked against
product listings before generation:

| Product | Appearance requested | Reference |
| --- | --- | --- |
| MONGOL PENCIL | Yellow hexagonal pencils, dark ferrules, red erasers, MONGOL marking | [Mongol pencils](https://shopee.ph/1box/12pcs-Pencil-%282-Medium%29-school-supplies-Stationary-Stuent-Pencils-i.25473099.43756193795) |
| PILOT SIGN PEN G-TECH 0.3 / 0.4 | Clear fine-tip pen body and black ink refill, PILOT G-TEC-C marking | [Pilot G-TEC-C3](https://shopee.ph/Pilot-Sign-Pen-G-TEC-C3-Black-0.3-i.371223770.5686638293) |
| HBW MATRIX BALLPEN | Retractable clear body with black, blue, or red accents | [HBW Matrix](https://www.officeandpaper.ph/products/hbw-matrix-gel-pen) |
| CATTLEYA BINDER 891 | Dark blue, maroon, and black refillable binder covers | [Cattleya binders](https://shopee.ph/Cattleya-Note-Notebook-Binder-10-Fillers-Division-inside-Standard-Size-%286-x-8.5-%29-i.112006383.19034632721) |

The generated images should be treated as visual representations of products,
not exact product photography. Continue with the remaining worklist, checking
real appearance for every branded product before generating its image.
