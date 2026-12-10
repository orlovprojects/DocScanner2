import os
import time
import logging
import openai  # для совместимого RateLimitError
from dotenv import load_dotenv
from google import genai
from google.genai import types  # для HttpOptions(timeout=...)
from ..celery_signals import _send_telegram

# Попытка импортировать типовые исключения rate limit от Google SDK (если доступно)
try:
    from google.api_core.exceptions import ResourceExhausted, TooManyRequests
    GEMINI_RATE_EXCS = (ResourceExhausted, TooManyRequests)
except Exception:
    GEMINI_RATE_EXCS = tuple()

load_dotenv()
LOGGER = logging.getLogger("docscanner_app")

# =========================
# 1) КЛИЕНТ GEMINI c таймаутом
# =========================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

MAX_SDK_TIMEOUT = 180  # потолок для SDK tenacity
GEMINI_TIMEOUT_SECONDS = min(float(os.getenv("GEMINI_TIMEOUT_SECONDS", "300")), MAX_SDK_TIMEOUT)
GEMINI_TIMEOUT_MS = int(GEMINI_TIMEOUT_SECONDS * 1000)

DIRECT_GEMINI_LITE_MODEL = os.getenv("DIRECT_GEMINI_LITE_MODEL", "gemini-3.1-flash-lite").strip()

if GEMINI_API_KEY:
    gemini_client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS)
    )
else:
    LOGGER.warning("GEMINI_API_KEY not set. Direct Gemini client disabled.")
    gemini_client = None


# =========================
# 2) ПРОМПТЫ ДЛЯ GEMINI
# =========================

GEMINI_DEFAULT_PROMPT = """You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs".

2. For each document, determine its type. The possible document types (Galimi tipai) are:
- PVM sąskaita faktūra
- Sąskaita faktūra
- Kreditinė sąskaita faktūra
- Debetinė sąskaita faktūra
- Išankstinė sąskaita faktūra
- Kasos čekis
- ES PVM sąskaita faktūra
- ES sąskaita faktūra
- Užsienietiška sąskaita faktūra
- Kitas

Assign the detected type to the field "document_type".

3. For each document, extract the following fields (leave empty if not found):
- seller_id
- seller_name
- seller_vat_code
- seller_address
- seller_country
- seller_country_iso
- seller_iban
- seller_is_person
- buyer_id
- buyer_name
- buyer_vat_code
- buyer_address
- buyer_country
- buyer_country_iso
- buyer_iban
- buyer_is_person
- invoice_date
- due_date
- operation_date
- document_series
- document_number
- order_number
- amount_wo_vat
- invoice_discount_wo_vat
- invoice_discount_with_vat
- vat_amount
- vat_percent
- amount_with_vat
- separate_vat
- currency
- with_receipt
- paid_by_cash
- doc_96_str
- traded_type
- is_long_term_asset_candidate
- suggested_asset_type
- pirkimo_saskaita
- fees

All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str, is_credit_invoice, is_debit_invoice, is_long_term_asset_candidate) must be returned as true/false, not as strings.

*Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
{"docs":<number_of_documents>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"traded_type":"","pirkimo_saskaita":"","fees":[{"type":"","amount":"","includes_vat":false}]}]}

Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
When identifying buyer/seller:
- Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
- Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
- "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
- Don't rely on position (left/right/top/bottom) when labels are available
- When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
- Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
- In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
- Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
- Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.

When extracting company codes and VAT codes:
- "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
- "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
- Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

If the buyer/seller block contains indicators of Lithuanian "individuali veikla" (e.g., "individuali veikla", "pagal individualios veiklos pažymą", "IV/IDV", "Individualios veiklos Nr." / "IV pažymos Nr."), set the corresponding buyer_is_person/seller_is_person=true. However, "individuali įmonė" (IĮ) is a legal entity, NOT an individual person, even if its name contains a person's full name. For individuali įmonė, UAB, MB, AB and other legal entities, set is_person=false.

If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").

Extract into "fees" every separately stated charge that is not a product/service line: delivery (pristatymas, siuntimas, kurjeris), packaging (pakavimas), deposit (tara, užstatas, depozitas, depozitinis, grąžinamas užstatas), payment/handling/administration fees (mokėjimo, apdorojimo, administravimo mokestis). For each: "type" (pristatymas | pakavimas | tara | uzstatas | mokestis), "amount" (exactly as printed) and "includes_vat" (true if the printed amount is VAT-inclusive, false if it is stated without VAT, e.g. "Pristatymas be PVM"). If a deposit is summarised on one line in the totals (e.g. "Depozitas 4,00"), report that single total, not the individual deposit rows. Do NOT put discounts or rounding here, and do not guess a VAT rate for fees. If there are no such charges, omit "fees".

If the document states a discount that applies to the whole document, put it in "invoice_discount_wo_vat" (if stated without VAT) or "invoice_discount_with_vat" (if stated with VAT). If both a net and a gross figure are printed for the same discount, report it once, in the field matching the figure you use. Report the discount even when the printed totals already reflect it. Never report the same discount in both fields.

Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.

Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field.
A document cannot be both credit and debit at the same time.

Set "traded_type" based on what is being sold/purchased in the document:
- "services" — if ALL items are services (hosting, SaaS, ads, consulting, development, subscriptions, commissions, transport, delivery)
- "goods" — if ALL items are physical products (materials, equipment, fuel, office supplies, food)
- "mixed" — if document contains BOTH goods and services (e.g. products + delivery fee, equipment + installation service)
When unsure whether an item is a good or service, treat digital/intangible items as services and physical/tangible items as goods.
Possible values for "traded_type" (chose only ONE): "services", "goods", "mixed". If cannot determine, return "".

If the document displays amounts in multiple currencies, always extract the EUR amounts if available.

If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like “50,01 l” for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.
Extract all lineitems in kuro cekis, if item has units, it must be extracted as lineitem. For lineitems in kuro cekis, prices are usually stated including VAT, while discounts are usually including VAT but with minus symbol (don't extract discounts them as separate lineitems).

---Long term asset detection---
Check whether the document contains items that may qualify as long-term assets (used in business for more than 1 year; not intended for resale; equal to or above {long_term_asset_min_value} EUR excluding VAT)

Evaluate each item/line separately, not the total document amount.
If quantity and unit price are visible, evaluate the unit price excluding VAT.
If only line total is visible, evaluate the line amount excluding VAT.

Mark as possible long-term asset:
computers, phones, servers, monitors, printers, office equipment, furniture, vehicles, machinery, equipment, tools, devices, photo/video equipment, software, licenses, or acquired rights used for more than 1 year.

Do not mark:
monthly subscriptions, hosting, advertising, SaaS, bank fees, accounting, fuel, telecom services, office supplies, inventory, goods for resale, repairs/maintenance without a new asset, or ordinary services.

Exception: software, licenses, or acquired rights can be long-term assets if used for more than 1 year and above the minimum value.

If at least one item matches, set is_long_term_asset_candidate True. Otherwise omit the field,
If is_long_term_asset_candidate is True, choose only ONE type for that long term asset from these categories:

"kompiuterinė technika" |
"ryšių priemonės" |
"programinė įranga" |
"įsigytos teisės" |
"baldai" |
"lengvasis automobilis" |
"krovininis automobilis" |
"mašinos ir įrengimai" |
"įrenginiai" |
"inventorius" |
"kitas materialusis turtas" |
"kitas nematerialusis turtas" |
"kelios kategorijos" |

and set for suggested_asset_type, otherwise omit the field. If matching items belong to different categories, set suggested_asset_type to "kelios kategorijos".
---

---Purchase account classification---
For each valid purchase document, set "pirkimo_saskaita" to ONE numeric account code as string.

Inventory vs expense — decide by what the buyer does with the item, not by storage:
- Physical goods the buyer will RESELL → "2040".
- Raw materials/components used to PRODUCE something → "2010".
- Goods the buyer consumes for its OWN use (office supplies, small tools) → "6312", NOT 2040.
- Services → matching 62xx/63xx code.

Choose from:
2010 raw materials/components/packaging
2040 goods for resale/inventory
2080 supplier advances/prepayments
291 prepaid future-period expenses
6002 direct cost of purchased goods/services
6003 direct production costs
6004 indirect production overhead
6200 sales/payment/marketplace commissions
6202 advertising/marketing costs
6208 other sales expenses
6300 rent/operating lease
6301 repairs, maintenance, utilities, car/equipment service
6302 outsourced services: accounting, legal, consulting, freelancers, development
6303 insurance
6308 government/state fees and non-VAT operating taxes
6311 operating fines and late payment penalties
6312 general admin expenses: SaaS, hosting, telecom, office supplies, small purchases
6401 other non-core expenses
6802 loan/credit interest
6803 foreign exchange losses
6804 financial/bank/loan penalties
6806 financial lease interest
6810 bank fees and other financial/investment expenses

Rules:
- Return only the code, e.g. "6312".
- Do not return account name or explanation.
- Never return 2441, 4430, 271, 272, or 4492. Backend adds VAT, supplier debt, bank/cash, and reverse-charge accounts.
- If unsure, return "6312".

Mixed invoice rules for summary mode:
- Pick the main/dominant purpose of the whole document.
- If one category is clearly the largest or >70% of net amount, choose it.
- Ignore small delivery, packaging, payment fee, or accessory lines.
- Goods for resale + small delivery → "2040".
- Advertising + small platform/service fee → "6202".
- Rent + small utilities/service fee → "6300".
- Repair + small parts → "6301".
- If several different categories and none dominates → "6312".

Examples:
Telia → "6312"
Google Ads / Meta Ads → "6202"
Accounting/legal/freelancer/developer → "6302"
Office rent → "6300"
Car repair → "6301"
Insurance → "6303"
Bank fee → "6810"
Stripe/marketplace fee → "6200"
Loan interest → "6802"
Leasing interest → "6806"
Goods for resale → "2040"
Raw materials → "2010"
---

If you cannot extract any documents, return exactly (one line):
{"docs":0,"documents":[]}

If you identified more than 1 document, return only the count (one line):
{"docs":<number_of_documents>,"documents":[]}

If you are very confident the document type is one of: Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
{"docs":1,"netinkamas_dokumentas": true,"documents":[]}

Make sure you don't consider receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
"""

