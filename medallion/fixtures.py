"""Fonte sintetica no mesmo formato da API do BCB, para rodar offline e simular falhas.
Os numeros NAO sao reais: servem so para testar o pipeline."""
import json
import random
from datetime import date, timedelta

SIM_TARGET = "dolar"  # serie que recebe a falha simulada


def _dates(freq, start, end):
    if freq == "D":
        d = start
        while d <= end:
            if d.weekday() < 5:
                yield d
            d += timedelta(days=1)
    else:
        last_month = (end.replace(day=1) - timedelta(days=1)).replace(day=1)  # mes anterior
        d = start.replace(day=1)
        while d <= last_month:
            if d >= start:
                yield d
            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def fake_payload(serie_id, cfg, start: date, end: date, simulate=None) -> str:
    rng = random.Random(cfg["code"])
    lo, hi = cfg["min"], cfg["max"]
    span = hi - lo
    v = lo + span * rng.uniform(0.3, 0.6)
    step = span * (0.004 if cfg["freq"] == "D" else 0.03)
    rows = []
    # a caminhada comeca em start_date da config (determinismo entre cargas incrementais)
    for d in _dates(cfg["freq"], date(2018, 1, 1), end):
        v = min(max(v + rng.gauss(0, step), lo + span * 0.05), hi - span * 0.05)
        if d >= start:
            rows.append({"data": d.strftime("%d/%m/%Y"), "valor": f"{v:.4f}"})

    if simulate and serie_id == SIM_TARGET and rows:
        if simulate == "drift":       # a API renomeou o campo "valor"
            rows = [{"data": r["data"], "value": r["valor"]} for r in rows]
        elif simulate == "duplicates":
            rows.append(dict(rows[-1]))
        elif simulate == "outlier":
            rows[-1]["valor"] = "9999.0"
        elif simulate == "nulls":
            rows[-1]["valor"] = ""
    return json.dumps(rows)
