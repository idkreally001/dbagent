import argparse
import os
import shlex
import sys

from .agent import stream_answer
from .chart import render_ascii_chart
from .datasources.odoo_source import ODOO_TABLES, OdooDataSource
from .datasources.postgres_source import PostgresDataSource

HISTORY_TURNS = 10

HELP_TEXT = """Komutlar:
  /connect host=... port=5432 user=... password=... dbname=...   veritabanına bağlan
  /connect postgresql://user:pass@host:port/dbname                 ya da doğrudan DSN
  /tables                                                          tabloları listele (40'tan fazlaysa filtre iste)
  /tables <arama>                                                  isimde <arama> geçen tabloları listele
  /tables use tablo1 tablo2 ...                                    sorgulanabilir tabloları seç (allowlist)
  /help                                                             bu mesaj
  Ctrl+D                                                            çıkış

Bağlanmadan ve en az bir tablo seçmeden soru sorulamaz.
Büyük şemalarda (Odoo gibi yüzlerce tablo) önce /tables <konu> ile ara, sonra /tables use ile seç.
"""


def _parse_connect_args(rest):
    rest = rest.strip()
    if not rest:
        return None
    if "://" in rest.split()[0]:
        return rest.split()[0]

    parts = dict(kv.split("=", 1) for kv in shlex.split(rest) if "=" in kv)
    host = parts.get("host", "localhost")
    port = parts.get("port", "5432")
    user = parts.get("user", "")
    password = parts.get("password", "")
    dbname = parts.get("dbname", "")
    if not (user and dbname):
        print("error: user= ve dbname= zorunlu (veya doğrudan bir DSN ver)")
        return None
    auth = f"{user}:{password}" if password else user
    return f"postgresql://{auth}@{host}:{port}/{dbname}"


def cmd_connect(state, rest):
    dsn = _parse_connect_args(rest)
    if not dsn:
        return
    try:
        ds = PostgresDataSource(dsn)
        schema = ds.discover_schema()
    except Exception as exc:  # noqa: BLE001
        print(f"bağlantı hatası: {exc}")
        return

    state["datasource"] = ds
    state["schema"] = schema
    state["history"] = []
    print(f"bağlandı. {len(schema)} tablo bulundu — /tables ile listele, "
          f"/tables use <tablo...> ile hangilerini sorgulanabilir yapacağını seç.")


def cmd_tables(state, rest):
    ds = state.get("datasource")
    if not ds:
        print("önce /connect ile bağlan.")
        return

    rest = rest.strip()
    if rest.startswith("use"):
        names = rest[len("use"):].split()
        if not names:
            print("kullanım: /tables use tablo1 tablo2 ...")
            return
        schema = state["schema"]
        unknown = [n for n in names if n not in schema]
        if unknown:
            print(f"bilinmeyen tablo(lar): {', '.join(unknown)}")
            return
        allowlist = {
            name: {
                "label": name,
                "fields": schema[name],
                "chart_label_field": schema[name][0] if schema[name] else None,
                "chart_value_field": next(
                    (c for c in schema[name] if c not in ("id", schema[name][0])), None
                ),
            }
            for name in names
        }
        ds.set_allowlist(allowlist)
        print(f"sorgulanabilir tablolar: {', '.join(names)}")
        return

    schema = state.get("schema") or {}
    active = set(ds.list_tables())
    if not schema:
        print("(tablo bulunamadı)")
        return

    search = rest.strip().lower()
    names = sorted(schema)
    if search:
        names = [n for n in names if search in n.lower()]
        if not names:
            print(f"'{search}' ile eşleşen tablo yok.")
            return
    elif len(names) > 40:
        print(f"{len(names)} tablo bulundu — hepsini göstermek yerine filtrele: "
              f"/tables <arama_kelimesi> (örn. /tables product)\n")
        return

    for name in names:
        cols = schema[name]
        marker = "*" if name in active else " "
        preview = ", ".join(cols[:6]) + (", ..." if len(cols) > 6 else "")
        print(f" {marker} {name} ({preview})")


def repl(initial_datasource=None, initial_schema=None):
    print("dbagent — doğal dilde veritabanı sorgu asistanı. /help için yardım, çıkmak için Ctrl+D.\n")
    state = {"datasource": initial_datasource, "schema": initial_schema or {}, "history": []}

    while True:
        try:
            line = input("> ").strip()
        except EOFError:
            print()
            break
        if not line:
            continue

        if line.startswith("/connect"):
            cmd_connect(state, line[len("/connect"):])
            continue
        if line.startswith("/tables"):
            cmd_tables(state, line[len("/tables"):])
            continue
        if line in ("/help", "/?"):
            print(HELP_TEXT)
            continue
        if line.startswith("/"):
            print(f"bilinmeyen komut: {line} (/help)")
            continue

        datasource = state["datasource"]
        if not datasource or not datasource.list_tables():
            print("önce /connect ile bağlan ve /tables use ile tablo seç (/help).")
            continue

        question = line
        history = state["history"]
        final_result = None
        try:
            for item in stream_answer(datasource, question, history=history[-HISTORY_TURNS:]):
                if isinstance(item, dict) and item.get("__final__"):
                    final_result = item
                    break
                print(item, end="", flush=True)
        except Exception as exc:  # noqa: BLE001 — never let one bad turn kill the session
            print(f"\nhata: {exc}")
            continue
        print()

        if final_result:
            chart = final_result.get("chart")
            if chart:
                print()
                print(render_ascii_chart(chart))
            print(f"\n[tablo: {final_result.get('model')} · {final_result.get('count')} kayıt]\n")
            history.append({"question": question, **final_result})


def main():
    parser = argparse.ArgumentParser(description="Doğal dilde veritabanı sorgu asistanı.")
    parser.add_argument("--dsn", help="Başlangıçta bağlanılacak Postgres DSN (opsiyonel, "
                         "veya DB_DSN env var). Vermezsen /connect ile bağlanırsın.")
    parser.add_argument("--preset", choices=["odoo"],
                         help="odoo: --dsn verilen DB'de doğrudan bilinen sale/product/stock "
                              "tablolarını kullan, discovery/tables use atla.")
    args = parser.parse_args()

    dsn = args.dsn or os.environ.get("DB_DSN")
    datasource = None
    schema = None
    if dsn:
        try:
            if args.preset == "odoo":
                datasource = OdooDataSource(dsn)
                schema = {name: cfg["fields"] for name, cfg in ODOO_TABLES.items()}
                print(f"bağlandı (odoo preset, {len(schema)} tablo hazır).\n")
            else:
                datasource = PostgresDataSource(dsn)
                schema = datasource.discover_schema()
                print(f"bağlandı ({len(schema)} tablo bulundu). /tables use <tablo...> ile seç.\n")
        except Exception as exc:  # noqa: BLE001
            sys.exit(f"bağlantı hatası: {exc}")

    repl(datasource, schema)


if __name__ == "__main__":
    main()