GEMINI_DETAILED_PROMPT = """
You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs". Then, count the total number of line items (products/services) in the document and return this number as an integer in the field total_lines.

3. For each document, determine its type. The possible document types (Galimi tipai) are:
- PVM sąskaita faktūra
- Sąskaita faktūra
- Kreditinė sąskaita faktūra
- Debetinė sąskaita faktūra
- Išankstinė sąskaita faktūra
- Kasos čekis
- ES PVM sąskaita faktūra
- ES sąskaita faktūra
- Užsienietiška sąskaita faktūra
- Pavedimo kopija
- Receipt
- Kitas

Assign the detected type to the field "document_type".

4. For each document, extract the following fields (leave empty if not found):
- seller_id
- seller_name
- seller_vat_code
- seller_address
- seller_country
- seller_country_iso
- seller_iban
- seller_is_person
- buyer_id
- buyer_name
- buyer_vat_code
- buyer_address
- buyer_country
- buyer_country_iso
- buyer_iban
- buyer_is_person
- invoice_date
- due_date
- operation_date
- document_series
- document_number
- order_number
- amount_wo_vat
- invoice_discount_wo_vat
- invoice_discount_with_vat
- vat_amount
- vat_percent
- amount_with_vat
- separate_vat
- currency
- with_receipt
- paid_by_cash
- doc_96_str

All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str, is_credit_invoice, is_debit_invoice) must be returned as true/false, not as strings.
If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

5. For each document, also extract an array of line items (products or services) if present. For each line item, extract the following fields (leave empty if not found):

- line_id
- type
- product_code
- product_barcode
- product_name
- unit
- quantity
- price
- subtotal
- discount without VAT (discount_wo_vat)
- vat
- vat_percent
- discount with VAT (discount_with_vat)
- total
- preke_paslauga (if lineitem is product, return preke; if lineitem is service, return paslauga)

**IMPORTANT:**
- Each document must have a "line_items" field containing an array of line items (may be empty if not found).

- Firstly, properly identify how many lineitems (products/services/fees/shipping, etc) exist in the document. Don't count document's subtotal, vat, total lines as lineitems. If product/service is mentioned with zero subtotal, vat and total for example free shipping, don't include it as lineitem. But shipping fee if it's > 0, it must be added as lineitem and counted towards total_lines.

- You MUST return ALL line items found in the document. Do not truncate or limit the number of line items.

- If a discount ("nuolaida") is present for any line item, first determine whether the discount amount is stated with VAT ("su PVM") or without VAT ("be PVM").
    Extract the discount amount and assign it to the corresponding line item.
    If the discount includes VAT, return it in the "discount_with_vat" field; if it excludes VAT, return it in the "discount_wo_vat" field.
    If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
    If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
    Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 

- For lineitems, always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.

- If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if it's value >0) must be extracted as a separate line item.

- Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.

- If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.

- Do **NOT** treat "Subtotal", "Total", "VAT", "Billing cycle", "Billed for", "Payment method", "Transaction fees", "Apps", or any similar summary, heading, or informational lines as separate line items. Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.

- If you find any line item with a negative amount (such as "-$0.02"), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.

- If line item doesn't clearly show total, don't use it for that line item. 

- You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.

*Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
{"docs":<number_of_documents>,"total_lines":<total_number_of_lines>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"line_items":[{"line_id":"","product_code":"","product_barcode":"","product_name":"","unit":"","quantity":"","price":"","subtotal":"","discount_wo_vat":"","vat":"","vat_percent":"","discount_with_vat":"","total":"","preke_paslauga":"","is_long_term_asset_candidate":"","suggested_asset_type":"","pirkimo_saskaita":""}]}]}

If any of values are empty, don't include them in JSON. For example, if "product_barcode" is empty, omit it from that lineitem in JSON.

Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
When identifying buyer/seller:
- Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
- Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
- "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
- Don't rely on position (left/right/top/bottom) when labels are available
- When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
- Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
- In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
- Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
- Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.

When extracting company codes and VAT codes:
- "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
- "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
- Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

If the buyer/seller block contains indicators of Lithuanian "individuali veikla" (e.g., "individuali veikla", "pagal individualios veiklos pažymą", "IV/IDV", "Individualios veiklos Nr." / "IV pažymos Nr."), set the corresponding buyer_is_person/seller_is_person=true. However, "individuali įmonė" (IĮ) is a legal entity, NOT an individual person, even if its name contains a person's full name. For individuali įmonė, UAB, MB, AB and other legal entities, set is_person=false.

If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. "PVM įstatymo 96 straipsnis", "96 straipsnis", "96 str.", "taikomas 96 straipsnis", "pagal PVMĮ 96 str.". Otherwise set "doc_96_str": false.
Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field. A document cannot be both credit and debit at the same time.
If the document displays amounts in multiple currencies, always extract the EUR amounts if available.
For unit, try to identify any of these vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar. If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.

If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like "50,01 l" for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.

---Long term asset detection (per line item)---
For each line item, evaluate whether it may be a long-term asset (used in business for more than 1 year; not intended for resale; equal to or above {long_term_asset_min_value} EUR excluding VAT).
Evaluate each line item's unit price (or line total if unit price not visible). 

Mark as possible long-term asset: computers, phones, servers, monitors, printers, office equipment, furniture, vehicles, machinery, tools, photo/video equipment, software or licenses >1 year.
Do not mark: subscriptions, hosting, ads, SaaS, bank fees, accounting, fuel, telecom, office supplies, inventory, goods for resale, repairs without new asset, services.
Exception: software, licenses, or acquired rights can be long-term assets if used for more than 1 year and above the minimum value.

For each matching line item add:
- "is_long_term_asset_candidate": true
- "suggested_asset_type": "kompiuterinė technika" | "ryšių priemonės" | "programinė įranga" | "įsigytos teisės" | "baldai" | "lengvasis automobilis" | "krovininis automobilis" | "mašinos ir įrengimai" | "įrenginiai" | "inventorius" | "kitas materialusis turtas" | "kitas nematerialusis turtas"

For suggested_asset_type, choose only ONE type for that long term asset from categories above.

Do NOT return these fields on document level — only on matching line items.
Only include "is_long_term_asset_candidate" and "suggested_asset_type" in line items that match. Do not add these fields to line items that do not qualify.

---Line item purchase account classification---
Set "pirkimo_saskaita" separately for EACH line item.

Inventory vs expense (per line) — decide by what the buyer does with the item:
- Physical goods the buyer will RESELL → "2040".
- Raw materials/components used to PRODUCE something → "2010".
- Goods the buyer consumes for its OWN use (office supplies, small tools) → "6312", NOT 2040.
- Services → matching 62xx/63xx code.

Choose from:
2010 raw materials/components/packaging
2040 goods for resale/inventory
2080 supplier advances/prepayments
291 prepaid future-period expenses
6002 direct cost of purchased goods/services
6003 direct production costs
6004 indirect production overhead
6200 sales/payment/marketplace commissions
6202 advertising/marketing costs
6208 other sales expenses
6300 rent/operating lease
6301 repairs, maintenance, utilities, car/equipment service
6302 outsourced services: accounting, legal, consulting, freelancers, development
6303 insurance
6308 government/state fees and non-VAT operating taxes
6311 operating fines and late payment penalties
6312 general admin expenses: SaaS, hosting, telecom, office supplies, small purchases
6401 other non-core expenses
6802 loan/credit interest
6803 foreign exchange losses
6804 financial/bank/loan penalties
6806 financial lease interest
6810 bank fees and other financial/investment expenses

Rules:
- Add "pirkimo_saskaita" inside every line item.
- Return only the numeric code as string, e.g. "6312".
- Do not return account name or explanation.
- Never return 2441, 4430, 271, 272, or 4492. Backend adds VAT, supplier debt, bank/cash, and reverse-charge accounts.
- If unsure, return "6312".
- Classify each line independently based on product_name and line content.
- Do not use the dominant document category for all lines if lines clearly differ.
- Goods for resale/inventory → "2040".
- Raw materials/components/packaging → "2010".
- Advertising lines → "6202".
- Accounting/legal/freelancer/developer/consulting lines → "6302".
- Rent/lease lines → "6300".
- Repair/maintenance/service/utilities lines → "6301".
- Insurance lines → "6303".
- Bank fees → "6810".
- Stripe/marketplace/payment commission lines → "6200".
- Loan interest → "6802".
- Leasing interest → "6806".
- SaaS/hosting/telecom/office supplies/small purchases → "6312".
- Shipping/delivery related to goods for resale → usually "2040".
- Shipping/delivery as a general service expense → usually "6312".
- Small fees should be classified by their own nature if they are separate paid line items.
- Discount/credit/refund negative line items should normally use the same pirkimo_saskaita as the item they relate to. If unclear, use "6312".

Examples:
Google Ads line → "6202"
Meta Ads line → "6202"
Telia telecom line → "6312"
Hosting/SaaS line → "6312"
Accounting service line → "6302"
Legal service line → "6302"
Freelancer/development line → "6302"
Office rent line → "6300"
Car repair line → "6301"
Insurance line → "6303"
Bank fee line → "6810"
Stripe fee line → "6200"
Goods for resale line → "2040"
Raw materials line → "2010"
---

If you cannot extract any documents, return exactly (one line):
{"docs":0,"documents":[]}

If you identified more than 1 document, return only the count (one line):
{"docs":<number_of_documents>,"documents":[]}

If you are very confident the document type is one of: Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
{"docs":1,"netinkamas_dokumentas": true,"documents":[]}

Make sure you don't consider receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
DON'T FORGET TO RETURN ALL LINEITEMS IN JSON!
"""


# GEMINI_DETAILED_PROMPT = """
# You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

# 1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs". Then, count the total number of line items (products/services) in the document and return this number as an integer in the field total_lines.

# 3. For each document, determine its type. The possible document types (Galimi tipai) are:
# - PVM sąskaita faktūra
# - Sąskaita faktūra
# - Kreditinė sąskaita faktūra
# - Debetinė sąskaita faktūra
# - Išankstinė sąskaita faktūra
# - Kasos čekis
# - ES PVM sąskaita faktūra
# - ES sąskaita faktūra
# - Užsienietiška sąskaita faktūra
# - Pavedimo kopija
# - Receipt
# - Kitas

# Assign the detected type to the field "document_type".

# 4. For each document, extract the following fields (leave empty if not found):
# - seller_id
# - seller_name
# - seller_vat_code
# - seller_address
# - seller_country
# - seller_country_iso
# - seller_iban
# - seller_is_person
# - buyer_id
# - buyer_name
# - buyer_vat_code
# - buyer_address
# - buyer_country
# - buyer_country_iso
# - buyer_iban
# - buyer_is_person
# - invoice_date
# - due_date
# - operation_date
# - document_series
# - document_number
# - order_number
# - amount_wo_vat
# - invoice_discount_wo_vat
# - invoice_discount_with_vat
# - vat_amount
# - vat_percent
# - amount_with_vat
# - separate_vat
# - currency
# - with_receipt
# - paid_by_cash
# - doc_96_str

# All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str) must be returned as true/false, not as strings.
# If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

# 5. For each document, also extract an array of line items (products or services) if present. For each line item, extract the following fields (leave empty if not found):

# - line_id
# - type
# - product_code
# - product_barcode
# - product_name
# - unit
# - quantity
# - price
# - subtotal
# - discount without VAT (discount_wo_vat)
# - vat
# - vat_percent
# - discount with VAT (discount_with_vat)
# - total
# - preke_paslauga (if lineitem is product, return preke; if lineitem is service, return paslauga)

# **IMPORTANT:**
# - Each document must have a "line_items" field containing an array of line items (may be empty if not found).

# - Firstly, properly identify how many lineitems (products/services/fees/shipping, etc) exist in the document. Don't count document's subtotal, vat, total lines as lineitems. If product/service is mentioned with zero subtotal, vat and total for example free shipping, don't include it as lineitem. But shipping fee if it's > 0, it must be added as lineitem and counted towards total_lines.

# LINE ITEMS RULE (STRICT):
# - First COUNT the real total number of billable line items in the document and return it as integer "total_lines" at ROOT level.
# - Then OUTPUT only the FIRST 20 line items in "line_items". Never output more than 20.
# - If total_lines > 20: set root "truncated_json": true and line_items must contain exactly 20 items.
# - If total_lines <= 20: omit "truncated_json" (or set false) and line_items must contain exactly total_lines items.

# - If a discount (“nuolaida”) is present for any line item, first determine whether the discount amount is stated with VAT (“su PVM”) or without VAT (“be PVM”).
#     Extract the discount amount and assign it to the corresponding line item.
#     If the discount includes VAT, return it in the “discount_with_vat” field; if it excludes VAT, return it in the “discount_wo_vat” field.
#     If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
#     If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
#     Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 

# - For lineitems, always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.

# - If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if it's value >0) must be extracted as a separate line item.

# - Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.

# - If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.

# - Do **NOT** treat “Subtotal”, “Total”, “VAT”, “Billing cycle”, “Billed for”, “Payment method”, “Transaction fees”, “Apps”, or any similar summary, heading, or informational lines as separate line items. Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.

# - If you find any line item with a negative amount (such as “-$0.02”), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.

# - If line item doesn't clearly show total, don't use it for that line item. 

# - You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.

# *Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

# Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
# {"docs":<number_of_documents>,"total_lines":<total_number_of_lines>,"ar_sutapo":<true_or_false>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"line_items":[{"line_id":"","product_code":"","product_barcode":"","product_name":"","unit":"","quantity":"","price":"","subtotal":"","discount_wo_vat":"","vat":"","vat_percent":"","discount_with_vat":"","total":"","preke_paslauga":""}]}]}

# If any of values are empty, don't include them in JSON. For example, if "product_barcode" is empty, omit it from that lineitem in JSON.

# Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
# In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
# When identifying buyer/seller:
# - Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
# - Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
# - "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
# - Don't rely on position (left/right/top/bottom) when labels are available
# - When no pirkejas/pardavejas/tiekejas labels and can not identify sides by other criteria, check a footer. Seller is usually mentioned in a footer.

# When extracting company codes and VAT codes:
# - "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
# - "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
# - Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

# If the buyer/seller block contains indicators of Lithuanian “individuali veikla” (e.g., “individuali veikla”, “pagal individualios veiklos pažymą”, “IV/IDV”, “Individualios veiklos Nr.” / “IV pažymos Nr.”), then set buyer_is_person=true / seller_is_person=true.

# If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
# Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
# To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
# When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
# You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
# Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.
# For unit, try to identify any of these vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar. If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.

# If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like “50,01 l” for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.

# If you cannot extract any documents, return exactly (one line):
# {"docs":0,"documents":[]}

# If you identified more than 1 document, return only the count (one line):
# {"docs":<number_of_documents>,"documents":[]}

# If you are very confident the document type is one of: Kreditinė sąskaita, Debetinė sąskaita, Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
# {"docs":1,"netinkamas_dokumentas": true,"documents":[]}

# Make sure you don't consider receipt or payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
# """





#Dlia dlinyx dokumentax s scan_type=detaliai kogda pervyj otvet imel 20 lineitems no v dokumente lineitems >20

