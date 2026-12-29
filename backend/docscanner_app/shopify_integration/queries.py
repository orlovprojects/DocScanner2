"""
GraphQL užklausos. Prašome tik to, ko reikia sąskaitai: el. pašto ir telefono neimame.
Puslapiai maži, nes viena užklausa Shopify negali kainuoti daugiau nei 1000 taškų.
"""
import logging

from .client import ShopifyAuthError, ShopifyError, graphql

logger = logging.getLogger("docscanner_app")


class OrderNotFound(ShopifyError):
    pass

_MONEY = "{ presentmentMoney { amount currencyCode } }"

_LIGHT = f"""
  id name createdAt processedAt test edited displayFinancialStatus
  totalReceivedSet {_MONEY}
  totalOutstandingSet {_MONEY}
  transactions(first: 5) {{ kind status processedAt }}
  refunds(first: 10) {{ id createdAt totalRefundedSet {_MONEY} }}
"""

ORDERS_LIGHT = f"""
query Orders($query: String!, $after: String) {{
  orders(first: 20, after: $after, query: $query, sortKey: UPDATED_AT) {{
    pageInfo {{ hasNextPage endCursor }}
    nodes {{ {_LIGHT} }}
  }}
}}"""

ORDERS_BY_ID = f"""
query OrdersById($ids: [ID!]!) {{
  nodes(ids: $ids) {{ ... on Order {{ {_LIGHT} }} }}
}}"""

_ADDRESS = "{ name company address1 address2 city provinceCode zip country countryCodeV2 }"
_TAX = f"{{ rate priceSet {_MONEY} }}"
_ITEMS = f"""
  lineItems(first: 40, after: $after) {{
    pageInfo {{ hasNextPage endCursor }}
    nodes {{
      id name sku quantity currentQuantity requiresShipping isGiftCard taxable
      originalUnitPriceSet {_MONEY}
      discountAllocations {{
        allocatedAmountSet {_MONEY}
        discountApplication {{ targetSelection targetType value {{ ... on PricingPercentageValue {{ percentage }} }} }}
      }}
      taxLines {_TAX}
      customAttributes {{ key value }}
    }}
  }}
"""

ORDER_FULL = f"""
query Order($id: ID!, $after: String) {{
  order(id: $id) {{
    id name createdAt processedAt test edited taxesIncluded displayFinancialStatus
    presentmentCurrencyCode
    totalPriceSet {_MONEY}
    currentTotalPriceSet {_MONEY}
    totalRefundedSet {_MONEY}
    totalReceivedSet {_MONEY}
    totalTipReceivedSet {_MONEY}
    originalTotalDutiesSet {_MONEY}
    note poNumber
    customAttributes {{ key value }}
    localizedFields(first: 10) {{ nodes {{ key value }} }}
    metafields(first: 20) {{ nodes {{ key value }} }}
    billingAddress {_ADDRESS}
    shippingAddress {_ADDRESS}
    transactions(first: 10) {{ kind status processedAt gateway amountSet {_MONEY} }}
    refunds(first: 50) {{ id }}
    shippingLines(first: 10) {{
      nodes {{
        id title
        originalPriceSet {_MONEY}
        discountedPriceSet {_MONEY}
        taxLines {_TAX}
      }}
    }}
    {_ITEMS}
  }}
}}"""

# Reikia teisės read_customers
ORDER_BUYER = """
query Buyer($id: ID!) {
  order(id: $id) {
    customer { note taxSettings { taxId } metafields(first: 20) { nodes { key value } } }
    purchasingEntity {
      ... on PurchasingCompany { company { name externalId } location { taxSettings { taxRegistrationId } } }
    }
  }
}"""

ORDER_ITEMS = f"""
query OrderItems($id: ID!, $after: String) {{
  order(id: $id) {{ {_ITEMS} }}
}}"""

REFUND_FULL = f"""
query Refund($id: ID!, $after: String) {{
  refund(id: $id) {{
    id createdAt
    transactions(first: 20) {{ nodes {{ kind status processedAt gateway amountSet {_MONEY} }} }}
    refundShippingLines(first: 5) {{ nodes {{ id }} }}
    refundLineItems(first: 50, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{ quantity subtotalSet {_MONEY} lineItem {{ id isGiftCard }} }}
    }}
  }}
}}"""


def _load_rest(store, query, gid, root, conn):
    """Prideda likusius puslapius prie jau gauto pirmojo."""
    page = conn["pageInfo"]
    while page["hasNextPage"]:
        data = graphql(store, query, {"id": gid, "after": page["endCursor"]})[root[0]][root[1]]
        conn["nodes"] += data["nodes"]
        page = data["pageInfo"]


def fetch_order(store, order_id):
    """Pilnas užsakymas su visomis eilutėmis ir grąžinimais."""
    if store.is_etsy:
        saved = store.etsy_orders.filter(order_id=order_id).first()
        if saved is None:
            raise OrderNotFound("Užsakymo duomenų nebėra. Įkelkite jo Etsy failus iš naujo")
        return saved.data
    if store.is_woo:
        from .woo import fetch_orders

        order = fetch_orders(store, [order_id]).get(order_id)
        if order is None:
            raise OrderNotFound("Užsakymas WooCommerce nerastas")
        return order

    gid = f"gid://shopify/Order/{order_id}"
    order = graphql(store, ORDER_FULL, {"id": gid})["order"]
    if not order:
        raise OrderNotFound("Užsakymas Shopify nerastas. Jei jis senesnis nei 60 dienų, programėlei reikia teisės read_all_orders")
    _load_rest(store, ORDER_ITEMS, gid, ("order", "lineItems"), order["lineItems"])
    if store.can_read_customers:
        try:
            order.update(graphql(store, ORDER_BUYER, {"id": gid})["order"] or {})
        except ShopifyAuthError as e:
            logger.warning("[Shopify] buyer data not available shop=%s: %s", store.shop_domain, e)

    refunds = []
    for ref in order["refunds"]:
        refund = graphql(store, REFUND_FULL, {"id": ref["id"]})["refund"]
        _load_rest(store, REFUND_FULL, ref["id"], ("refund", "refundLineItems"), refund["refundLineItems"])
        refunds.append(refund)
    order["refunds"] = refunds
    return order


class OrderLoader:
    """Užsakymai po vieną, bet iš WooCommerce imami keliasdešimt vienu metu: viena užklausa ten lėta."""

    def __init__(self, store, order_ids):
        self.store, self.left, self.ready = store, list(dict.fromkeys(order_ids)), {}

    def get(self, order_id):
        if not self.store.is_woo:
            return fetch_order(self.store, order_id)
        if order_id not in self.ready:
            from .woo import CHUNK, fetch_orders

            if order_id in self.left:
                start = self.left.index(order_id)
                part, self.left = self.left[start:start + CHUNK], self.left[start + CHUNK:]
                self.ready = fetch_orders(self.store, part)
            else:
                self.ready.update(fetch_orders(self.store, [order_id]))     # vėlesnis to paties užsakymo grąžinimas
        if order_id not in self.ready:
            raise OrderNotFound("Užsakymas WooCommerce nerastas")
        return self.ready[order_id]
