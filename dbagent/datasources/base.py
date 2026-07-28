import abc


class DataSource(abc.ABC):
    """Generic tabular data backend. One table == one queryable "model"."""

    @abc.abstractmethod
    def list_tables(self):
        """Return {table_name: {"label": str, "fields": [str, ...],
        "chart_label_field": str|None, "chart_value_field": str|None}}."""
        raise NotImplementedError

    @abc.abstractmethod
    def query(self, table, domain, fields, limit, order):
        """domain: [[field, op, value], ...] (Odoo-style triples).
        Returns list[dict] of rows, using `fields` as keys."""
        raise NotImplementedError