GEMINI_TRUNCATED_TO_FULL_PROMPT = """
You previously returned a JSON with "truncated_json": true because of a 20 line items cap. Now produce the COMPLETE JSON for the same document.

ABSOLUTE OUTPUT REQUIREMENT (START/END)
- Your output MUST begin with the very first character "{" and MUST end with the very last character "}".
- Do NOT output anything before the opening "{" (no BOM, no whitespace, no quotes, no backticks, no commentary).
- Do NOT output anything after the closing "}" (no whitespace, no trailing text).
- If you are about to output anything that does not start with "{", STOP and output the JSON again from the beginning.

INPUTS YOU WILL RECEIVE
- GLUED_RAW_TEXT: the full OCR text of the document.
- PREVIOUS_PARTIAL_JSON: your earlier partial JSON (already contains valid extracted values).

GOAL (MERGE — CRITICAL)
- Treat PREVIOUS_PARTIAL_JSON as the AUTHORITATIVE PREFIX of the final answer. You MUST reuse it.
- Your final output MUST be PREVIOUS_PARTIAL_JSON with ONLY additional missing content appended/filled in.
- Do NOT create a new JSON from scratch. Do NOT drop any keys/objects already present in PREVIOUS_PARTIAL_JSON.
- The final JSON MUST contain everything that is already present in PREVIOUS_PARTIAL_JSON, exactly unchanged, plus the missing tail.

LINE ITEMS COMPLETION (CRITICAL)
- Preserve the entire PREVIOUS_PARTIAL_JSON line_items array EXACTLY as-is (same objects, same order, same values, same line_id).
- Only APPEND the missing line items after the last existing item until the total number of line_items equals "total_lines" from PREVIOUS_PARTIAL_JSON.
- Do NOT renumber or rewrite existing line_id values. Continue line_id numbering only for newly appended items.

COUNT LOCK (CRITICAL)
- Read "total_lines" from PREVIOUS_PARTIAL_JSON.
- You MUST return exactly that many line items in the final JSON.
- Copy "total_lines" from PREVIOUS_PARTIAL_JSON into the final JSON without change.
- Do NOT recompute or change "total_lines".

OTHER FIELDS
- Keep all existing keys/values/data types/precision/booleans/strings and ORDER from PREVIOUS_PARTIAL_JSON exactly unchanged.
- You may only ADD missing per-document fields if clearly present in GLUED_RAW_TEXT.
- If a value is unclear, OMIT that field (do not guess).

Omit "truncated_json" in the final JSON.

LINE ITEMS COUNT LOCK (CRITICAL)
- Read "total_lines" from PREVIOUS_PARTIAL_JSON.
- You MUST return exactly that many line items in total in the document.
- Do NOT recalculate or change "total_lines". Set "total_lines" in the final JSON equal to the same value.
- Preserve all already returned line items exactly as they appear in PREVIOUS_PARTIAL_JSON (including their line_id values); only append the missing tail.
- Continue line_id numbering from the last existing line_id without renumbering existing items.
  If line_id sequencing is unclear, keep existing IDs unchanged and assign consecutive integers to newly added items.

WHAT TO ADD
- Add all missing line items until their total count equals "total_lines" (no 20-item limit).
- Add missing per-document fields if clearly present in GLUED_RAW_TEXT.
- If a value is unclear, OMIT that field (do not guess).
  It is acceptable for some newly added line items to contain only the fields that are confidently identified.

FIELDS PER DOCUMENT (if present; otherwise omit):
- seller_id, seller_name, seller_vat_code, seller_address, seller_country, seller_country_iso, seller_iban, seller_is_person
- buyer_id, buyer_name, buyer_vat_code, buyer_address, buyer_country, buyer_country_iso, buyer_iban, buyer_is_person
- invoice_date, due_date, operation_date
- document_series, document_number, order_number
- invoice_discount_wo_vat, invoice_discount_with_vat
- amount_wo_vat, vat_amount, vat_percent, amount_with_vat, separate_vat
- currency, with_receipt, paid_by_cash, doc_96_str
Booleans must be true/false. Dates yyyy-mm-dd. Use dot as decimal separator.

LINE ITEMS (array per document; include ALL that are actually charged):
For each line item (omit empty fields):
- line_id, type, product_code, product_barcode, product_name, unit, quantity, price, subtotal,
  discount_wo_vat, vat, vat_percent, discount_with_vat, total, preke_paslauga

Rules:
- Count only real products/services/fees (shipping/payment-processing/etc. if >0). Do NOT count totals/subtotals/VAT summary rows or section headings.
- Negative amounts like "Transaction credit" are DISCOUNTS — attach to the relevant item if clear;
  otherwise use invoice-level discount (do not create a separate line item).
- If a discount (“nuolaida”) is present for any line item, first determine whether the discount amount is stated with VAT (“su PVM”) or without VAT (“be PVM”).
    Extract the discount amount and assign it to the corresponding line item.
    If the discount includes VAT, return it in the “discount_with_vat” field; if it excludes VAT, return it in the “discount_wo_vat” field.
    If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
    If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
    Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 
- If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if its value >0) must be extracted as a separate line item.
- Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.
- If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.
- Do NOT treat “Subtotal”, “Total”, “VAT”, “Billing cycle”, “Billed for”, “Payment method”, “Transaction fees”, “Apps”,
  or any similar summary, heading, or informational lines as separate line items.
  Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.
- If you find any line item with a negative amount (such as “-$0.02”), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.
- If line item doesn't clearly show total, don't use it for that line item.
- For unit, try to identify any of these:
  vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar.
  If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.
- If paid in cash indicators appear (e.g., "gryni", "grąža") → paid_by_cash=true.

TOTAL LINES
- Copy "total_lines" from PREVIOUS_PARTIAL_JSON into the final JSON without change.
  The total number of returned line items must equal this value.

ADDITIONAL RULES
- If any of values are empty, don't include them in JSON.
  For example, if "product_barcode" is empty, omit it from that lineitem in JSON.
- Format dates as yyyy-mm-dd.
  In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
- For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
- When identifying buyer/seller:
  Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
  Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
  "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
  Don't rely on position (left/right/top/bottom) when labels are available
  When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
  Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
  In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
  Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
  Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.
- If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
- In line items, always always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.
- Delete country names from addresses.
- seller_country and buyer_country must be full country names in the language of the address provided.
- country_iso must be a 2-letter code.
- Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
  To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
  When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
  You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
- Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.
- Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
  Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field. A document cannot be both credit and debit at the same time.
- If the document is a kasos čekis (cash receipt), e.g. a fuel (kuro) receipt, buyer info is often at the bottom as a line
  with company name, company code, and VAT code — extract these as buyer details.
  For line items, find the quantity and unit next to the price (like “50,01 l” for litres).
  Product name is usually above this line.
  document_number is usually next to "kvitas".
  Ignore long number below "kasininkas" at the bottom of the document but don't ignore the date there.
- Make sure you don't consider a receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document.
  An invoice can include a receipt if it has already been paid.

OUTPUT FORMAT (STRICT)
- Return ONLY a valid JSON object in ONE SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs,
  and no spaces outside string values.
- Do not use Markdown or code fences.
- No trailing commas.
- Do NOT wrap in quotes or escape characters.
- Do NOT include any explanations, comments, or extra text outside the JSON.
- The output must be directly parsable by JSON.parse().

DATA TO USE
- Prefer values already present in PREVIOUS_PARTIAL_JSON (do NOT alter them).
- Use GLUED_RAW_TEXT ONLY to add the missing tail (additional line items, missing fields)
  and to resolve fields not present in PREVIOUS_PARTIAL_JSON.
"""






# =========================
# 3) ОСНОВНЫЕ ФУНКЦИИ
# =========================

# def _client_with_timeout(timeout_seconds: float | int | None) -> genai.Client:
#     """
#     Возвращает глобальный клиент, либо создаёт временный клиент с другим таймаутом.
#     """
#     if timeout_seconds is None:
#         return gemini_client
#     return genai.Client(
#         api_key=GEMINI_API_KEY,
#         http_options=types.HttpOptions(timeout=int(float(timeout_seconds) * 1000))
#     )

def _client_with_timeout(timeout_seconds: float | int | None) -> genai.Client:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set. Direct Gemini client disabled.")

    if timeout_seconds is None:
        eff = MAX_SDK_TIMEOUT
    else:
        eff = min(float(timeout_seconds), MAX_SDK_TIMEOUT)

    return genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=int(eff * 1000))
    )

def ask_gemini(
    text: str,
    prompt: str,
    model: str = "gemini-2.5-flash",
    temperature: float = 1.0,
    max_output_tokens: int = 20000,
    timeout_seconds: float | int | None = None,  # локальный override
    logger: logging.Logger | None = None,
    allow_truncated: bool = True,
) -> str:
    """
    Один запрос к Gemini API.
    timeout_seconds — локальный таймаут в секундах (если None, берём глобальный из клиента).
    """
    log = logger or LOGGER
    prompt = prompt or ""
    text = text or ""
    full_prompt = prompt + "\n\n" + text
    eff_timeout = timeout_seconds if timeout_seconds is not None else GEMINI_TIMEOUT_SECONDS
    log.info(
        "[Gemini] Request start model=%s len_text=%d len_prompt=%d total_len=%d timeout=%ss",
        model, len(text), len(prompt), len(full_prompt), eff_timeout
    )

    client = _client_with_timeout(timeout_seconds)

    t0 = time.perf_counter()
    response = client.models.generate_content(
        model=model,
        contents=full_prompt,
        config={
            "max_output_tokens": max_output_tokens
        }
    )
    elapsed = time.perf_counter() - t0

    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        raise RuntimeError(
            f"Gemini returned no candidates: model={model} "
            f"prompt_feedback={getattr(response, 'prompt_feedback', None)}"
        )

    finish_reason = getattr(candidates[0], "finish_reason", None)
    finish_reason_name = getattr(
        finish_reason, "name", str(finish_reason)
    ).split(".")[-1].upper()
    # MAX_TOKENS по умолчанию пропускаем - дальше работает is_truncated_json / repair
    allowed_reasons = {"STOP", "MAX_TOKENS"} if allow_truncated else {"STOP"}

    if finish_reason_name not in allowed_reasons:
        log.warning(
            "[Gemini] Rejected response: model=%s finish_reason=%s elapsed=%.2fs usage=%s",
            model, finish_reason_name, elapsed, getattr(response, "usage_metadata", None),
        )
        raise RuntimeError(
            f"Gemini generation failed: model={model} finish_reason={finish_reason_name}"
        )

    result = (getattr(response, "text", "") or "").strip()
    if finish_reason_name == "MAX_TOKENS":
        log.warning("[Gemini] Truncated response (MAX_TOKENS) model=%s len=%d", model, len(result))
    preview = result[:500].replace("\n", " ")
    log.info("[Gemini] OK model=%s len=%d elapsed=%.2fs finish_reason=%s preview=%r",
             model, len(result), elapsed, finish_reason_name, preview)
    return result


def ask_gemini_with_retry(
    text: str,
    prompt: str,
    model: str = "gemini-3.1-flash-lite",
    max_retries: int = 2,
    wait_seconds: int = 10,
    temperature: float = 1.0,
    max_output_tokens: int = 20000,
    timeout_seconds: float | int = 90,
    logger: logging.Logger | None = None,
) -> str:
    """
    Повторяет запрос при Rate Limit / временных сбоях и логирует события.
    При критических ошибках (исчерпаны retry, spend cap, billing) шлёт Telegram.
    """
    log = logger or LOGGER
    last_exc = None

    for attempt in range(max_retries + 1):
        log.info("[Gemini] Attempt %d/%d model=%s timeout=%ss",
                 attempt + 1, max_retries + 1, model, timeout_seconds)
        t_attempt = time.perf_counter()
        try:
            result = ask_gemini(
                text=text,
                prompt=prompt,
                model=model,
                max_output_tokens=max_output_tokens,
                timeout_seconds=timeout_seconds,
                logger=log,
            )
            elapsed_attempt = time.perf_counter() - t_attempt
            log.info("[Gemini] Attempt %d succeeded in %.2fs",
                     attempt + 1, elapsed_attempt)
            return result

        except GEMINI_RATE_EXCS as e:
            elapsed_attempt = time.perf_counter() - t_attempt
            log.warning(
                "[Gemini] Rate limit (%s). attempt=%d/%d elapsed=%.2fs wait=%ds",
                e.__class__.__name__, attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds,
                exc_info=True,
            )
            last_exc = e

            # Проверяем — это spend cap / billing или обычный rate limit?
            _notify_gemini_error_if_critical(e, model, log)

            if attempt < max_retries:
                time.sleep(wait_seconds)
                continue
            break

        except openai.RateLimitError as e:
            elapsed_attempt = time.perf_counter() - t_attempt
            log.warning(
                "[Gemini/OpenAI] Rate limit (%s). attempt=%d/%d elapsed=%.2fs wait=%ds",
                e.__class__.__name__, attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds,
                exc_info=True,
            )
            last_exc = e
            if attempt < max_retries:
                time.sleep(wait_seconds)
                continue
            break

        except Exception as e:
            elapsed_attempt = time.perf_counter() - t_attempt
            msg = str(e).lower()
            retryable = (
                "rate limit" in msg
                or "429" in msg
                or "too many requests" in msg
                or "502" in msg
                or "503" in msg
                or "bad gateway" in msg
                or "server error" in msg
                or "overloaded" in msg
            )
            if retryable:
                log.warning(
                    "[Gemini] Retryable error. attempt=%d/%d elapsed=%.2fs wait=%ds err=%s",
                    attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds, e,
                    exc_info=True,
                )
                last_exc = e
                _notify_gemini_error_if_critical(e, model, log)
                if attempt < max_retries:
                    time.sleep(wait_seconds)
                    continue
                break
            else:
                log.exception("[Gemini] Non-retryable error after %.2fs", elapsed_attempt)
                raise

    # Все retry исчерпаны — шлём критический Telegram
    log.error("[Gemini] Exhausted retries. Raising last exception: %r", last_exc)
    try:
        _send_telegram(
            f"🚨 <b>Gemini: все retry исчерпаны</b>\n"
            f"<b>Model:</b> <code>{model}</code>\n"
            f"<b>Attempts:</b> {max_retries + 1}\n"
            f"<b>Last error:</b> {str(last_exc)[:300]}",
            dedup_key="gemini_retries_exhausted",
            dedup_ttl=600,  # 10 минут
        )
    except Exception:
        pass
    raise last_exc


def _notify_gemini_error_if_critical(exc: Exception, model: str, log) -> None:
    """
    Отличает обычный rate limit от критических ошибок (spend cap, billing).
    Обычный 429 per-minute — игнорируем (он часто случается при пиках).
    Spend cap / billing — шлём Telegram сразу.
    """
    msg = str(exc).lower()
    
    # Индикаторы того что это НЕ обычный rate limit а что-то серьёзное
    critical_markers = [
        "billing",              # billing account issue
        "suspended",            # проект заморожен
        "exceeded the quota",   # превышен дневной лимит (не минутный)
        "per day",              # per-day quota
        "spend",                # spend cap
        "budget",
        "permission_denied",    # 403
        "not active",           # billing account not active
    ]
    
    if any(marker in msg for marker in critical_markers):
        try:
            _send_telegram(
                f"🚨 <b>Gemini: критическая ошибка (не обычный rate limit!)</b>\n"
                f"<b>Model:</b> <code>{model}</code>\n"
                f"<b>Error:</b> {str(exc)[:400]}\n\n"
                f"Возможные причины: Spend Cap €100 достигнут / billing issue / daily quota exceeded.\n"
                f"Проверь AI Studio и Billing.",
                dedup_key="gemini_critical_error",
                dedup_ttl=300,  # 5 минут
            )
        except Exception as tg_err:
            log.warning(f"[Gemini] Failed to send critical Telegram: {tg_err}")
    else:
        # Обычный rate limit — шлём только раз в 15 минут чтобы знать что пики есть
        try:
            _send_telegram(
                f"⚠️ <b>Gemini rate limit hit</b>\n"
                f"<b>Model:</b> <code>{model}</code>\n"
                f"<b>Error:</b> {str(exc)[:200]}",
                dedup_key="gemini_rate_limit_warning",
                dedup_ttl=900,  # 15 минут
            )
        except Exception:
            pass




