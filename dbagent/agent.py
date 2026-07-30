import decimal

from .gemini_client import GeminiClient

CHART_MAX_ROWS = 10
MAX_ROWS = 50

TOOL_ROUTER_PROMPT = """Sen bir veritabanı sorgu asistanısın. Kullanıcının sorusuna yanıt
vermek için hangi araç(lar)ın kullanılması gerektiğine karar ver.

Kullanılabilir araçlar:
1. query_data — canlı veritabanı verisi sorgular. Sayısal/listeleme sorularında kullanılır.
   Sorgulanabilir tablolar: {models}
2. search_docs — bilinen değil, bu sürümde devre dışı (RAG kaynağı yok).

DİKKAT: Yalnızca cümlede tablo/alan adına benzeyen kelimeler geçiyor diye araç seçme.
Sorunun GERÇEK NİYETİNİ değerlendir. Veritabanıyla hiç alakası olmayan bir soru için
tools boş liste [] olmalı.

Son konuşma geçmişi (araç, tablo, soru):
{recent_turns}

VARSAYILAN KURAL: Kullanıcının sorusu kısa/belirsizse (örn. "kimlerden?", "fiyatları?",
"toplamı?") EN SON TURDAKİ ARAÇ VE TABLOYU TEKRAR SEÇ. Hangi bağlamda olduğumuzu SON
TURDAN anla, kelimenin kendisinden değil. Yalnızca kullanıcı YENİ bir konu için AÇIK
bir isim/kelime kullanırsa araç/tablo değiştir.

Yalnızca şu JSON formatında yanıt ver:
{{"tools": ["query_data", ...], "model": "<query_data için tablo adı ya da null>", "reasoning": "<kısa açıklama>"}}

Eğer soru hiçbir araçla ilgili değilse tools boş liste [] yap.
"""

PLAN_PROMPT = """Sen bir SQL sorgu planlayıcısısın. Kullanıcının sorusunu ve seçilen
tabloyu kullanarak bir filtre (domain) ve alan listesi oluştur.

Tablo: {model}
Kullanılabilir alanlar: {fields}

Domain formatı: [["alan", "operatör", "değer"], ...]
Operatörler: =, !=, >, <, >=, <=, like, ilike, in, not in

Sıralama gerekiyorsa (örn. "en pahalı", "en çok") order alanını kullan.
Order formatı: "alan_adi desc" veya "alan_adi asc".

Yalnızca şu JSON formatında yanıt ver:
{{"domain": [...], "fields": [...], "order": "<alan asc|desc ya da boş string>", "limit": <int, max 50>, "filter_changed": <true|false>}}

filter_changed ÇOK ÖNEMLİDİR:
- Kullanıcı önceki sorgudan FARKLI bir filtre/kısıtlama istiyorsa: filter_changed=true.
- Kullanıcı sadece önceki sonuç kümesi hakkında farklı bir DETAY soruyorsa (örn. "kimlerden?",
  "fiyatları?", "toplamı ne?"): filter_changed=false, domain önemli değil (yok sayılacak).

Sorgu çok genelse domain'i boş liste [] yap ve filter_changed=true yap.

Önceki tur (varsa, aynı tablo üzerinde): {previous_turn}
"""

SUMMARY_PROMPT = """Sen bir veri asistanısın. Aşağıdaki bilgiyi kullanıcının sorusuna
doğal, kısa ve net bir Türkçe yanıt haline getir. Sayısal özetler varsa SADECE aşağıdaki
ham veriden hesapla.

ÖNEMLİ: Yalnızca aşağıda verilen bilgiyi kullan. Listede olmayan bir kayıttan asla
bahsetme. "Bulunan kayıt sayısı" değeri her zaman doğrudur.

Kullanıcının orijinal sorusu: {question}

--- Sorgu sonucu ---
Sorgulanan tablo: {model}
Bulunan kayıt sayısı: {count}
Ham veri (JSON): {data}

Yalnızca doğal dilde yanıt ver, JSON değil, markdown formatlaması kullanma.
"""


def get_llm_client():
    return GeminiClient()


def _validate_domain(domain):
    if not isinstance(domain, list):
        raise ValueError("domain must be a list")
    for clause in domain:
        if not (isinstance(clause, list) and len(clause) == 3):
            raise ValueError(f"invalid domain clause: {clause!r}")
        field, op, _value = clause
        if not isinstance(field, str) or not isinstance(op, str):
            raise ValueError(f"invalid domain clause types: {clause!r}")
    return domain


def run_agent(datasource, question, history=None):
    llm = get_llm_client()
    ctx = _prepare_context(datasource, question, llm, history=history)
    if ctx.get("early_return"):
        return ctx["early_return"]

    answer = llm.complete_text("Sen yardımsever bir veri asistanısın.", _summary_prompt(ctx))
    ctx["trace"].append({"step": "summarize", "output": {"answer": answer}})
    return _finalize(datasource, ctx, answer)


