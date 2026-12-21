"""Database tables for ShelfFolio.

Business is the tenant: every Category and Product belongs to exactly one Business.

Category -> Product -> Variant is the main chain. A product is one item name
(for example "MONGOL BIG XL PENCIL"); each pack size of it is a Variant.
The retail price column of the price list is deliberately NOT stored anywhere.
"""

import re

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class Business(models.Model):
    """One business account (a tenant). Owns its own categories, products and storefront."""

    class BusinessType(models.TextChoices):
        SERVICES = "services", "Services"
        ECOMMERCE = "ecommerce", "E-commerce"
        FOOD_BEVERAGE = "food_beverage", "Food & Beverage"
        OTHERS = "others", "Others (please specify)"

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="business",
    )
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=80, unique=True)
    email = models.EmailField(blank=True)
    contact_number = models.CharField(max_length=40, blank=True)
    # Where shoppers can reach the owner. Each one becomes a click-to-chat / contact button on the
    # storefront. These are plain links: nothing is connected to, or posted on, those apps.
    facebook_page = models.CharField(max_length=80, blank=True)
    messenger_handle = models.CharField(max_length=80, blank=True)
    whatsapp_number = models.CharField(max_length=20, blank=True)
    viber_number = models.CharField(max_length=20, blank=True)
    business_type = models.CharField(
        max_length=20, choices=BusinessType.choices, default=BusinessType.OTHERS
    )
    business_type_other = models.CharField(max_length=100, blank=True)
    template = models.CharField(max_length=30, default="classic")
    # Text the owner writes for the storefront. Blank = a general default.
    headline = models.CharField(max_length=80, blank=True)
    intro = models.CharField(max_length=200, blank=True)
    open_hours = models.CharField(max_length=80, blank=True)
    # What shoppers see and what they may buy. "Pack/unit" is the pack price, "retail" the
    # per-piece price. Hiding a price does not stop the item being sold, and vice versa.
    show_pack_price = models.BooleanField(default=True)
    show_retail_price = models.BooleanField(default=True)
    sell_pack = models.BooleanField(default=True)
    sell_retail = models.BooleanField(default=True)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "businesses"

    def __str__(self):
        return self.name

    @property
    def contact_links(self):
        """(label, url) pairs for the contact buttons on the storefront, only for what is filled in."""
        links = []
        if self.contact_number:
            links.append(("Call", "tel:" + re.sub(r"[^\d+]", "", self.contact_number)))
        if self.email:
            links.append(("Email", f"mailto:{self.email}"))
        from accounts import handles

        if self.facebook_page:  # one profile link powers both buttons
            links.append(("Messenger", handles.messenger_url(self.facebook_page)))
            links.append(("Facebook", handles.facebook_url(self.facebook_page)))
        return links

    @property
    def social_links(self):
        """The contact buttons other than phone and email (those show as plain links in the footer)."""
        return [link for link in self.contact_links if link[0] not in ("Call", "Email")]

    @property
    def type_label(self):
        if self.business_type == self.BusinessType.OTHERS and self.business_type_other:
            return self.business_type_other
        return self.get_business_type_display()

    @property
    def is_default(self):
        return self.slug == settings.DEFAULT_BUSINESS_SLUG

    @classmethod
    def default(cls):
        """The original store (Emel James Store). Created on demand for a brand-new database."""
        business = cls.objects.filter(slug=settings.DEFAULT_BUSINESS_SLUG).first()
        if business is None:
            business = cls.objects.create(
                name=settings.SHOP_NAME,
                slug=settings.DEFAULT_BUSINESS_SLUG,
                is_published=True,
                published_at=timezone.now(),
            )
        return business

    def publish(self):
        self.is_published = True
        self.published_at = timezone.now()
        self.save(update_fields=["is_published", "published_at"])

    def unpublish(self):
        self.is_published = False
        self.save(update_fields=["is_published"])


RESERVED_SLUGS = {"signup", "login", "google", "shelffolio", "static", "media", "owner", "admin", "api"}


def unique_business_slug(name):
    base = (slugify(name) or "business")[:70]
    if base in RESERVED_SLUGS:
        base = f"{base}-shop"
    slug, n = base, 2
    while Business.objects.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