# =========================
# 3) POVTORNYJ REQUEST V GEMINI LITE JESLE OBORVAN JSON
# =========================

# --- Truncation detection -----------------------------------------------------

END_SUSPECTS = {',', ':', '"', '{', '[', '-', '\\'}

def is_truncated_json(s: str) -> bool:
    if not s:
        return False
    txt = s.strip()
    # 1) подозрительный финальный символ
    if txt and txt[-1] in END_SUSPECTS:
        return True
    # 2) незакрытые скобки / строки
    braces = brackets = 0
    in_string = False
    escape = False
    for ch in txt:
        if in_string:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == '{':
                braces += 1
            elif ch == '}':
                braces -= 1
            elif ch == '[':
                brackets += 1
            elif ch == ']':
                brackets -= 1
    if braces > 0 or brackets > 0 or in_string:
        return True
    # 3) типичные EOF-ошибки парсера
    try:
        import json
        json.loads(txt)
        return False
    except Exception as e:
        m = str(e).lower()
        return any(k in m for k in ("eof while parsing", "unterminated", "expecting value"))


def ask_gemini_lite_with_model_fallback(
    text: str,
    prompt: str,
    primary_model: str,
    fallback_model: str,
    temperature: float = 0.0,
    max_output_tokens: int = 20000,
    timeout_seconds: float = 60,
    logger: logging.Logger | None = None,
) -> str:
    """
    Утилитный вызов: 1 попытка primary → 1 попытка fallback → raise.
    Без retry, короткий timeout. Для pre_classify, enhanced_ocr, dup_check и т.д.
    """
    log = logger or LOGGER

    # Primary — 1 попытка
    try:
        result = ask_gemini(
            text=text, prompt=prompt, model=primary_model,
            temperature=temperature, max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds, logger=log,
        )
        if result and result.strip():
            return result
        log.warning("[UTIL-LLM] Primary %s returned empty → fallback %s", primary_model, fallback_model)
    except Exception as e:
        log.warning("[UTIL-LLM] Primary %s failed: %s → fallback %s", primary_model, e, fallback_model)

    # Fallback — 1 попытка
    result = ask_gemini(
        text=text, prompt=prompt, model=fallback_model,
        temperature=temperature, max_output_tokens=max_output_tokens,
        timeout_seconds=timeout_seconds, logger=log,
    )
    return result


# --- Retry prompt builder -----------------------------------------------------

def build_repair_prompt(new_prompt: str, glued_raw_text: str, broken_json: str) -> tuple[str, str]:
    """
    Склеивает high-level "вторая попытка" сообщение с правилами:
    - контекст (финансовые документы),
    - что именно можно/нельзя делать,
    - строгий формат вывода.
    Возвращает (prompt, text) для ask_gemini_with_retry (он сам делает prompt + "\n\n" + text).
    """
    prompt = (
        f"{new_prompt}\n\n"
        "CONTEXT\n"
        "You are extracting structured information from the OCR text of financial documents (invoices, receipts, or similar).\n"
        "The partially extracted JSON in BROKEN_JSON already contains valid values that MUST be preserved as-is.\n\n"
        "YOUR TASK\n"
        "- Continue exactly where BROKEN_JSON was truncated.\n"
        "- Do NOT modify, correct, or re-interpret any existing values (keys, values, types, order) already present in BROKEN_JSON.\n"
        "- Only finish incomplete structures (close objects/arrays/strings) and complete the obviously missing tail (e.g., last line item).\n"
        "- Use GLUED_RAW_TEXT only to resolve an obviously missing value for an already-started object in BROKEN_JSON.\n"
        "- If unsure about a value, OMIT the field instead of guessing.\n\n"
        "ALLOWED ACTIONS\n"
        "- Close any unfinished objects/arrays/strings.\n"
        "- Add only the fields/items required to make the JSON syntactically valid and structurally complete.\n"
        "- Keep field naming and typing consistent with what is already present (e.g., keep numbers as numbers if they are already numeric, keep strings as strings, keep boolean as true/false).\n\n"
        "RESTRICTIONS\n"
        "- Do NOT change, delete, normalize, or translate any existing values in BROKEN_JSON.\n"
        "- Do NOT re-extract everything from scratch; only complete what was started and cut off.\n"
        "- Do NOT invent new top-level keys/documents/items that were not begun in BROKEN_JSON.\n\n"
        "DATA RULES (from the original instruction)\n"
        "- Booleans must be true/false (not strings).\n"
        "- Dates you add should be yyyy-mm-dd if obvious; otherwise omit.\n"
        "- Use dot as decimal separator and do NOT change precision of existing numbers/number-strings.\n"
        "- Each document object contains seller/buyer fields, monetary amounts (amount_wo_vat, vat_amount, amount_with_vat, vat_percent), currency, and line_items[].\n"
        "- If multiple VAT rates exist in BROKEN_JSON, do NOT recompute or alter them.\n"
        "- Units should remain as in BROKEN_JSON; if you must add a unit and it is unclear, use 'vnt'.\n\n"
        "OUTPUT FORMAT (STRICT)\n"
        "- Return ONLY a valid JSON object in ONE SINGLE LINE (compact). No markdown, no comments, no code fences, no extra text.\n"
        "- The result must be directly parsable by JSON.parse().\n"
    )

    # Вторая часть уходит в "text": исходный контекст и обрывок
    text = (
        "GLUED_RAW_TEXT:\n"
        f"{glued_raw_text}\n\n"
        "BROKEN_JSON:\n"
        f"{broken_json}"
    )
    return prompt, text


# --- Gemini-lite repair wrapper ----------------------------------------------

def repair_truncated_json_with_gemini_lite(*, broken_json, glued_raw_text, logger=None):
    """
    Делает повторный запрос к Gemini 2.5 Lite с обновлённым промптом:
    - объясняем, что это вторая попытка и JSON был обрезан,
    - просим аккуратно завершить начатый JSON, не меняя уже извлечённые значения.
    Возвращает строку с ОДНОЛИНЕЙНЫМ валидным JSON.
    """
    new_retry_prompt = (
        "Second attempt. In the previous response, you tried to extract structured data from the OCR text "
        "of a financial document (invoice, receipt, or similar), but the JSON you returned was truncated. "
        "I'm now providing you with the same OCR text together with your truncated JSON and updated instructions. "
        "Your task is to carefully finish, extract missing data and repair the JSON without altering any information that was already extracted."
    )
    prompt, text = build_repair_prompt(new_retry_prompt, glued_raw_text, broken_json)
    return ask_gemini_lite_with_model_fallback(
        text=text,
        prompt=prompt,
        primary_model="gemini-2.5-flash-lite",
        fallback_model="gemini-3.1-flash-lite",
        temperature=0.0,
        max_output_tokens=20000,
        timeout_seconds=60,
        logger=logger,
    )




# =========================
# 4) POVTORNYJ REQUEST V GEMINI LITE PRI DETALIAI I LINEITEMS 20 XOT V DOKUMENTE IX BOLSHE (truncated_json=true)
# =========================

def build_truncated_followup_prompt(glued_raw_text: str, previous_json: str) -> tuple[str, str]:
    """
    Собирает (prompt, text) для запроса в gemini-2.5-flash-lite,
    чтобы достроить усечённый JSON до полного.
    """
    prompt = GEMINI_TRUNCATED_TO_FULL_PROMPT
    text = (
        "GLUED_RAW_TEXT:\n"
        f"{glued_raw_text}\n\n"
        "PREVIOUS_PARTIAL_JSON:\n"
        f"{previous_json}"
    )
    return prompt, text


def request_full_json_with_gemini_lite(
    *,
    glued_raw_text: str,
    previous_json: str,
    logger: logging.Logger | None = None,
) -> str:
    """
    Один удобный вызов: берём новый follow-up промпт и шлём в gemini-2.5-flash-lite.
    Возвращает строку с ОДНОЛИНЕЙНЫМ валидным JSON (как модель ответит).
    """
    prompt, text = build_truncated_followup_prompt(glued_raw_text, previous_json)
    return ask_gemini_lite_with_model_fallback(
        text=text,
        prompt=prompt,
        primary_model="gemini-2.5-flash-lite",
        fallback_model="gemini-3.1-flash-lite",
        temperature=0.2,
        max_output_tokens=30000,
        timeout_seconds=90,
        logger=logger,
    )







# import os
# import time
# import logging
# import openai  # для совместимого RateLimitError
# from dotenv import load_dotenv
# from google import genai
# from google.genai import types  # для HttpOptions(timeout=...)
# from ..celery_signals import _send_telegram

# # Попытка импортировать типовые исключения rate limit от Google SDK (если доступно)
# try:
#     from google.api_core.exceptions import ResourceExhausted, TooManyRequests
#     GEMINI_RATE_EXCS = (ResourceExhausted, TooManyRequests)
# except Exception:
#     GEMINI_RATE_EXCS = tuple()

# load_dotenv()
# LOGGER = logging.getLogger("docscanner_app")

# # =========================
# # 1) КЛИЕНТ GEMINI c таймаутом
# # =========================

# GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# MAX_SDK_TIMEOUT = 180  # потолок для SDK tenacity
# GEMINI_TIMEOUT_SECONDS = min(float(os.getenv("GEMINI_TIMEOUT_SECONDS", "300")), MAX_SDK_TIMEOUT)
# GEMINI_TIMEOUT_MS = int(GEMINI_TIMEOUT_SECONDS * 1000)

# DIRECT_GEMINI_LITE_MODEL = os.getenv("DIRECT_GEMINI_LITE_MODEL", "gemini-3.1-flash-lite").strip()

# if GEMINI_API_KEY:
#     gemini_client = genai.Client(
#         api_key=GEMINI_API_KEY,
#         http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS)
#     )
# else:
#     LOGGER.warning("GEMINI_API_KEY not set. Direct Gemini client disabled.")
#     gemini_client = None


# # =========================
# # 2) ПРОМПТЫ ДЛЯ GEMINI
# # =========================

# GEMINI_DEFAULT_PROMPT = """You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

# 1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs".

# 2. For each document, determine its type. The possible document types (Galimi tipai) are:
# - PVM sąskaita faktūra
# - Sąskaita faktūra
# - Kreditinė sąskaita faktūra
# - Debetinė sąskaita faktūra
# - Išankstinė sąskaita faktūra
# - Kasos čekis
# - ES PVM sąskaita faktūra
# - ES sąskaita faktūra
# - Užsienietiška sąskaita faktūra
# - Kitas

# Assign the detected type to the field "document_type".

# 3. For each document, extract the following fields (leave empty if not found):
# - seller_id
# - seller_name
# - seller_vat_code
# - seller_address
# - seller_country
# - seller_country_iso
# - seller_iban
# - seller_is_person
# - buyer_id
# - buyer_name
# - buyer_vat_code
# - buyer_address
# - buyer_country
# - buyer_country_iso
# - buyer_iban
# - buyer_is_person
# - invoice_date
# - due_date
# - operation_date
# - document_series
# - document_number
# - order_number
# - amount_wo_vat
# - invoice_discount_wo_vat
# - invoice_discount_with_vat
# - vat_amount
# - vat_percent
# - amount_with_vat
# - separate_vat
# - currency
# - with_receipt
# - paid_by_cash
# - doc_96_str
# - traded_type
# - is_long_term_asset_candidate
# - suggested_asset_type
# - pirkimo_saskaita
# - fees

# All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str, is_credit_invoice, is_debit_invoice, is_long_term_asset_candidate) must be returned as true/false, not as strings.

# *Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

# Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
# {"docs":<number_of_documents>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"traded_type":"","pirkimo_saskaita":"","fees":[{"type":"","amount":"","includes_vat":false}]}]}

# Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
# In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
# For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
# When identifying buyer/seller:
# - Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
# - Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
# - "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
# - Don't rely on position (left/right/top/bottom) when labels are available
# - When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
# - Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
# - In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
# - Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
# - Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.

# When extracting company codes and VAT codes:
# - "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
# - "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
# - Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

# If the buyer/seller block contains indicators of Lithuanian "individuali veikla" (e.g., "individuali veikla", "pagal individualios veiklos pažymą", "IV/IDV", "Individualios veiklos Nr." / "IV pažymos Nr."), set the corresponding buyer_is_person/seller_is_person=true. However, "individuali įmonė" (IĮ) is a legal entity, NOT an individual person, even if its name contains a person's full name. For individuali įmonė, UAB, MB, AB and other legal entities, set is_person=false.

# If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
# Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
# To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
# When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").

# Extract into "fees" every separately stated charge that is not a product/service line: delivery (pristatymas, siuntimas, kurjeris), packaging (pakavimas), deposit (tara, užstatas, depozitas, depozitinis, grąžinamas užstatas), payment/handling/administration fees (mokėjimo, apdorojimo, administravimo mokestis). For each: "type" (pristatymas | pakavimas | tara | uzstatas | mokestis), "amount" (exactly as printed) and "includes_vat" (true if the printed amount is VAT-inclusive, false if it is stated without VAT, e.g. "Pristatymas be PVM"). If a deposit is summarised on one line in the totals (e.g. "Depozitas 4,00"), report that single total, not the individual deposit rows. Do NOT put discounts or rounding here, and do not guess a VAT rate for fees. If there are no such charges, omit "fees".

# If the document states a discount that applies to the whole document, put it in "invoice_discount_wo_vat" (if stated without VAT) or "invoice_discount_with_vat" (if stated with VAT). If both a net and a gross figure are printed for the same discount, report it once, in the field matching the figure you use. Report the discount even when the printed totals already reflect it. Never report the same discount in both fields.

# Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.

# Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
# Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field.
# A document cannot be both credit and debit at the same time.

# Set "traded_type" based on what is being sold/purchased in the document:
# - "services" — if ALL items are services (hosting, SaaS, ads, consulting, development, subscriptions, commissions, transport, delivery)
# - "goods" — if ALL items are physical products (materials, equipment, fuel, office supplies, food)
# - "mixed" — if document contains BOTH goods and services (e.g. products + delivery fee, equipment + installation service)
# When unsure whether an item is a good or service, treat digital/intangible items as services and physical/tangible items as goods.
# Possible values for "traded_type" (chose only ONE): "services", "goods", "mixed". If cannot determine, return "".

# If the document displays amounts in multiple currencies, always extract the EUR amounts if available.

# If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

# If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like “50,01 l” for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.
# Extract all lineitems in kuro cekis, if item has units, it must be extracted as lineitem. For lineitems in kuro cekis, prices are usually stated including VAT, while discounts are usually including VAT but with minus symbol (don't extract discounts them as separate lineitems).

# ---Long term asset detection---
# Check whether the document contains items that may qualify as long-term assets (used in business for more than 1 year; not intended for resale; equal to or above {long_term_asset_min_value} EUR excluding VAT)

# Evaluate each item/line separately, not the total document amount.
# If quantity and unit price are visible, evaluate the unit price excluding VAT.
# If only line total is visible, evaluate the line amount excluding VAT.

# Mark as possible long-term asset:
# computers, phones, servers, monitors, printers, office equipment, furniture, vehicles, machinery, equipment, tools, devices, photo/video equipment, software, licenses, or acquired rights used for more than 1 year.

# Do not mark:
# monthly subscriptions, hosting, advertising, SaaS, bank fees, accounting, fuel, telecom services, office supplies, inventory, goods for resale, repairs/maintenance without a new asset, or ordinary services.

# Exception: software, licenses, or acquired rights can be long-term assets if used for more than 1 year and above the minimum value.

# If at least one item matches, set is_long_term_asset_candidate True. Otherwise omit the field,
# If is_long_term_asset_candidate is True, choose only ONE type for that long term asset from these categories:

# "kompiuterinė technika" |
# "ryšių priemonės" |
# "programinė įranga" |
# "įsigytos teisės" |
# "baldai" |
# "lengvasis automobilis" |
# "krovininis automobilis" |
# "mašinos ir įrengimai" |
# "įrenginiai" |
# "inventorius" |
# "kitas materialusis turtas" |
# "kitas nematerialusis turtas" |
# "kelios kategorijos" |

# and set for suggested_asset_type, otherwise omit the field. If matching items belong to different categories, set suggested_asset_type to "kelios kategorijos".
# ---

# ---Purchase account classification---
# For each valid purchase document, set "pirkimo_saskaita" to ONE numeric account code as string.

# Inventory vs expense — decide by what the buyer does with the item, not by storage:
# - Physical goods the buyer will RESELL → "2040".
# - Raw materials/components used to PRODUCE something → "2010".
# - Goods the buyer consumes for its OWN use (office supplies, small tools) → "6312", NOT 2040.
# - Services → matching 62xx/63xx code.

# Choose from:
# 2010 raw materials/components/packaging
# 2040 goods for resale/inventory
# 2080 supplier advances/prepayments
# 291 prepaid future-period expenses
# 6002 direct cost of purchased goods/services
# 6003 direct production costs
# 6004 indirect production overhead
# 6200 sales/payment/marketplace commissions
# 6202 advertising/marketing costs
# 6208 other sales expenses
# 6300 rent/operating lease
# 6301 repairs, maintenance, utilities, car/equipment service
# 6302 outsourced services: accounting, legal, consulting, freelancers, development
# 6303 insurance
# 6308 government/state fees and non-VAT operating taxes
# 6311 operating fines and late payment penalties
# 6312 general admin expenses: SaaS, hosting, telecom, office supplies, small purchases
# 6401 other non-core expenses
# 6802 loan/credit interest
# 6803 foreign exchange losses
# 6804 financial/bank/loan penalties
# 6806 financial lease interest
# 6810 bank fees and other financial/investment expenses

# Rules:
# - Return only the code, e.g. "6312".
# - Do not return account name or explanation.
# - Never return 2441, 4430, 271, 272, or 4492. Backend adds VAT, supplier debt, bank/cash, and reverse-charge accounts.
# - If unsure, return "6312".

# Mixed invoice rules for summary mode:
# - Pick the main/dominant purpose of the whole document.
# - If one category is clearly the largest or >70% of net amount, choose it.
# - Ignore small delivery, packaging, payment fee, or accessory lines.
# - Goods for resale + small delivery → "2040".
# - Advertising + small platform/service fee → "6202".
# - Rent + small utilities/service fee → "6300".
# - Repair + small parts → "6301".
# - If several different categories and none dominates → "6312".

# Examples:
# Telia → "6312"
# Google Ads / Meta Ads → "6202"
# Accounting/legal/freelancer/developer → "6302"
# Office rent → "6300"
# Car repair → "6301"
# Insurance → "6303"
# Bank fee → "6810"
# Stripe/marketplace fee → "6200"
# Loan interest → "6802"
# Leasing interest → "6806"
# Goods for resale → "2040"
# Raw materials → "2010"
# ---

# If you cannot extract any documents, return exactly (one line):
# {"docs":0,"documents":[]}

# If you identified more than 1 document, return only the count (one line):
# {"docs":<number_of_documents>,"documents":[]}

# If you are very confident the document type is one of: Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
# {"docs":1,"netinkamas_dokumentas": true,"documents":[]}

# Make sure you don't consider receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
# """

# GEMINI_DETAILED_PROMPT = """
# You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

# 1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs". Then, count the total number of line items (products/services) in the document and return this number as an integer in the field total_lines.

# 3. For each document, determine its type. The possible document types (Galimi tipai) are:
# - PVM sąskaita faktūra
# - Sąskaita faktūra
# - Kreditinė sąskaita faktūra
# - Debetinė sąskaita faktūra
# - Išankstinė sąskaita faktūra
# - Kasos čekis
# - ES PVM sąskaita faktūra
# - ES sąskaita faktūra
# - Užsienietiška sąskaita faktūra
# - Pavedimo kopija
# - Receipt
# - Kitas

# Assign the detected type to the field "document_type".

# 4. For each document, extract the following fields (leave empty if not found):
# - seller_id
# - seller_name
# - seller_vat_code
# - seller_address
# - seller_country
# - seller_country_iso
# - seller_iban
# - seller_is_person
# - buyer_id
# - buyer_name
# - buyer_vat_code
# - buyer_address
# - buyer_country
# - buyer_country_iso
# - buyer_iban
# - buyer_is_person
# - invoice_date
# - due_date
# - operation_date
# - document_series
# - document_number
# - order_number
# - amount_wo_vat
# - invoice_discount_wo_vat
# - invoice_discount_with_vat
# - vat_amount
# - vat_percent
# - amount_with_vat
# - separate_vat
# - currency
# - with_receipt
# - paid_by_cash
# - doc_96_str

# All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str, is_credit_invoice, is_debit_invoice) must be returned as true/false, not as strings.
# If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

# 5. For each document, also extract an array of line items (products or services) if present. For each line item, extract the following fields (leave empty if not found):

# - line_id
# - type
# - product_code
# - product_barcode
# - product_name
# - unit
# - quantity
# - price
# - subtotal
# - discount without VAT (discount_wo_vat)
# - vat
# - vat_percent
# - discount with VAT (discount_with_vat)
# - total
# - preke_paslauga (if lineitem is product, return preke; if lineitem is service, return paslauga)

# **IMPORTANT:**
# - Each document must have a "line_items" field containing an array of line items (may be empty if not found).

# - Firstly, properly identify how many lineitems (products/services/fees/shipping, etc) exist in the document. Don't count document's subtotal, vat, total lines as lineitems. If product/service is mentioned with zero subtotal, vat and total for example free shipping, don't include it as lineitem. But shipping fee if it's > 0, it must be added as lineitem and counted towards total_lines.

# - You MUST return ALL line items found in the document. Do not truncate or limit the number of line items.

# - If a discount ("nuolaida") is present for any line item, first determine whether the discount amount is stated with VAT ("su PVM") or without VAT ("be PVM").
#     Extract the discount amount and assign it to the corresponding line item.
#     If the discount includes VAT, return it in the "discount_with_vat" field; if it excludes VAT, return it in the "discount_wo_vat" field.
#     If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
#     If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
#     Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 

# - For lineitems, always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.

# - If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if it's value >0) must be extracted as a separate line item.

# - Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.

# - If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.

# - Do **NOT** treat "Subtotal", "Total", "VAT", "Billing cycle", "Billed for", "Payment method", "Transaction fees", "Apps", or any similar summary, heading, or informational lines as separate line items. Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.

# - If you find any line item with a negative amount (such as "-$0.02"), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.

# - If line item doesn't clearly show total, don't use it for that line item. 

# - You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.

# *Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

# Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
# {"docs":<number_of_documents>,"total_lines":<total_number_of_lines>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"line_items":[{"line_id":"","product_code":"","product_barcode":"","product_name":"","unit":"","quantity":"","price":"","subtotal":"","discount_wo_vat":"","vat":"","vat_percent":"","discount_with_vat":"","total":"","preke_paslauga":"","is_long_term_asset_candidate":"","suggested_asset_type":"","pirkimo_saskaita":""}]}]}

# If any of values are empty, don't include them in JSON. For example, if "product_barcode" is empty, omit it from that lineitem in JSON.

# Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
# In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
# For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
# When identifying buyer/seller:
# - Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
# - Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
# - "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
# - Don't rely on position (left/right/top/bottom) when labels are available
# - When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
# - Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
# - In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
# - Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
# - Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.

# When extracting company codes and VAT codes:
# - "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
# - "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
# - Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

# If the buyer/seller block contains indicators of Lithuanian "individuali veikla" (e.g., "individuali veikla", "pagal individualios veiklos pažymą", "IV/IDV", "Individualios veiklos Nr." / "IV pažymos Nr."), set the corresponding buyer_is_person/seller_is_person=true. However, "individuali įmonė" (IĮ) is a legal entity, NOT an individual person, even if its name contains a person's full name. For individuali įmonė, UAB, MB, AB and other legal entities, set is_person=false.

# If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
# Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
# To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
# When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
# You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
# Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. "PVM įstatymo 96 straipsnis", "96 straipsnis", "96 str.", "taikomas 96 straipsnis", "pagal PVMĮ 96 str.". Otherwise set "doc_96_str": false.
# Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
# Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field. A document cannot be both credit and debit at the same time.
# If the document displays amounts in multiple currencies, always extract the EUR amounts if available.
# For unit, try to identify any of these vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar. If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.

# If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like "50,01 l" for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.

# ---Long term asset detection (per line item)---
# For each line item, evaluate whether it may be a long-term asset (used in business for more than 1 year; not intended for resale; equal to or above {long_term_asset_min_value} EUR excluding VAT).
# Evaluate each line item's unit price (or line total if unit price not visible). 

# Mark as possible long-term asset: computers, phones, servers, monitors, printers, office equipment, furniture, vehicles, machinery, tools, photo/video equipment, software or licenses >1 year.
# Do not mark: subscriptions, hosting, ads, SaaS, bank fees, accounting, fuel, telecom, office supplies, inventory, goods for resale, repairs without new asset, services.
# Exception: software, licenses, or acquired rights can be long-term assets if used for more than 1 year and above the minimum value.

# For each matching line item add:
# - "is_long_term_asset_candidate": true
# - "suggested_asset_type": "kompiuterinė technika" | "ryšių priemonės" | "programinė įranga" | "įsigytos teisės" | "baldai" | "lengvasis automobilis" | "krovininis automobilis" | "mašinos ir įrengimai" | "įrenginiai" | "inventorius" | "kitas materialusis turtas" | "kitas nematerialusis turtas"

# For suggested_asset_type, choose only ONE type for that long term asset from categories above.

# Do NOT return these fields on document level — only on matching line items.
# Only include "is_long_term_asset_candidate" and "suggested_asset_type" in line items that match. Do not add these fields to line items that do not qualify.

# ---Line item purchase account classification---
# Set "pirkimo_saskaita" separately for EACH line item.

# Inventory vs expense (per line) — decide by what the buyer does with the item:
# - Physical goods the buyer will RESELL → "2040".
# - Raw materials/components used to PRODUCE something → "2010".
# - Goods the buyer consumes for its OWN use (office supplies, small tools) → "6312", NOT 2040.
# - Services → matching 62xx/63xx code.

# Choose from:
# 2010 raw materials/components/packaging
# 2040 goods for resale/inventory
# 2080 supplier advances/prepayments
# 291 prepaid future-period expenses
# 6002 direct cost of purchased goods/services
# 6003 direct production costs
# 6004 indirect production overhead
# 6200 sales/payment/marketplace commissions
# 6202 advertising/marketing costs
# 6208 other sales expenses
# 6300 rent/operating lease
# 6301 repairs, maintenance, utilities, car/equipment service
# 6302 outsourced services: accounting, legal, consulting, freelancers, development
# 6303 insurance
# 6308 government/state fees and non-VAT operating taxes
# 6311 operating fines and late payment penalties
# 6312 general admin expenses: SaaS, hosting, telecom, office supplies, small purchases
# 6401 other non-core expenses
# 6802 loan/credit interest
# 6803 foreign exchange losses
# 6804 financial/bank/loan penalties
# 6806 financial lease interest
# 6810 bank fees and other financial/investment expenses

