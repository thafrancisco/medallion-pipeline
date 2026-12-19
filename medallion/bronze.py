"""BRONZE: guarda o JSON exatamente como a API devolveu, com metadados de rastreio."""
import logging
import time
from datetime import date, timedelta

import requests

from . import fixtures
from .ops import now

log = logging.getLogger("medallion")
BCB_FMT = "%d/%m/%Y"


class IngestionError(Exception):
    pass


def plan_windows(start: date, end: date, max_years: int = 9):
    """A API do BCB limita consultas de series diarias a ~10 anos: fatiamos em janelas."""
    windows, cur = [], start
    while cur <= end:
        nxt = min(date(cur.year + max_years, cur.month, 1) - timedelta(days=1), end)
        windows.append((cur, nxt))
        cur = nxt + timedelta(days=1)
    return windows


def _last_loaded(con, serie_id):
    return con.execute("select max(data) from silver.series_long where serie_id=?", [serie_id]).fetchone()[0]


def _fetch_http(url_tpl, code, start, end):
    url = url_tpl.format(code=code)
    params = {"formato": "json", "dataInicial": start.strftime(BCB_FMT), "dataFinal": end.strftime(BCB_FMT)}
    last_err = None
    for attempt in range(1, 4):
        try:
            r = requests.get(url, params=params, timeout=30, headers={"User-Agent": "medallion-portfolio/1.0"})
            if r.status_code == 200:
                return r.url, r.text
            last_err = f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:
            last_err = str(e)
        time.sleep(2 * attempt)
    raise IngestionError(f"serie {code}: falha na API apos 3 tentativas ({last_err})")


def ingest(con, run_id, sources_cfg, source="http", simulate=None) -> int:
    api, today = sources_cfg["api"], date.today()
    default_start = date.fromisoformat(api["start_date"])
    n = 0
    for serie_id, cfg in sources_cfg["series"].items():
        last = _last_loaded(con, serie_id)
        start = max(default_start, last - timedelta(days=api["lookback_days"])) if last else default_start
        for w_start, w_end in plan_windows(start, today):
            if source == "fixture":
                url = f"fixture://{serie_id}"
                payload = fixtures.fake_payload(serie_id, cfg, w_start, w_end, simulate)
            else:
                url, payload = _fetch_http(api["base_url"], cfg["code"], w_start, w_end)
            con.execute(
                "insert into bronze.sgs_raw values (?,?,?,?,?,?)",
                [run_id, serie_id, cfg["code"], url, now(), payload],
            )
            n += 1
        log.info("bronze: %s ok (a partir de %s)", serie_id, start)
    return n