def stream_answer(datasource, question, history=None):
    """Generator: yields text chunks, then a final {"__final__": True, **result} dict."""
    llm = get_llm_client()
    ctx = _prepare_context(datasource, question, llm, history=history)
    if ctx.get("early_return"):
        result = ctx["early_return"]
        yield result["answer"]
        yield {"__final__": True, **result}
        return

    chunks = []
    for chunk in llm.stream_text("Sen yardımsever bir veri asistanısın.", _summary_prompt(ctx)):
        chunks.append(chunk)
        yield chunk
    answer = "".join(chunks)
    ctx["trace"].append({"step": "summarize", "output": {"answer": answer}})
    yield {"__final__": True, **_finalize(datasource, ctx, answer)}


def _summary_prompt(ctx):
    model = ctx["model"]
    return SUMMARY_PROMPT.format(
        question=ctx["question"],
        model=model or "(yok)",
        count=len(ctx["records"]),
        data=ctx["records"][:MAX_ROWS],
    )


def _finalize(datasource, ctx, answer):
    return {
        "answer": answer,
        "model": ctx["model"],
        "count": len(ctx["records"]),
        "tools": ctx["tools"],
        "domain": ctx["domain"],
        "fields": ctx["fields"],
        "limit": ctx["limit"],
        "order": ctx["order"],
        "chart": _build_chart(datasource, ctx["model"], ctx["records"]),
        "steps": ctx["trace"],
    }


def _build_chart(datasource, model, records):
    if not model or not records or len(records) > CHART_MAX_ROWS:
        return None

    tables = datasource.list_tables()
    config = tables.get(model, {})
    label_field = config.get("chart_label_field")
    value_field = config.get("chart_value_field")
    if not label_field or not value_field:
        return None

    points = []
    for rec in records:
        value = rec.get(value_field)
        # psycopg2 returns numeric columns as Decimal, not float/int.
        if isinstance(value, decimal.Decimal):
            value = float(value)
        if not isinstance(value, (int, float)):
            continue
        label = rec.get(label_field)
        if isinstance(label, (list, tuple)) and len(label) == 2:
            label = label[1]
        points.append({"label": str(label), "value": value})

    if len(points) < 2:
        return None
    return {"points": points, "value_label": value_field}


def _prepare_context(datasource, question, llm, history=None):
    history = history or []
    trace = []

    tables = datasource.list_tables()
    models_desc = "\n".join(f"- {m}: {info['label']}" for m, info in tables.items())
    recent_turns = "\n".join(
        f"- araç={h.get('tools')}, tablo={h.get('model')}, soru={h['question']!r}"
        for h in history[-3:]
    ) or "(yok)"
    routing = llm.complete_json(
        TOOL_ROUTER_PROMPT.format(models=models_desc, recent_turns=recent_turns),
        question,
    )
    trace.append({"step": "route", "output": routing})

    tool_list = routing.get("tools") or []
    model = routing.get("model")

    if not tool_list:
        return {
            "early_return": {
                "answer": "Bu soruyu mevcut verilerle yanıtlayamıyorum. "
                f"Sorgulanabilir tablolar: {', '.join(tables)}",
                "model": None,
                "count": 0,
                "tools": [],
                "steps": trace,
            }
        }

    records = []
    domain = fields = limit = order = None
    previous_turn = None

    if "query_data" in tool_list and model in tables:
        allowed_fields = tables[model]["fields"]
        previous_turn = _previous_turn_context(history, model)
        plan = llm.complete_json(
            PLAN_PROMPT.format(model=model, fields=allowed_fields, previous_turn=previous_turn),
            question,
        )
        trace.append({"step": "plan", "output": plan})

        filter_changed = plan.get("filter_changed", True)
        if not filter_changed and previous_turn and previous_turn.get("domain") is not None:
            domain = previous_turn["domain"]
            fields = previous_turn.get("fields") or allowed_fields
            limit = previous_turn.get("limit") or MAX_ROWS
            order = previous_turn.get("order")
        else:
            domain = _validate_domain(plan.get("domain", []))
            requested_fields = plan.get("fields") or allowed_fields
            fields = [f for f in requested_fields if f in allowed_fields]
            if not fields:
                fields = allowed_fields
            limit = min(int(plan.get("limit") or MAX_ROWS), MAX_ROWS)
            order = plan.get("order") or None
            if order:
                order_field = order.split()[0]
                if order_field not in allowed_fields:
                    order = None

        records = datasource.query(model, domain, fields, limit, order)
        trace.append({"step": "execute", "output": {"count": len(records)}})
    else:
        model = None

    if not records:
        return {
            "early_return": {
                "answer": "Bu konuda mevcut verilerde bir sonuç bulamadım.",
                "model": model,
                "count": 0,
                "tools": tool_list,
                "domain": domain,
                "steps": trace,
            }
        }

    return {
        "question": question,
        "model": model,
        "records": records,
        "tools": tool_list,
        "domain": domain,
        "fields": fields,
        "limit": limit,
        "order": order,
        "trace": trace,
    }


def _previous_turn_context(history, model):
    for turn in reversed(history):
        if turn.get("model") == model:
            return {
                "question": turn["question"],
                "domain": turn.get("domain", []),
                "fields": turn.get("fields"),
                "limit": turn.get("limit"),
                "order": turn.get("order"),
                "count": turn.get("count"),
            }
    return None