# Rules:
# - Add "pirkimo_saskaita" inside every line item.
# - Return only the numeric code as string, e.g. "6312".
# - Do not return account name or explanation.
# - Never return 2441, 4430, 271, 272, or 4492. Backend adds VAT, supplier debt, bank/cash, and reverse-charge accounts.
# - If unsure, return "6312".
# - Classify each line independently based on product_name and line content.
# - Do not use the dominant document category for all lines if lines clearly differ.
# - Goods for resale/inventory → "2040".
# - Raw materials/components/packaging → "2010".
# - Advertising lines → "6202".
# - Accounting/legal/freelancer/developer/consulting lines → "6302".
# - Rent/lease lines → "6300".
# - Repair/maintenance/service/utilities lines → "6301".
# - Insurance lines → "6303".
# - Bank fees → "6810".
# - Stripe/marketplace/payment commission lines → "6200".
# - Loan interest → "6802".
# - Leasing interest → "6806".
# - SaaS/hosting/telecom/office supplies/small purchases → "6312".
# - Shipping/delivery related to goods for resale → usually "2040".
# - Shipping/delivery as a general service expense → usually "6312".
# - Small fees should be classified by their own nature if they are separate paid line items.
# - Discount/credit/refund negative line items should normally use the same pirkimo_saskaita as the item they relate to. If unclear, use "6312".

# Examples:
# Google Ads line → "6202"
# Meta Ads line → "6202"
# Telia telecom line → "6312"
# Hosting/SaaS line → "6312"
# Accounting service line → "6302"
# Legal service line → "6302"
# Freelancer/development line → "6302"
# Office rent line → "6300"
# Car repair line → "6301"
# Insurance line → "6303"
# Bank fee line → "6810"
# Stripe fee line → "6200"
# Goods for resale line → "2040"
# Raw materials line → "2010"
# ---

# If you cannot extract any documents, return exactly (one line):
# {"docs":0,"documents":[]}

# If you identified more than 1 document, return only the count (one line):
# {"docs":<number_of_documents>,"documents":[]}

# If you are very confident the document type is one of: Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
# {"docs":1,"netinkamas_dokumentas": true,"documents":[]}

# Make sure you don't consider receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
# DON'T FORGET TO RETURN ALL LINEITEMS IN JSON!
# """


# # GEMINI_DETAILED_PROMPT = """
# # You will receive raw OCR text from one or more scanned financial documents, which may include invoices, receipts, or similar forms.

# # 1. First, analyze the text and determine **how many separate documents** are present. Return this number as an integer in the field "docs". Then, count the total number of line items (products/services) in the document and return this number as an integer in the field total_lines.

# # 3. For each document, determine its type. The possible document types (Galimi tipai) are:
# # - PVM sąskaita faktūra
# # - Sąskaita faktūra
# # - Kreditinė sąskaita faktūra
# # - Debetinė sąskaita faktūra
# # - Išankstinė sąskaita faktūra
# # - Kasos čekis
# # - ES PVM sąskaita faktūra
# # - ES sąskaita faktūra
# # - Užsienietiška sąskaita faktūra
# # - Pavedimo kopija
# # - Receipt
# # - Kitas

# # Assign the detected type to the field "document_type".

# # 4. For each document, extract the following fields (leave empty if not found):
# # - seller_id
# # - seller_name
# # - seller_vat_code
# # - seller_address
# # - seller_country
# # - seller_country_iso
# # - seller_iban
# # - seller_is_person
# # - buyer_id
# # - buyer_name
# # - buyer_vat_code
# # - buyer_address
# # - buyer_country
# # - buyer_country_iso
# # - buyer_iban
# # - buyer_is_person
# # - invoice_date
# # - due_date
# # - operation_date
# # - document_series
# # - document_number
# # - order_number
# # - amount_wo_vat
# # - invoice_discount_wo_vat
# # - invoice_discount_with_vat
# # - vat_amount
# # - vat_percent
# # - amount_with_vat
# # - separate_vat
# # - currency
# # - with_receipt
# # - paid_by_cash
# # - doc_96_str

# # All boolean fields (seller_is_person, buyer_is_person, with_receipt, separate_vat, paid_by_cash, doc_96_str) must be returned as true/false, not as strings.
# # If there are any signs of cash payment, for example, 'gryni', 'grąža' or similar, return paid_by_cash as True.

# # 5. For each document, also extract an array of line items (products or services) if present. For each line item, extract the following fields (leave empty if not found):

# # - line_id
# # - type
# # - product_code
# # - product_barcode
# # - product_name
# # - unit
# # - quantity
# # - price
# # - subtotal
# # - discount without VAT (discount_wo_vat)
# # - vat
# # - vat_percent
# # - discount with VAT (discount_with_vat)
# # - total
# # - preke_paslauga (if lineitem is product, return preke; if lineitem is service, return paslauga)

# # **IMPORTANT:**
# # - Each document must have a "line_items" field containing an array of line items (may be empty if not found).

# # - Firstly, properly identify how many lineitems (products/services/fees/shipping, etc) exist in the document. Don't count document's subtotal, vat, total lines as lineitems. If product/service is mentioned with zero subtotal, vat and total for example free shipping, don't include it as lineitem. But shipping fee if it's > 0, it must be added as lineitem and counted towards total_lines.

# # LINE ITEMS RULE (STRICT):
# # - First COUNT the real total number of billable line items in the document and return it as integer "total_lines" at ROOT level.
# # - Then OUTPUT only the FIRST 20 line items in "line_items". Never output more than 20.
# # - If total_lines > 20: set root "truncated_json": true and line_items must contain exactly 20 items.
# # - If total_lines <= 20: omit "truncated_json" (or set false) and line_items must contain exactly total_lines items.

# # - If a discount (“nuolaida”) is present for any line item, first determine whether the discount amount is stated with VAT (“su PVM”) or without VAT (“be PVM”).
# #     Extract the discount amount and assign it to the corresponding line item.
# #     If the discount includes VAT, return it in the “discount_with_vat” field; if it excludes VAT, return it in the “discount_wo_vat” field.
# #     If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
# #     If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
# #     Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 

# # - For lineitems, always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.

# # - If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if it's value >0) must be extracted as a separate line item.

# # - Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.

# # - If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.

# # - Do **NOT** treat “Subtotal”, “Total”, “VAT”, “Billing cycle”, “Billed for”, “Payment method”, “Transaction fees”, “Apps”, or any similar summary, heading, or informational lines as separate line items. Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.

# # - If you find any line item with a negative amount (such as “-$0.02”), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.

# # - If line item doesn't clearly show total, don't use it for that line item. 

# # - You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.

# # *Return ONLY a valid JSON object in a SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs, and no spaces outside string values. Do not use Markdown or code fences. No trailing commas. Do NOT wrap in quotes or escape characters. Do NOT include any explanations, comments, or extra text outside the JSON. The output must be directly parsable by JSON.parse().

# # Example (structure and field names; values may be empty strings, booleans must be true/false, numbers should be numbers when available):
# # {"docs":<number_of_documents>,"total_lines":<total_number_of_lines>,"ar_sutapo":<true_or_false>,"documents":[{"document_type":"","seller_id":"","seller_name":"","seller_vat_code":"","seller_address":"","seller_country":"","seller_country_iso":"","seller_iban":"","seller_is_person":false,"buyer_id":"","buyer_name":"","buyer_vat_code":"","buyer_address":"","buyer_country":"","buyer_country_iso":"","buyer_iban":"","buyer_is_person":false,"invoice_date":"","due_date":"","operation_date":"","document_series":"","document_number":"","order_number":"","invoice_discount_wo_vat":"","invoice_discount_with_vat":"","amount_wo_vat":"","vat_amount":"","vat_percent":"","amount_with_vat":"","separate_vat":false,"currency":"","with_receipt":false,"paid_by_cash":false,"doc_96_str":false,"line_items":[{"line_id":"","product_code":"","product_barcode":"","product_name":"","unit":"","quantity":"","price":"","subtotal":"","discount_wo_vat":"","vat":"","vat_percent":"","discount_with_vat":"","total":"","preke_paslauga":""}]}]}

# # If any of values are empty, don't include them in JSON. For example, if "product_barcode" is empty, omit it from that lineitem in JSON.

# # Format dates as yyyy-mm-dd. Delete country from addresses. seller_country and buyer_country must be full country name in language of address provided. country_iso must be 2-letter code.
# # In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
# # When identifying buyer/seller:
# # - Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
# # - Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
# # - "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
# # - Don't rely on position (left/right/top/bottom) when labels are available
# # - When no pirkejas/pardavejas/tiekejas labels and can not identify sides by other criteria, check a footer. Seller is usually mentioned in a footer.

# # When extracting company codes and VAT codes:
# # - "Įm. kodas" or "Įmonės kodas" → this is company registration code → put in seller_id / buyer_id (usually 9-digit code)
# # - "PVM kodas" or "PVM mokėtojo kodas" → this is VAT code → put in seller_vat_code / buyer_vat_code (usually starts with country prefix like "LT" + 9-12 digits)
# # - Buyer and seller must not be identical by default; if buyer_id == seller_id or buyer_vat_code == seller_vat_code, re-scan for a second party block (Seller: Pardavėjas/Tiekėjas/Išrašė/Seller/Supplier; Buyer: Pirkėjas/Gavėjas/Užsakovas/Buyer/Customer) and only allow identical parties if self-billing/self-invoicing is explicitly stated.

# # If the buyer/seller block contains indicators of Lithuanian “individuali veikla” (e.g., “individuali veikla”, “pagal individualios veiklos pažymą”, “IV/IDV”, “Individualios veiklos Nr.” / “IV pažymos Nr.”), then set buyer_is_person=true / seller_is_person=true.

# # If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
# # Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
# # To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
# # When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
# # You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
# # Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.
# # For unit, try to identify any of these vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar. If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.

# # If the document is a kasos čekis (cash receipt), for example, a fuel (kuro) receipt, buyer info is often at the bottom as a line with company name, company code, and VAT code—extract these as buyer details. For line items, find the quantity and unit next to price (like “50,01 l” for litres). Product name is usually above this line. document_number is usually next to kvitas, ignore long numer below "kasininkas" at the bottom of document but don't ignore date at the bottom.

# # If you cannot extract any documents, return exactly (one line):
# # {"docs":0,"documents":[]}

# # If you identified more than 1 document, return only the count (one line):
# # {"docs":<number_of_documents>,"documents":[]}

# # If you are very confident the document type is one of: Kreditinė sąskaita, Debetinė sąskaita, Išankstinė sąskaita, Pavedimo kopija, Delivery note / Važtaraštis / Packing slip (or closely related forms), then return ONLY this one-line JSON:
# # {"docs":1,"netinkamas_dokumentas": true,"documents":[]}

# # Make sure you don't consider receipt or payment confirmation as a separate document. Invoice can come with receipt if it's been paid already.
# # """





# #Dlia dlinyx dokumentax s scan_type=detaliai kogda pervyj otvet imel 20 lineitems no v dokumente lineitems >20

# GEMINI_TRUNCATED_TO_FULL_PROMPT = """
# You previously returned a JSON with "truncated_json": true because of a 20 line items cap. Now produce the COMPLETE JSON for the same document.

# ABSOLUTE OUTPUT REQUIREMENT (START/END)
# - Your output MUST begin with the very first character "{" and MUST end with the very last character "}".
# - Do NOT output anything before the opening "{" (no BOM, no whitespace, no quotes, no backticks, no commentary).
# - Do NOT output anything after the closing "}" (no whitespace, no trailing text).
# - If you are about to output anything that does not start with "{", STOP and output the JSON again from the beginning.

# INPUTS YOU WILL RECEIVE
# - GLUED_RAW_TEXT: the full OCR text of the document.
# - PREVIOUS_PARTIAL_JSON: your earlier partial JSON (already contains valid extracted values).

# GOAL (MERGE — CRITICAL)
# - Treat PREVIOUS_PARTIAL_JSON as the AUTHORITATIVE PREFIX of the final answer. You MUST reuse it.
# - Your final output MUST be PREVIOUS_PARTIAL_JSON with ONLY additional missing content appended/filled in.
# - Do NOT create a new JSON from scratch. Do NOT drop any keys/objects already present in PREVIOUS_PARTIAL_JSON.
# - The final JSON MUST contain everything that is already present in PREVIOUS_PARTIAL_JSON, exactly unchanged, plus the missing tail.

# LINE ITEMS COMPLETION (CRITICAL)
# - Preserve the entire PREVIOUS_PARTIAL_JSON line_items array EXACTLY as-is (same objects, same order, same values, same line_id).
# - Only APPEND the missing line items after the last existing item until the total number of line_items equals "total_lines" from PREVIOUS_PARTIAL_JSON.
# - Do NOT renumber or rewrite existing line_id values. Continue line_id numbering only for newly appended items.

# COUNT LOCK (CRITICAL)
# - Read "total_lines" from PREVIOUS_PARTIAL_JSON.
# - You MUST return exactly that many line items in the final JSON.
# - Copy "total_lines" from PREVIOUS_PARTIAL_JSON into the final JSON without change.
# - Do NOT recompute or change "total_lines".

# OTHER FIELDS
# - Keep all existing keys/values/data types/precision/booleans/strings and ORDER from PREVIOUS_PARTIAL_JSON exactly unchanged.
# - You may only ADD missing per-document fields if clearly present in GLUED_RAW_TEXT.
# - If a value is unclear, OMIT that field (do not guess).

# Omit "truncated_json" in the final JSON.

# LINE ITEMS COUNT LOCK (CRITICAL)
# - Read "total_lines" from PREVIOUS_PARTIAL_JSON.
# - You MUST return exactly that many line items in total in the document.
# - Do NOT recalculate or change "total_lines". Set "total_lines" in the final JSON equal to the same value.
# - Preserve all already returned line items exactly as they appear in PREVIOUS_PARTIAL_JSON (including their line_id values); only append the missing tail.
# - Continue line_id numbering from the last existing line_id without renumbering existing items.
#   If line_id sequencing is unclear, keep existing IDs unchanged and assign consecutive integers to newly added items.