class Category(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(fields=["business", "name"], name="unique_category_name"),
            models.UniqueConstraint(fields=["business", "slug"], name="unique_category_slug"),
        ]

    def save(self, *args, **kwargs):
        if self.business_id is None:  # single-store code paths (CLI, old tests)
            self.business = Business.default()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    class ImageKind(models.TextChoices):
        BRAND_SOURCED = "brand_sourced", "Brand-sourced"
        GENERATED = "generated", "Generated illustration"
        UPLOADED = "uploaded", "Uploaded by owner"
        PLACEHOLDER = "placeholder", "Placeholder"

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="products")
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    brand = models.CharField(max_length=80, blank=True, null=True)
    # Per-product overrides of the store's price and selling options. None = use the store setting.
    show_pack_price = models.BooleanField(null=True, blank=True)
    show_retail_price = models.BooleanField(null=True, blank=True)
    sell_pack = models.BooleanField(null=True, blank=True)
    sell_retail = models.BooleanField(null=True, blank=True)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="products/", blank=True)
    thumbnail = models.ImageField(upload_to="products/thumbs/", blank=True)
    image_kind = models.CharField(
        max_length=20, choices=ImageKind.choices, default=ImageKind.PLACEHOLDER
    )
    is_active = models.BooleanField(default=True)  # False = soft-removed (hidden from shop)
    removed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["category", "name"], name="unique_product_per_category")
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.business_id is None:
            self.business_id = self.category.business_id
        super().save(*args, **kwargs)

    OPTION_FIELDS = ("show_pack_price", "show_retail_price", "sell_pack", "sell_retail")

    def option(self, name, business=None):
        """A price/selling option: this product's own choice, else the store's."""
        value = getattr(self, name)
        if value is None:
            value = getattr(business or self.business, name)
        return value

    def soft_remove(self):
        self.is_active = False
        self.removed_at = timezone.now()
        self.save(update_fields=["is_active", "removed_at", "updated_at"])

    def restore(self):
        self.is_active = True
        self.removed_at = None
        self.save(update_fields=["is_active", "removed_at", "updated_at"])


class VariantQuerySet(models.QuerySet):
    """Ready-made filters shared by the storefront and the owner area."""

    def visible(self):
        """Not removed, and its product is not removed either."""
        return self.filter(is_active=True, product__is_active=True)

    def out_of_stock(self):
        return self.filter(models.Q(in_stock=False) | models.Q(stock_qty__lte=0))

    def low_stock(self):
        """Marked Low Quantity and still on sale (a variant that ran out is Out of Stock, not Low)."""
        return self.filter(low_stock=True, in_stock=True).exclude(stock_qty__lte=0)

    def no_price(self):
        return self.filter(pack_price__isnull=True)


class Variant(models.Model):
    objects = VariantQuerySet.as_manager()

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    # What distinguishes this variant inside a merged product, e.g. "LONG #16" or "BIG 17 GRAMS".
    variant_name = models.CharField(max_length=160, blank=True)
    # The product name exactly as written in the price list (used to match rows on re-import).
    source_name = models.CharField(max_length=250, blank=True)
    pack_unit = models.CharField(max_length=60, blank=True)
    contents = models.CharField(max_length=120, blank=True)
    pieces_per_pack = models.PositiveIntegerField(null=True, blank=True)
    # Prices are NULL when the price list does not state them. Never 0, never guessed.
    pack_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    piece_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    in_stock = models.BooleanField(default=True)
    # Owner flag: still on sale but running low. Out of Stock always wins over it (see stock_level).
    low_stock = models.BooleanField(default=False)
    stock_qty = models.PositiveIntegerField(null=True, blank=True)
    # Optional picture of this particular size/variant. The storefront falls back to the product picture.
    image = models.ImageField(upload_to="products/variants/", blank=True)
    internal_note = models.TextField(blank=True)  # owner-only, never shown to customers
    needs_review = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)  # False = soft-removed
    removed_at = models.DateTimeField(null=True, blank=True)
    source_row = models.PositiveIntegerField(null=True, blank=True)  # line number in the TSV
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product__name", "pack_price"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "variant_name", "pack_unit", "contents"],
                name="unique_variant_per_product",
            )
        ]

    def __str__(self):
        return f"{self.product.name} - {self.label}"

    @property
    def label(self):
        """Variant name and pack unit (or contents), e.g. 'LONG #16 - 1 REAM'."""
        pack = self.pack_unit or self.contents
        parts = [p for p in (self.variant_name, pack) if p]
        return " - ".join(parts) or "Standard"

    @property
    def is_out_of_stock(self):
        """Out of stock if the owner marked it, or tracked quantity reached 0."""
        if self.stock_qty is not None and self.stock_qty <= 0:
            return True
        return not self.in_stock

    NORMAL, LOW, OUT = "normal", "low", "out"
    STOCK_LEVELS = (
        (NORMAL, "Normal Quantity"),
        (LOW, "Low Quantity"),
        (OUT, "Out of Stock"),
    )

    @property
    def stock_level(self):
        """"out", "low" or "normal": the one list this variant belongs to on the Stocks page."""
        if self.is_out_of_stock:
            return self.OUT
        return self.LOW if self.low_stock else self.NORMAL

    @property
    def stock_level_label(self):
        return dict(self.STOCK_LEVELS)[self.stock_level]

    def set_stock_level(self, level, save=True):
        """Mark Normal Quantity, Low Quantity or Out of Stock. Normal and Low also clear a tracked
        quantity of 0 (which would otherwise keep the variant sold out)."""
        if level not in (self.NORMAL, self.LOW, self.OUT):
            raise ValueError(level)
        self.in_stock = level != self.OUT
        self.low_stock = level == self.LOW
        if level != self.OUT and self.stock_qty is not None and self.stock_qty <= 0:
            self.stock_qty = None
        if save:
            self.save(update_fields=["in_stock", "low_stock", "stock_qty", "updated_at"])

    @property
    def display_image(self):
        """This variant's own picture if it has one, else the product's main picture (or None)."""
        if self.image:
            return self.image
        return self.product.image or None

    @property
    def has_price(self):
        return self.pack_price is not None

    @staticmethod
    def format_money(value):
        if value is None:
            return ""
        return f"₱{Decimal(value):,.2f}"


