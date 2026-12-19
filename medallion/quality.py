"""Testes de qualidade de dados: contrato, nulos, duplicidade, faixa e frescor."""
import json
from datetime import date, timedelta

import pandas as pd
import pandera.pandas as pa

from .ops import CheckResult

EXPECTED_KEYS = {"data", "valor"}

SILVER_SCHEMA = pa.DataFrameSchema(
    {
        "data": pa.Column(pa.DateTime, nullable=False),
        "serie_id": pa.Column(str, nullable=False),
        "valor": pa.Column(float, nullable=False),
    },
    unique=["serie_id", "data"],
    strict=True,
)


def check_contract(serie_id: str, payload: str):
    """Bronze -> Silver: o JSON tem o formato que esperamos? Retorna (resultado, itens|None)."""
    try:
        items = json.loads(payload)
    except json.JSONDecodeError as e:
        return CheckResult("bronze", "api_contract", serie_id, "error", False, 1, f"JSON invalido: {e}"), None
    if not isinstance(items, list):
        return CheckResult("bronze", "api_contract", serie_id, "error", False, 1,
                           f"esperava lista, veio {type(items).__name__}: {str(items)[:120]}"), None
    bad = [i for i in items if not isinstance(i, dict) or set(i) != EXPECTED_KEYS]
    if bad:
        found = sorted(set(bad[0])) if isinstance(bad[0], dict) else type(bad[0]).__name__
        return CheckResult("bronze", "api_contract", serie_id, "error", False, len(bad),
                           f"chaves recebidas {found}, esperado {sorted(EXPECTED_KEYS)}"), None
    return CheckResult("bronze", "api_contract", serie_id, "error", True), items


def _bucket(check) -> str:
    c = str(check)
    if "nullable" in c:
        return "not_null"
    if "uniqueness" in c:
        return "unique_key"
    return "schema_contract"


def validate_batch(serie_id: str, df: pd.DataFrame, cfg: dict):
    """Silver (antes de gravar): tipos, nulos, chave unica e faixa plausivel."""
    counts = {"schema_contract": 0, "not_null": 0, "unique_key": 0}
    try:
        SILVER_SCHEMA.validate(df, lazy=True)
    except pa.errors.SchemaErrors as e:
        for _, row in e.failure_cases.iterrows():
            counts[_bucket(row["check"])] += 1
    results = [
        CheckResult("silver", name, serie_id, "error", n == 0, n,
                    "" if n == 0 else {"not_null": "valores/datas nulos ou ilegiveis",
                                       "unique_key": "chave (serie_id, data) repetida",
                                       "schema_contract": "tipo ou coluna fora do contrato"}[name])
        for name, n in counts.items()
    ]
    lo, hi = cfg["min"], cfg["max"]
    out = int(((df["valor"] < lo) | (df["valor"] > hi)).sum())
    results.append(CheckResult("silver", "range", serie_id, "error", out == 0, out,
                               "" if out == 0 else f"valores fora de [{lo}, {hi}]; max={df['valor'].max()}"))
    return results


def check_silver_table(con):
    dup = con.execute(
        "select coalesce(sum(n-1),0) from (select count(*) n from silver.series_long group by serie_id, data having count(*)>1)"
    ).fetchone()[0]
    nul = con.execute("select count(*) from silver.series_long where valor is null or data is null").fetchone()[0]
    return [
        CheckResult("silver", "table_unique_key", "series_long", "error", dup == 0, int(dup), "chave duplicada na tabela"),
        CheckResult("silver", "table_not_null", "series_long", "error", nul == 0, int(nul), "nulos na tabela"),
    ]


def check_freshness(con, series_cfg: dict, series_used, today: date | None = None):
    """O dado mais recente de cada serie usada na Gold nao pode estar velho demais."""
    today = today or date.today()
    results = []
    for s in series_used:
        mx = con.execute("select max(data) from silver.series_long where serie_id=?", [s]).fetchone()[0]
        limit = series_cfg[s]["max_age_days"]
        if mx is None:
            results.append(CheckResult("silver", "freshness", s, "error", False, 0, "serie sem nenhum dado"))
            continue
        age = (today - mx).days
        results.append(CheckResult("silver", "freshness", s, "error", age <= limit, 0 if age <= limit else 1,
                                   f"ultimo dado {mx} ({age} dias; limite {limit})"))
    return results