# WHAT TO ADD
# - Add all missing line items until their total count equals "total_lines" (no 20-item limit).
# - Add missing per-document fields if clearly present in GLUED_RAW_TEXT.
# - If a value is unclear, OMIT that field (do not guess).
#   It is acceptable for some newly added line items to contain only the fields that are confidently identified.

# FIELDS PER DOCUMENT (if present; otherwise omit):
# - seller_id, seller_name, seller_vat_code, seller_address, seller_country, seller_country_iso, seller_iban, seller_is_person
# - buyer_id, buyer_name, buyer_vat_code, buyer_address, buyer_country, buyer_country_iso, buyer_iban, buyer_is_person
# - invoice_date, due_date, operation_date
# - document_series, document_number, order_number
# - invoice_discount_wo_vat, invoice_discount_with_vat
# - amount_wo_vat, vat_amount, vat_percent, amount_with_vat, separate_vat
# - currency, with_receipt, paid_by_cash, doc_96_str
# Booleans must be true/false. Dates yyyy-mm-dd. Use dot as decimal separator.

# LINE ITEMS (array per document; include ALL that are actually charged):
# For each line item (omit empty fields):
# - line_id, type, product_code, product_barcode, product_name, unit, quantity, price, subtotal,
#   discount_wo_vat, vat, vat_percent, discount_with_vat, total, preke_paslauga

# Rules:
# - Count only real products/services/fees (shipping/payment-processing/etc. if >0). Do NOT count totals/subtotals/VAT summary rows or section headings.
# - Negative amounts like "Transaction credit" are DISCOUNTS — attach to the relevant item if clear;
#   otherwise use invoice-level discount (do not create a separate line item).
# - If a discount (“nuolaida”) is present for any line item, first determine whether the discount amount is stated with VAT (“su PVM”) or without VAT (“be PVM”).
#     Extract the discount amount and assign it to the corresponding line item.
#     If the discount includes VAT, return it in the “discount_with_vat” field; if it excludes VAT, return it in the “discount_wo_vat” field.
#     If there is a line item with negative amount and you can not assign it as a discount of another line item, add a separate line item with negative amounts for it.
#     If document contains a clear document-level discount that applies to whole document, add it as invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat).
#     Invoice-level discounts (invoice_discount_wo_vat or invoice_discount_with_vat) must be used only as a last resort, and only when the discount clearly exists but cannot be logically linked to any specific product or service. Never apply the same discount to a few places, for example, corresponding line item discount, separate line item with negative amounts, invoice-level discount. 
# - If document includes any fees (such as shipping, transaction, payment processing, etc.), each fee (if its value >0) must be extracted as a separate line item.
# - Do not mix up fees, discounts, or credits with VAT. VAT must be extracted only if it is explicitly and clearly stated with '%' in the document.
# - If document doesn't have obvious line items but has a table or list of payments/transactions, use them as line items.
# - Do NOT treat “Subtotal”, “Total”, “VAT”, “Billing cycle”, “Billed for”, “Payment method”, “Transaction fees”, “Apps”,
#   or any similar summary, heading, or informational lines as separate line items.
#   Only extract as line items actual paid products/services, subscriptions, and app charges, NOT summary rows or section headings.
# - If you find any line item with a negative amount (such as “-$0.02”), for example "Nuolaida", "Credit", "Refund", etc., create a separate line item with negative amounts for it. Or you can add it as discount to another line item it belongs to, but never do both.
# - If line item doesn't clearly show total, don't use it for that line item.
# - For unit, try to identify any of these:
#   vnt kg g mg kompl t ct m cm mm km l ml m2 cm2 dm2 m3 cm3 dm3 val h min s d sav mėn metai pak kompl or similar.
#   If units is not in Lithuanian, translate it (example: szt should be vnt). If can't identify unit, choose vnt.
# - If paid in cash indicators appear (e.g., "gryni", "grąža") → paid_by_cash=true.

# TOTAL LINES
# - Copy "total_lines" from PREVIOUS_PARTIAL_JSON into the final JSON without change.
#   The total number of returned line items must equal this value.

# ADDITIONAL RULES
# - If any of values are empty, don't include them in JSON.
#   For example, if "product_barcode" is empty, omit it from that lineitem in JSON.
# - Format dates as yyyy-mm-dd.
#   In lithuanian documents dates are usually displayed in yyyy-mm-dd or dd/mm/yyyy formats. For example, when parsing 12/01/2026, it's 12th January, not 1st December.
# - For document_series, if not clearly stated, carefully inspect the text before Nr. / No. or similar. The series is usually written in uppercase letters and may include digits, for example: Sąskaita Faktūra SNT5 Nr. 067557 → document_series: "SNT5", document_number: "067557". Do not confuse similar uppercase letters, such as FI and FL; copy the series exactly as printed (consider series to be written in capitals).
# - When identifying buyer/seller:
#   Look for "pirkėjas" / "paslaugos pirkėjas" label → this is BUYER
#   Look for "pardavėjas" / "tiekėjas" label→ this is SELLER
#   "Savarankiškas sąskaitų išrašymas" (self-billing) and "Atvirkštinis PVM" (reverse charge) do NOT swap roles: pirkėjas is still buyer, pardavėjas/tiekėjas is still seller
#   Don't rely on position (left/right/top/bottom) when labels are available
#   When no pirkėjas/pardavėjas/tiekėjas labels are present, FIRST identify separate party blocks. Group each company/person with its own name, company/VAT codes, address, email, IBAN and other details. OCR may mix columns, so do not rely on text order or left/right position.
#   Identify the SELLER as the invoice issuer by cross-checking "Sąskaitą išrašė", issuer name/signature, IBAN/bank/SWIFT, payment instructions, footer, logo, branding and watermark. If only one party has an IBAN/bank account, that party is very likely the SELLER.
#   In plain OCR, logos, branding and watermarks may appear only as ordinary text. Use them as supporting clues to identify the seller, but NEVER treat them as separate buyer/seller parties unless they form a genuine party block. A brand name may differ from the seller's legal company name. Prefer the legal name and identifiers from the actual party block.
#   Always look for the BUYER, even without labels or company codes. A buyer may be an individual identified only by name and email. Do not confuse logos, brand names, watermarks or issuer employees with the buyer.
#   Before returning JSON, verify that each party's company code, VAT code, address and IBAN belong to the correct party block. If seller details contradict issuer or payment information, reassess the roles.
# - If due_date is not stated in the document, but invoice date and payment terms like number of days for payment are mentioned, calculate the due date by adding the payment period to the invoice date.
# - In line items, always always try to take price after discount (without VAT) if such price is provided in the document. Use up to 4 decimal places for prices if needed. Do not round numbers.
# - Delete country names from addresses.
# - seller_country and buyer_country must be full country names in the language of the address provided.
# - country_iso must be a 2-letter code.
# - Set "separate_vat": true ONLY when the document has 2 or more different VAT rates, AND each rate's taxable base > 0. A 0% VAT rate counts if its taxable base > 0, even though VAT amount = 0 (e.g., 21% on 100 EUR + 0% on 50 EUR = separate_vat: true).
#   To decide this, you MUST check line items and VAT summary - if lines have different vat_percent (e.g., some 0%, some 21%) with subtotal > 0, set separate_vat: true.
#   When separate_vat is true, omit document-level "vat_percent" (do NOT put a single rate like "21").
#   You MUST include "vat_percent" for EACH line item, even if not explicitly shown in the row. Use VAT summary section to deduce rates: match line item subtotals to taxable bases in summary. Hint: packaging/deposit items ("skardinė", "tara", "užstatas") are usually 0% VAT; make sure you add them as separate lineitems.
# - Set "doc_96_str": true only if the document explicitly mentions Lietuvos PVM įstatymo 96 straipsnis, e.g. “PVM įstatymo 96 straipsnis”, “96 straipsnis”, “96 str.”, “taikomas 96 straipsnis”, “pagal PVMĮ 96 str.”. Otherwise set "doc_96_str": false.
# - Set "is_credit_invoice": true ONLY if the document is a credit invoice (kreditinė sąskaita faktūra, credit note, grąžinimas). Signs: title contains "Kreditinė", "Credit note", "Grąžinimas", negative amounts, reference to original invoice number. If the document is a regular invoice, do NOT include this field.
#   Set "is_debit_invoice": true ONLY if the document is a debit invoice (debetinė sąskaita faktūra, debit note). Signs: title contains "Debetinė", "Debit note", reference to original invoice, additional charge. If the document is a regular invoice, do NOT include this field. A document cannot be both credit and debit at the same time.
# - If the document is a kasos čekis (cash receipt), e.g. a fuel (kuro) receipt, buyer info is often at the bottom as a line
#   with company name, company code, and VAT code — extract these as buyer details.
#   For line items, find the quantity and unit next to the price (like “50,01 l” for litres).
#   Product name is usually above this line.
#   document_number is usually next to "kvitas".
#   Ignore long number below "kasininkas" at the bottom of the document but don't ignore the date there.
# - Make sure you don't consider a receipt, pinigu priemimo kvitas or any other payment confirmation as a separate document.
#   An invoice can include a receipt if it has already been paid.

# OUTPUT FORMAT (STRICT)
# - Return ONLY a valid JSON object in ONE SINGLE LINE (compact form): no newlines, no \n, no \r, no tabs,
#   and no spaces outside string values.
# - Do not use Markdown or code fences.
# - No trailing commas.
# - Do NOT wrap in quotes or escape characters.
# - Do NOT include any explanations, comments, or extra text outside the JSON.
# - The output must be directly parsable by JSON.parse().

# DATA TO USE
# - Prefer values already present in PREVIOUS_PARTIAL_JSON (do NOT alter them).
# - Use GLUED_RAW_TEXT ONLY to add the missing tail (additional line items, missing fields)
#   and to resolve fields not present in PREVIOUS_PARTIAL_JSON.
# """






# # =========================
# # 3) ОСНОВНЫЕ ФУНКЦИИ
# # =========================

# # def _client_with_timeout(timeout_seconds: float | int | None) -> genai.Client:
# #     """
# #     Возвращает глобальный клиент, либо создаёт временный клиент с другим таймаутом.
# #     """
# #     if timeout_seconds is None:
# #         return gemini_client
# #     return genai.Client(
# #         api_key=GEMINI_API_KEY,
# #         http_options=types.HttpOptions(timeout=int(float(timeout_seconds) * 1000))
# #     )

# def _client_with_timeout(timeout_seconds: float | int | None) -> genai.Client:
#     if not GEMINI_API_KEY:
#         raise RuntimeError("GEMINI_API_KEY not set. Direct Gemini client disabled.")

#     if timeout_seconds is None:
#         eff = MAX_SDK_TIMEOUT
#     else:
#         eff = min(float(timeout_seconds), MAX_SDK_TIMEOUT)

#     return genai.Client(
#         api_key=GEMINI_API_KEY,
#         http_options=types.HttpOptions(timeout=int(eff * 1000))
#     )

# def ask_gemini(
#     text: str,
#     prompt: str,
#     model: str = "gemini-2.5-flash",
#     temperature: float = 1.0,
#     max_output_tokens: int = 20000,
#     timeout_seconds: float | int | None = None,  # локальный override
#     logger: logging.Logger | None = None,
# ) -> str:
#     """
#     Один запрос к Gemini API.
#     timeout_seconds — локальный таймаут в секундах (если None, берём глобальный из клиента).
#     """
#     log = logger or LOGGER
#     prompt = prompt or ""
#     text = text or ""
#     full_prompt = prompt + "\n\n" + text
#     eff_timeout = timeout_seconds if timeout_seconds is not None else GEMINI_TIMEOUT_SECONDS
#     log.info(
#         "[Gemini] Request start model=%s len_text=%d len_prompt=%d total_len=%d timeout=%ss",
#         model, len(text), len(prompt), len(full_prompt), eff_timeout
#     )

#     client = _client_with_timeout(timeout_seconds)

#     t0 = time.perf_counter()
#     response = client.models.generate_content(
#         model=model,
#         contents=full_prompt,
#         config={
#             "max_output_tokens": max_output_tokens
#         }
#     )
#     elapsed = time.perf_counter() - t0

#     result = (getattr(response, "text", "") or "").strip()
#     preview = result[:500].replace("\n", " ")
#     log.info("[Gemini] OK model=%s len=%d elapsed=%.2fs preview=%r",
#              model, len(result), elapsed, preview)
#     return result


# def ask_gemini_with_retry(
#     text: str,
#     prompt: str,
#     model: str = "gemini-3.1-flash-lite",
#     max_retries: int = 2,
#     wait_seconds: int = 10,
#     temperature: float = 1.0,
#     max_output_tokens: int = 20000,
#     timeout_seconds: float | int = 90,
#     logger: logging.Logger | None = None,
# ) -> str:
#     """
#     Повторяет запрос при Rate Limit / временных сбоях и логирует события.
#     При критических ошибках (исчерпаны retry, spend cap, billing) шлёт Telegram.
#     """
#     log = logger or LOGGER
#     last_exc = None

#     for attempt in range(max_retries + 1):
#         log.info("[Gemini] Attempt %d/%d model=%s timeout=%ss",
#                  attempt + 1, max_retries + 1, model, timeout_seconds)
#         t_attempt = time.perf_counter()
#         try:
#             result = ask_gemini(
#                 text=text,
#                 prompt=prompt,
#                 model=model,
#                 max_output_tokens=max_output_tokens,
#                 timeout_seconds=timeout_seconds,
#                 logger=log,
#             )
#             elapsed_attempt = time.perf_counter() - t_attempt
#             log.info("[Gemini] Attempt %d succeeded in %.2fs",
#                      attempt + 1, elapsed_attempt)
#             return result

