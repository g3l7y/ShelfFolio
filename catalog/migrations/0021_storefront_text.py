import os

from django.conf import settings
from django.db import migrations, models

HEADLINE = "Everything for School, Office and Home"
INTRO = (
    "School and office supplies, paper, art, tapes, household items and more, "
    "with clear prices for every variant."
)


def move_hardcoded_text(apps, schema_editor):
    """The original store's home page text and .env options become editable database values."""
    Business = apps.get_model("catalog", "Business")
    db = schema_editor.connection.alias
    store = Business.objects.using(db).filter(slug=settings.DEFAULT_BUSINESS_SLUG).first()
    if store is None:
        return
    store.headline = HEADLINE
    store.intro = INTRO
    store.open_hours = os.environ.get("OPEN_HOURS", "")[:80]
    if os.environ.get("SHOW_PIECE_PRICE", "").strip().lower() in ("false", "0", "no", "off"):
        store.show_retail_price = False
    store.save(update_fields=["headline", "intro", "open_hours", "show_retail_price"])


class Migration(migrations.Migration):
    dependencies = [("catalog", "0020_to_buy_lists")]

    operations = [
        migrations.AddField("business", "headline", models.CharField(blank=True, max_length=80)),
        migrations.AddField("business", "intro", models.CharField(blank=True, max_length=200)),
        migrations.AddField("business", "open_hours", models.CharField(blank=True, max_length=80)),
        migrations.RunPython(move_hardcoded_text, migrations.RunPython.noop),
    ]