class ToBuyList(models.Model):
    """A saved "To Buy" checklist, made from the printable To Buy page. Its name is the date and
    time it was generated. Ticking items, marking it done or deleting it never changes stock."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="to_buy_lists")
    kind = models.CharField(max_length=10, default="both")  # low, out or both
    created_at = models.DateTimeField(default=timezone.now)
    is_done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def name(self):
        from django.template.defaultfilters import date as fmt_date

        return fmt_date(timezone.localtime(self.created_at), "F j, Y, g:i A")

    def __str__(self):
        return f"To Buy {self.name}"


class ToBuyItem(models.Model):
    to_buy_list = models.ForeignKey(ToBuyList, on_delete=models.CASCADE, related_name="items")
    section = models.CharField(max_length=40, blank=True)  # Out of Stock, Low Quantity, Added Items
    name = models.CharField(max_length=200)
    size = models.CharField(max_length=200, blank=True)  # the variant, if it has one
    amount = models.CharField(max_length=60, blank=True)  # for example "5 cases"
    is_checked = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.name


class ImageRecord(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="image_records")
    source_url = models.URLField(max_length=500, blank=True)
    license_note = models.CharField(max_length=300, blank=True)
    retrieved_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Image for {self.product.name}"


class ImportRun(models.Model):
    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, null=True, blank=True, related_name="import_runs"
    )
    timestamp = models.DateTimeField(default=timezone.now)
    source_file = models.CharField(max_length=300)
    rows_read = models.PositiveIntegerField(default=0)
    categories_created = models.PositiveIntegerField(default=0)
    products_created = models.PositiveIntegerField(default=0)
    variants_created = models.PositiveIntegerField(default=0)
    variants_existing = models.PositiveIntegerField(default=0)
    duplicates_merged = models.PositiveIntegerField(default=0)
    rows_skipped = models.PositiveIntegerField(default=0)
    warnings = models.TextField(blank=True)
    report_path = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-timestamp"]

    def save(self, *args, **kwargs):
        if self.business_id is None:
            self.business = Business.default()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Import {self.timestamp:%Y-%m-%d %H:%M}"


class Customer(models.Model):
    """A shopper's account at ONE storefront.

    Shopper accounts are completely separate from owner accounts (Django users): they have their
    own email, password and login session, and belong to exactly one business. The same email may
    have a separate account at another storefront. A shopper can never log in to ShelfFolio.
    """

    business = models.ForeignKey(
        Business, on_delete=models.CASCADE, related_name="customers"
    )  # the only storefront this account works at
    email = models.EmailField()  # always stored lowercase
    password = models.CharField(max_length=128, default="!")  # hashed; "!..." means no password (Google only)
    is_active = models.BooleanField(default=True)
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40, blank=True)
    # Optional: how this shopper likes to be reached about orders (used to fill in checkout).
    messenger = models.CharField(max_length=80, blank=True)
    # Sign-in name, unique within ONE store (stored lowercase). Empty only for accounts made before
    # usernames existed; those shoppers are asked to finish their profile on their next login.
    username = models.CharField(max_length=30, null=True, blank=True)
    # Saved address, used to fill in checkout.
    street = models.CharField(max_length=200, blank=True)
    barangay = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    province = models.CharField(max_length=100, blank=True)
    welcome_sent = models.BooleanField(default=False)  # the welcome email has been sent
    # Notification preferences (Settings > Preferences). Everything starts on. They decide what the
    # store SENDS; codes and security messages are always sent whatever is chosen here.
    pref_order_email = models.BooleanField(default=True)
    pref_order_sms = models.BooleanField(default=True)
    pref_order_messenger = models.BooleanField(default=True)
    pref_news = models.BooleanField(default=True)  # promotions and new-product news (email)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["business", "email"], name="unique_customer_email_per_business"),
            models.UniqueConstraint(fields=["business", "username"], name="unique_customer_username_per_business"),
        ]

    # Fields a shopper must have filled in before they can use the store while logged in.
    REQUIRED_PROFILE = ("full_name", "username", "phone", "street", "city", "province")

    @property
    def has_password(self):
        return bool(self.password) and not self.password.startswith("!")

    @property
    def missing_profile(self):
        """Names of required profile fields still empty (a missing password counts too)."""
        missing = [f for f in self.REQUIRED_PROFILE if not (getattr(self, f) or "").strip()]
        if not self.has_password:
            missing.append("password")
        return missing

    @property
    def profile_complete(self):
        return not self.missing_profile

    @property
    def address(self):
        return ", ".join(p for p in (self.street, self.barangay, self.city, self.province) if p)

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        self.username = (self.username or "").strip().lower() or None
        super().save(*args, **kwargs)

    def set_password(self, raw):
        from django.contrib.auth.hashers import make_password

        self.password = make_password(raw)

    def set_unusable_password(self):
        from django.contrib.auth.hashers import make_password

        self.password = make_password(None)

    def check_password(self, raw):
        from django.contrib.auth.hashers import check_password

        return check_password(raw, self.password)

    def __str__(self):
        return f"{self.full_name} ({self.email})"


class ProductRedirect(models.Model):
    """An old product address that now belongs to another product (after products were merged)."""

    old_slug = models.SlugField(max_length=220, unique=True)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="old_slugs")

    def __str__(self):
        return f"{self.old_slug} -> {self.product.slug}"


class WishlistItem(models.Model):
    """A product a signed-in shopper saved. Guests have no wishlist; they log in first (catalog/wishlist.py)."""

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="wishlist_items")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="wishlisted_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["customer", "product"], name="unique_wishlist_item")
        ]

    def __str__(self):
        return f"{self.customer.full_name}: {self.product.name}"


class Notification(models.Model):
    """A message for one shopper, shown in the bell of the storefront header."""

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=140)
    body = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=300, blank=True)  # a path on this site
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.customer.full_name}: {self.title}"


class CredentialChange(models.Model):
    """A record that a shopper changed their username, email, contact number or password.

    It is what lets the login page say "this username was changed 3 days ago". It keeps the OLD
    username / email / number as text (so the old one can be recognised) and, for passwords, only
    the hash of the OLD password (so it can be recognised without ever keeping the password).
    """

    class Kind(models.TextChoices):
        USERNAME = "username", "Username"
        EMAIL = "email", "Email"
        PHONE = "phone", "Contact number"
        PASSWORD = "password", "Password"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="credential_changes")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    old_value = models.CharField(max_length=254, blank=True)  # not used for passwords
    old_password_hash = models.CharField(max_length=128, blank=True)  # passwords only; a hash, never the password
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["customer", "kind"])]

    def __str__(self):
        return f"{self.customer_id}: {self.kind} changed"


class VerificationCode(models.Model):
    """A short-lived, single-use code sent to a shopper. Only a keyed hash of it is stored."""

    class Purpose(models.TextChoices):
        CHANGE_EMAIL = "change_email", "Change email (sent to the contact number)"
        CHANGE_PHONE = "change_phone", "Change contact number (sent to the email)"
        FORGOT_PASSWORD = "forgot_password", "Forgot password (sent to the email)"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="verification_codes")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    sent_to = models.CharField(max_length=254)  # where it went, for the record
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)  # the right code was typed
    used_at = models.DateTimeField(null=True, blank=True)  # consumed: it can never be used again
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["customer", "purpose", "created_at"])]

    def __str__(self):
        return f"{self.customer_id}: {self.purpose}"