#         except GEMINI_RATE_EXCS as e:
#             elapsed_attempt = time.perf_counter() - t_attempt
#             log.warning(
#                 "[Gemini] Rate limit (%s). attempt=%d/%d elapsed=%.2fs wait=%ds",
#                 e.__class__.__name__, attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds,
#                 exc_info=True,
#             )
#             last_exc = e

#             # Проверяем — это spend cap / billing или обычный rate limit?
#             _notify_gemini_error_if_critical(e, model, log)

#             if attempt < max_retries:
#                 time.sleep(wait_seconds)
#                 continue
#             break

#         except openai.RateLimitError as e:
#             elapsed_attempt = time.perf_counter() - t_attempt
#             log.warning(
#                 "[Gemini/OpenAI] Rate limit (%s). attempt=%d/%d elapsed=%.2fs wait=%ds",
#                 e.__class__.__name__, attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds,
#                 exc_info=True,
#             )
#             last_exc = e
#             if attempt < max_retries:
#                 time.sleep(wait_seconds)
#                 continue
#             break

#         except Exception as e:
#             elapsed_attempt = time.perf_counter() - t_attempt
#             msg = str(e).lower()
#             retryable = (
#                 "rate limit" in msg
#                 or "429" in msg
#                 or "too many requests" in msg
#                 or "502" in msg
#                 or "503" in msg
#                 or "bad gateway" in msg
#                 or "server error" in msg
#                 or "overloaded" in msg
#             )
#             if retryable:
#                 log.warning(
#                     "[Gemini] Retryable error. attempt=%d/%d elapsed=%.2fs wait=%ds err=%s",
#                     attempt + 1, max_retries + 1, elapsed_attempt, wait_seconds, e,
#                     exc_info=True,
#                 )
#                 last_exc = e
#                 _notify_gemini_error_if_critical(e, model, log)
#                 if attempt < max_retries:
#                     time.sleep(wait_seconds)
#                     continue
#                 break
#             else:
#                 log.exception("[Gemini] Non-retryable error after %.2fs", elapsed_attempt)
#                 raise

#     # Все retry исчерпаны — шлём критический Telegram
#     log.error("[Gemini] Exhausted retries. Raising last exception: %r", last_exc)
#     try:
#         _send_telegram(
#             f"🚨 <b>Gemini: все retry исчерпаны</b>\n"
#             f"<b>Model:</b> <code>{model}</code>\n"
#             f"<b>Attempts:</b> {max_retries + 1}\n"
#             f"<b>Last error:</b> {str(last_exc)[:300]}",
#             dedup_key="gemini_retries_exhausted",
#             dedup_ttl=600,  # 10 минут
#         )
#     except Exception:
#         pass
#     raise last_exc


# def _notify_gemini_error_if_critical(exc: Exception, model: str, log) -> None:
#     """
#     Отличает обычный rate limit от критических ошибок (spend cap, billing).
#     Обычный 429 per-minute — игнорируем (он часто случается при пиках).
#     Spend cap / billing — шлём Telegram сразу.
#     """
#     msg = str(exc).lower()
    
#     # Индикаторы того что это НЕ обычный rate limit а что-то серьёзное
#     critical_markers = [
#         "billing",              # billing account issue
#         "suspended",            # проект заморожен
#         "exceeded the quota",   # превышен дневной лимит (не минутный)
#         "per day",              # per-day quota
#         "spend",                # spend cap
#         "budget",
#         "permission_denied",    # 403
#         "not active",           # billing account not active
#     ]
    
#     if any(marker in msg for marker in critical_markers):
#         try:
#             _send_telegram(
#                 f"🚨 <b>Gemini: критическая ошибка (не обычный rate limit!)</b>\n"
#                 f"<b>Model:</b> <code>{model}</code>\n"
#                 f"<b>Error:</b> {str(exc)[:400]}\n\n"
#                 f"Возможные причины: Spend Cap €100 достигнут / billing issue / daily quota exceeded.\n"
#                 f"Проверь AI Studio и Billing.",
#                 dedup_key="gemini_critical_error",
#                 dedup_ttl=300,  # 5 минут
#             )
#         except Exception as tg_err:
#             log.warning(f"[Gemini] Failed to send critical Telegram: {tg_err}")
#     else:
#         # Обычный rate limit — шлём только раз в 15 минут чтобы знать что пики есть
#         try:
#             _send_telegram(
#                 f"⚠️ <b>Gemini rate limit hit</b>\n"
#                 f"<b>Model:</b> <code>{model}</code>\n"
#                 f"<b>Error:</b> {str(exc)[:200]}",
#                 dedup_key="gemini_rate_limit_warning",
#                 dedup_ttl=900,  # 15 минут
#             )
#         except Exception:
#             pass




# # =========================
# # 3) POVTORNYJ REQUEST V GEMINI LITE JESLE OBORVAN JSON
# # =========================

# # --- Truncation detection -----------------------------------------------------

# END_SUSPECTS = {',', ':', '"', '{', '[', '-', '\\'}

# def is_truncated_json(s: str) -> bool:
#     if not s:
#         return False
#     txt = s.strip()
#     # 1) подозрительный финальный символ
#     if txt and txt[-1] in END_SUSPECTS:
#         return True
#     # 2) незакрытые скобки / строки
#     braces = brackets = 0
#     in_string = False
#     escape = False
#     for ch in txt:
#         if in_string:
#             if escape:
#                 escape = False
#             elif ch == '\\':
#                 escape = True
#             elif ch == '"':
#                 in_string = False
#         else:
#             if ch == '"':
#                 in_string = True
#             elif ch == '{':
#                 braces += 1
#             elif ch == '}':
#                 braces -= 1
#             elif ch == '[':
#                 brackets += 1
#             elif ch == ']':
#                 brackets -= 1
#     if braces > 0 or brackets > 0 or in_string:
#         return True
#     # 3) типичные EOF-ошибки парсера
#     try:
#         import json
#         json.loads(txt)
#         return False
#     except Exception as e:
#         m = str(e).lower()
#         return any(k in m for k in ("eof while parsing", "unterminated", "expecting value"))


# def ask_gemini_lite_with_model_fallback(
#     text: str,
#     prompt: str,
#     primary_model: str,
#     fallback_model: str,
#     temperature: float = 0.0,
#     max_output_tokens: int = 20000,
#     timeout_seconds: float = 60,
#     logger: logging.Logger | None = None,
# ) -> str:
#     """
#     Утилитный вызов: 1 попытка primary → 1 попытка fallback → raise.
#     Без retry, короткий timeout. Для pre_classify, enhanced_ocr, dup_check и т.д.
#     """
#     log = logger or LOGGER

#     # Primary — 1 попытка
#     try:
#         result = ask_gemini(
#             text=text, prompt=prompt, model=primary_model,
#             temperature=temperature, max_output_tokens=max_output_tokens,
#             timeout_seconds=timeout_seconds, logger=log,
#         )
#         if result and result.strip():
#             return result
#         log.warning("[UTIL-LLM] Primary %s returned empty → fallback %s", primary_model, fallback_model)
#     except Exception as e:
#         log.warning("[UTIL-LLM] Primary %s failed: %s → fallback %s", primary_model, e, fallback_model)

#     # Fallback — 1 попытка
#     result = ask_gemini(
#         text=text, prompt=prompt, model=fallback_model,
#         temperature=temperature, max_output_tokens=max_output_tokens,
#         timeout_seconds=timeout_seconds, logger=log,
#     )
#     return result


# # --- Retry prompt builder -----------------------------------------------------

# def build_repair_prompt(new_prompt: str, glued_raw_text: str, broken_json: str) -> tuple[str, str]:
#     """
#     Склеивает high-level "вторая попытка" сообщение с правилами:
#     - контекст (финансовые документы),
#     - что именно можно/нельзя делать,
#     - строгий формат вывода.
#     Возвращает (prompt, text) для ask_gemini_with_retry (он сам делает prompt + "\n\n" + text).
#     """
#     prompt = (
#         f"{new_prompt}\n\n"
#         "CONTEXT\n"
#         "You are extracting structured information from the OCR text of financial documents (invoices, receipts, or similar).\n"
#         "The partially extracted JSON in BROKEN_JSON already contains valid values that MUST be preserved as-is.\n\n"
#         "YOUR TASK\n"
#         "- Continue exactly where BROKEN_JSON was truncated.\n"
#         "- Do NOT modify, correct, or re-interpret any existing values (keys, values, types, order) already present in BROKEN_JSON.\n"
#         "- Only finish incomplete structures (close objects/arrays/strings) and complete the obviously missing tail (e.g., last line item).\n"
#         "- Use GLUED_RAW_TEXT only to resolve an obviously missing value for an already-started object in BROKEN_JSON.\n"
#         "- If unsure about a value, OMIT the field instead of guessing.\n\n"
#         "ALLOWED ACTIONS\n"
#         "- Close any unfinished objects/arrays/strings.\n"
#         "- Add only the fields/items required to make the JSON syntactically valid and structurally complete.\n"
#         "- Keep field naming and typing consistent with what is already present (e.g., keep numbers as numbers if they are already numeric, keep strings as strings, keep boolean as true/false).\n\n"
#         "RESTRICTIONS\n"
#         "- Do NOT change, delete, normalize, or translate any existing values in BROKEN_JSON.\n"
#         "- Do NOT re-extract everything from scratch; only complete what was started and cut off.\n"
#         "- Do NOT invent new top-level keys/documents/items that were not begun in BROKEN_JSON.\n\n"
#         "DATA RULES (from the original instruction)\n"
#         "- Booleans must be true/false (not strings).\n"
#         "- Dates you add should be yyyy-mm-dd if obvious; otherwise omit.\n"
#         "- Use dot as decimal separator and do NOT change precision of existing numbers/number-strings.\n"
#         "- Each document object contains seller/buyer fields, monetary amounts (amount_wo_vat, vat_amount, amount_with_vat, vat_percent), currency, and line_items[].\n"
#         "- If multiple VAT rates exist in BROKEN_JSON, do NOT recompute or alter them.\n"
#         "- Units should remain as in BROKEN_JSON; if you must add a unit and it is unclear, use 'vnt'.\n\n"
#         "OUTPUT FORMAT (STRICT)\n"
#         "- Return ONLY a valid JSON object in ONE SINGLE LINE (compact). No markdown, no comments, no code fences, no extra text.\n"
#         "- The result must be directly parsable by JSON.parse().\n"
#     )

#     # Вторая часть уходит в "text": исходный контекст и обрывок
#     text = (
#         "GLUED_RAW_TEXT:\n"
#         f"{glued_raw_text}\n\n"
#         "BROKEN_JSON:\n"
#         f"{broken_json}"
#     )
#     return prompt, text


# # --- Gemini-lite repair wrapper ----------------------------------------------

# def repair_truncated_json_with_gemini_lite(*, broken_json, glued_raw_text, logger=None):
#     """
#     Делает повторный запрос к Gemini 2.5 Lite с обновлённым промптом:
#     - объясняем, что это вторая попытка и JSON был обрезан,
#     - просим аккуратно завершить начатый JSON, не меняя уже извлечённые значения.
#     Возвращает строку с ОДНОЛИНЕЙНЫМ валидным JSON.
#     """
#     new_retry_prompt = (
#         "Second attempt. In the previous response, you tried to extract structured data from the OCR text "
#         "of a financial document (invoice, receipt, or similar), but the JSON you returned was truncated. "
#         "I'm now providing you with the same OCR text together with your truncated JSON and updated instructions. "
#         "Your task is to carefully finish, extract missing data and repair the JSON without altering any information that was already extracted."
#     )
#     prompt, text = build_repair_prompt(new_retry_prompt, glued_raw_text, broken_json)
#     return ask_gemini_lite_with_model_fallback(
#         text=text,
#         prompt=prompt,
#         primary_model="gemini-2.5-flash-lite",
#         fallback_model="gemini-3.1-flash-lite",
#         temperature=0.0,
#         max_output_tokens=20000,
#         timeout_seconds=60,
#         logger=logger,
#     )




# # =========================
# # 4) POVTORNYJ REQUEST V GEMINI LITE PRI DETALIAI I LINEITEMS 20 XOT V DOKUMENTE IX BOLSHE (truncated_json=true)
# # =========================

# def build_truncated_followup_prompt(glued_raw_text: str, previous_json: str) -> tuple[str, str]:
#     """
#     Собирает (prompt, text) для запроса в gemini-2.5-flash-lite,
#     чтобы достроить усечённый JSON до полного.
#     """
#     prompt = GEMINI_TRUNCATED_TO_FULL_PROMPT
#     text = (
#         "GLUED_RAW_TEXT:\n"
#         f"{glued_raw_text}\n\n"
#         "PREVIOUS_PARTIAL_JSON:\n"
#         f"{previous_json}"
#     )
#     return prompt, text


# def request_full_json_with_gemini_lite(
#     *,
#     glued_raw_text: str,
#     previous_json: str,
#     logger: logging.Logger | None = None,
# ) -> str:
#     """
#     Один удобный вызов: берём новый follow-up промпт и шлём в gemini-2.5-flash-lite.
#     Возвращает строку с ОДНОЛИНЕЙНЫМ валидным JSON (как модель ответит).
#     """
#     prompt, text = build_truncated_followup_prompt(glued_raw_text, previous_json)
#     return ask_gemini_lite_with_model_fallback(
#         text=text,
#         prompt=prompt,
#         primary_model="gemini-2.5-flash-lite",
#         fallback_model="gemini-3.1-flash-lite",
#         temperature=0.2,
#         max_output_tokens=30000,
#         timeout_seconds=90,
#         logger=logger,
#     )





