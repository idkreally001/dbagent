# dbagent

Doğal dilde veritabanı sorgu asistanı — terminal tabanlı, herhangi bir Postgres
veritabanına bağlanabilir. Odoo AI Sorgu Asistanı modülünü geliştirirken aynı
agent mantığının (niyet tespiti → sorgu planlama → salt-okunur çalıştırma →
doğal dil özet) Odoo'ya özgü kalmasının projeyi gereksiz sınırlayabileceğini
fark ettim; bu yüzden aynı hattı Odoo'dan bağımsız, genel bir araca taşıdım.

İlgili Odoo modülü: https://github.com/idkreally001/yzta-bootcamp-ai-assistant

## Özellikler

- `/connect` ile interaktif bağlantı, `information_schema` üzerinden otomatik
  tablo/kolon keşfi
- `/tables <arama>` ile büyük şemalarda arama, `/tables use ...` ile
  sorgulanabilir tabloları seç (allowlist)
- Domain tabanlı filtre (Odoo domain sözdizimi: `[["alan", "op", "değer"], ...]`),
  parametreli SQL'e çevrilir — hiçbir zaman ham string enterpolasyonu yok
- Sayısal sonuçlar için terminalde ASCII bar chart
- `--preset odoo` ile Odoo'nun bilinen sale/product/stock tablolarına doğrudan
  bağlan, discovery adımını atla

## Kurulum

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
export GEMINI_API_KEY=...
```

## Kullanım

```
.venv/bin/python -m dbagent.cli --dsn postgresql://user:pass@host:port/db
```

veya bağlanmadan başlatıp `/connect` ile:

```
.venv/bin/python -m dbagent.cli
> /connect host=localhost user=... password=... dbname=...
> /tables use employees orders
> en yüksek maaşlı 5 çalışan kim?
```

Odoo veritabanına doğrudan bağlanmak için:

```
.venv/bin/python -m dbagent.cli --dsn postgresql://... --preset odoo
```

## Mimari notu

`DataSource` soyut sınıfı (`list_tables`, `query`) agent hattını veri
kaynağından ayırıyor. `PostgresDataSource` bunu generic bir Postgres
implementasyonuyla dolduruyor; `OdooDataSource` sadece bilinen tablo/kolon
allowlist'ini önceden dolduran ince bir preset. Odoo ACL/record-rule katmanı
burada yok — güvenlik sınırı tamamen tablo/kolon allowlist'i, bu yüzden
DSN'nin bağlandığı Postgres rolünün salt-okunur olması öneriliyor.

RAG/prosedür sorgusu bu sürümde yok — yalnızca canlı veri sorgusu.
