import psycopg2
import psycopg2.extras

from .base import DataSource

# Odoo domain operator -> SQL operator. Deliberately excludes anything that
# isn't a simple parameterized comparison (no raw SQL fragments ever reach
# the query string from the LLM's output).
_OP_MAP = {
    "=": "=",
    "!=": "!=",
    ">": ">",
    "<": "<",
    ">=": ">=",
    "<=": "<=",
    "like": "LIKE",
    "ilike": "ILIKE",
    "in": "IN",
    "not in": "NOT IN",
}


class PostgresDataSource(DataSource):
    """Read-only access to a Postgres database, restricted to an explicit
    table/column allowlist (config-defined, not the database's own schema) —
    there is no per-row ACL layer like Odoo's `env`, so this allowlist is the
    only thing standing between the LLM's query plan and the raw database."""

    def __init__(self, dsn, tables_config=None):
        """tables_config: {table_name: {"label": str, "fields": [str, ...],
        "chart_label_field": str|None, "chart_value_field": str|None}}.
        May be empty/None at first and filled in later via set_allowlist()
        (interactive /connect + /tables use flow)."""
        self.dsn = dsn
        self.tables_config = tables_config or {}

    def _connect(self):
        return psycopg2.connect(self.dsn)

    def list_tables(self):
        return self.tables_config

    def set_allowlist(self, tables_config):
        self.tables_config = tables_config

    def discover_schema(self):
        """Introspect all user tables/columns in the `public` schema via
        information_schema — this is metadata only (no row data touched),
        used to let the user pick an allowlist interactively instead of
        hand-writing a config file up front."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT table_name, column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    ORDER BY table_name, ordinal_position
                """)
                schema = {}
                for table_name, column_name in cur.fetchall():
                    schema.setdefault(table_name, []).append(column_name)
                return schema

    def _validate(self, table, fields):
        if table not in self.tables_config:
            raise ValueError(f"table not allowed: {table!r}")
        allowed_fields = set(self.tables_config[table]["fields"])
        bad = [f for f in fields if f not in allowed_fields]
        if bad:
            raise ValueError(f"fields not allowed on {table!r}: {bad!r}")

    def query(self, table, domain, fields, limit, order):
        domain = domain or []
        self._validate(table, fields + [c[0] for c in domain])

        where_sql, params = self._build_where(domain)
        select_cols = ", ".join(f'"{f}"' for f in fields)
        sql = f'SELECT {select_cols} FROM "{table}"'
        if where_sql:
            sql += f" WHERE {where_sql}"
        if order:
            field, _, direction = order.partition(" ")
            direction = "DESC" if direction.lower() == "desc" else "ASC"
            if field not in self.tables_config[table]["fields"]:
                raise ValueError(f"order field not allowed: {field!r}")
            sql += f' ORDER BY "{field}" {direction}'
        sql += " LIMIT %s"
        params.append(min(int(limit or 50), 50))

        with self._connect() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(sql, params)
                return [dict(row) for row in cur.fetchall()]

    def _build_where(self, domain):
        clauses = []
        params = []
        for field, op, value in domain:
            sql_op = _OP_MAP.get(op)
            if sql_op is None:
                raise ValueError(f"operator not allowed: {op!r}")
            if sql_op in ("IN", "NOT IN"):
                if not isinstance(value, (list, tuple)) or not value:
                    raise ValueError(f"{op} requires a non-empty list value")
                placeholders = ", ".join(["%s"] * len(value))
                clauses.append(f'"{field}" {sql_op} ({placeholders})')
                params.extend(value)
            else:
                clauses.append(f'"{field}" {sql_op} %s')
                params.append(value)
        return " AND ".join(clauses), params
