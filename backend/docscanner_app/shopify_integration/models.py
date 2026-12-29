"""
Shopify integracijos modeliai.
Importuojami docscanner_app/models.py pabaigoje, todėl priklauso docscanner_app.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models

from .texts import LANGUAGES


class ShopifyStore(models.Model):
    """Shopify parduotuvė, kurioje įdiegta programėlė. Susiejama su viena įmone."""

    VAT_COUNTRY_CHOICES = [
        ("shipping", "Pristatymo šalis"),
        ("billing", "Mokėtojo šalis"),
    ]
    VAT_PAYER_CHOICES = [
        ("auto", "Pagal įmonės PVM kodą"),
        ("payer", "PVM mokėtojas"),
        ("non_payer", "Ne PVM mokėtojas"),
    ]

    PLATFORMS = [("shopify", "Shopify"), ("etsy", "Etsy"), ("woo", "WooCommerce")]

    # Etsy užsakymai ateina iš įkeltų failų (etsy.py), WooCommerce - per REST API (woo.py), visa kita bendra
    platform = models.CharField(max_length=10, choices=PLATFORMS, default="shopify")
    title = models.CharField("Pavadinimas (Etsy, WooCommerce)", max_length=100, blank=True, default="")
    shop_domain = models.CharField(max_length=255, unique=True)
    api_key = models.CharField("Per kurią programėlę įdiegta", max_length=64, blank=True, default="")

    # Raktai saugomi šifruoti (services.encryption). WooCommerce: ck_ ir cs_, o scopes - prisijungimo būdas
    access_token_encrypted = models.TextField(blank=True, default="")
    refresh_token_encrypted = models.TextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    scopes = models.CharField("Suteiktos teisės", max_length=500, blank=True, default="")
    is_installed = models.BooleanField(default=True)
    uninstalled_at = models.DateTimeField(null=True, blank=True)

    # Susiejimas su DokSkenu
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="shopify_stores",
    )
    company_profile = models.ForeignKey(
        "docscanner_app.CompanyProfile",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="shopify_stores",
    )
    linked_at = models.DateTimeField(null=True, blank=True)
    link_code = models.CharField("Susiejimo kodas", max_length=8, unique=True, null=True, blank=True)
    link_code_expires_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_etsy(self):
        return self.platform == "etsy"

    @property
    def is_woo(self):
        return self.platform == "woo"

    def branded(self, text):
        """Bendro kodo pranešimuose parašyta Shopify, o vartotojas turi matyti savo platformą."""
        return text.replace("Shopify", self.get_platform_display())

    @property
    def can_read_all_orders(self):
        """Be šios teisės Shopify rodo tik paskutinių 60 dienų užsakymus."""
        return "read_all_orders" in self.scopes.split(",")

    @property
    def can_read_customers(self):
        """Su šia teise matomas PVM kodas, kurį pirkėjas įvedė Shopify apmokėjimo lange."""
        return "read_customers" in self.scopes.split(",")

    # Nustatymai
    import_from = models.DateField("Importuoti užsakymus nuo", null=True, blank=True)
    sf_series = models.CharField("SF serija", max_length=20, blank=True, default="")
    credit_series = models.CharField("Kreditinių serija", max_length=20, blank=True, default="")
    invoice_language = models.CharField("Sąskaitų kalba", max_length=5, choices=LANGUAGES, default="lt")
    vat_payer_mode = models.CharField(max_length=10, choices=VAT_PAYER_CHOICES, default="auto")
    vat_payer_until = models.DateField(
        "PVM mokėtojas iki (imtinai)", null=True, blank=True,
        help_text="Jei įmonė išregistruota iš PVM mokėtojų",
    )
    former_vat_code = models.CharField(
        "PVM kodas", max_length=50, blank=True, default="",
        help_text="Rodomas PVM sąskaitose. Jei tuščias, imamas iš įmonės profilio",
    )
    vat_country_source = models.CharField(max_length=10, choices=VAT_COUNTRY_CHOICES, default="shipping")
    use_shop_vat = models.BooleanField(
        "Naudoti parduotuvės PVM tarifus", default=True,
        help_text="Jei išjungta, užsakymo PVM nepaisoma ir tarifą visada parenka DokSkenas",
    )
    oss_enabled = models.BooleanField("Taikau OSS", default=False)

    # Nuo kada tikrinti pasikeitusius užsakymus
    scan_from = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "docscanner_app"

    def __str__(self):
        return self.shop_domain


class ShopifyDocument(models.Model):
    """Shopify užsakymas arba grąžinimas ir iš jo sukurtas dokumentas. Saugo nuo dublių."""

    KIND_CHOICES = [("order", "Užsakymas"), ("edit", "Užsakymo papildymas"), ("refund", "Grąžinimas")]
    STATUS_CHOICES = [
        ("created", "Sukurta"),
        ("review", "Reikia patikrinti"),
        ("waiting", "Laukiama pinigų grąžinimo"),
        ("skipped", "Praleista"),
    ]

    store = models.ForeignKey(ShopifyStore, on_delete=models.CASCADE, related_name="documents")
    company_profile = models.ForeignKey(
        "docscanner_app.CompanyProfile", on_delete=models.CASCADE, related_name="shopify_documents",
    )
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    shopify_id = models.CharField(max_length=32)
    order_id = models.CharField(max_length=32, db_index=True)
    order_name = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    reason = models.CharField(max_length=500, blank=True, default="")
    warnings = models.JSONField(default=list, blank=True)
    invoice = models.ForeignKey(
        "docscanner_app.Invoice", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="shopify_documents",
    )
    # Eilutės su PVM: pagal jas skaičiuojami vėlesni daliniai grąžinimai
    lines = models.JSONField(default=list, blank=True)
    # Pirkėjo duomenys, kokius įrašė sinchronizavimas: pagal juos matyti, ką vartotojas pakeitė pats
    buyer = models.JSONField(default=dict, blank=True)
    credits_used = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "docscanner_app"
        constraints = [
            models.UniqueConstraint(
                fields=["store", "company_profile", "kind", "shopify_id"],
                name="uq_shopify_document",
            ),
        ]
        indexes = [
            models.Index(fields=["store", "status"], name="idx_shopify_doc_status"),
        ]

    def __str__(self):
        return f"{self.order_name} {self.kind} {self.status}"


class ShopifySync(models.Model):
    """Vienas vartotojo paleistas sinchronizavimas arba sukurtų sąskaitų perskaičiavimas."""

    MODE_CHOICES = [("import", "Naujų užsakymų importas"), ("recalc", "Perskaičiavimas")]

    STATUS_CHOICES = [
        ("queued", "Eilėje"),
        ("processing", "Vykdoma"),
        ("done", "Baigta"),
        ("no_credits", "Pritrūko kreditų"),
        ("failed", "Klaida"),
    ]

    store = models.ForeignKey(ShopifyStore, on_delete=models.CASCADE, related_name="syncs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="queued")
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="import")
    include_exported = models.BooleanField(default=False)
    details = models.JSONField(default=list, blank=True)
    date_from = models.DateField(null=True, blank=True)
    date_to = models.DateField(null=True, blank=True)
    max_documents = models.PositiveIntegerField(null=True, blank=True)
    total = models.PositiveIntegerField(default=0)
    processed = models.PositiveIntegerField(default=0)
    since = models.DateField("Nuo kada tikrinta", null=True, blank=True)
    created_count = models.PositiveIntegerField("Sukurta dokumentų", default=0)
    credit_count = models.PositiveIntegerField("Iš jų kreditinių", null=True, blank=True)
    existing_count = models.PositiveIntegerField("Praleista, nes jau sukurta", null=True, blank=True)
    review_count = models.PositiveIntegerField(default=0)
    credits_used = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "docscanner_app"
        ordering = ["-id"]


class EtsyOrder(models.Model):
    """Užsakymas iš įkeltų Etsy failų. Reikalingas sąskaitai sukurti ir vėliau perskaičiuoti."""

    store = models.ForeignKey(ShopifyStore, on_delete=models.CASCADE, related_name="etsy_orders")
    order_id = models.CharField(max_length=32)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "docscanner_app"
        constraints = [models.UniqueConstraint(fields=["store", "order_id"], name="uq_etsy_order")]


class WooConnect(models.Model):
    """Pradėtas WooCommerce prijungimas: laukiame, kol parduotuvė atsiųs raktus."""

    token = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    company_profile = models.ForeignKey("docscanner_app.CompanyProfile", on_delete=models.CASCADE, related_name="+")
    base = models.CharField("Parduotuvės adresas", max_length=250)
    import_from = models.DateField()
    key_encrypted = models.TextField(blank=True, default="")
    secret_encrypted = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "docscanner_app"


class ShopifyPrivacyRequest(models.Model):
    """GDPR užklausos iš Shopify. Įvykdyti per 30 dienų."""

    topic = models.CharField(max_length=50)
    shop_domain = models.CharField(max_length=255)
    payload = models.JSONField(default=dict)
    handled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "docscanner_app"


# Prijungia signalus (JAV mokestis PayPal užsakymuose)
from . import etsy_tax  # noqa: E402,F401
