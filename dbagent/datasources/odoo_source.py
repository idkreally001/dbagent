from .postgres_source import PostgresDataSource

# Odoo is just Postgres underneath -- when running outside the Odoo process
# (no `env`/ORM available), the same read-only allowlisted query path works
# against its database directly. many2one fields come back as raw ints here
# (no automatic id -> display_name resolution the ORM normally does), so
# callers wanting the friendly label should join in a *_name field via a
# view, or accept the id.

ODOO_TABLES = {
    "sale_order": {
        "label": "Satış Siparişleri",
        "fields": ["name", "partner_id", "amount_total", "state", "date_order"],
        "chart_label_field": "name",
        "chart_value_field": "amount_total",
    },
    # list_price/name live on product_template, not product_product (variants
    # only carry default_code/barcode) -- point directly at the template
    # table since query() doesn't support joins.
    "product_template": {
        "label": "Ürünler",
        "fields": ["id", "default_code", "list_price"],
        "chart_label_field": "default_code",
        "chart_value_field": "list_price",
    },
    "stock_quant": {
        "label": "Stok Durumu",
        "fields": ["product_id", "quantity", "location_id"],
        "chart_label_field": "product_id",
        "chart_value_field": "quantity",
    },
}


def OdooDataSource(dsn, tables_config=None):
    """Thin preset over PostgresDataSource with Odoo's own table/column
    allowlist. No Odoo ACL/record-rule enforcement at this layer -- the DSN's
    Postgres role should itself be a restricted, read-only user."""
    return PostgresDataSource(dsn, tables_config or ODOO_TABLES)
