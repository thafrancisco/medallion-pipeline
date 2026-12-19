"""GOLD: gerada a partir de config/gold_painel.yaml (YAML -> Jinja2 -> SQL -> DuckDB)."""
import logging
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from . import config
from .ops import CheckResult, raise_on_errors

log = logging.getLogger("medallion")

AGGS = {
    "last": "arg_max(valor, data)", "first": "arg_min(valor, data)",
    "avg": "avg(valor)", "sum": "sum(valor)", "min": "min(valor)", "max": "max(valor)",
}
GRAINS = {"diario": "day", "semanal": "week", "mensal": "month", "trimestral": "quarter", "anual": "year"}
NAME_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def validate_config(cfg: dict, available_series) -> list[CheckResult]:
    errs = []
    if not NAME_RE.match(str(cfg.get("gold_table", ""))):
        errs.append("gold_table invalido")
    if cfg.get("grain") not in GRAINS:
        errs.append(f"grain deve ser um de {sorted(GRAINS)}")
    cols = cfg.get("columns") or []
    if not cols:
        errs.append("nenhuma coluna declarada")
    names = [c.get("name") for c in cols]
    if len(set(names)) != len(names):
        errs.append("nomes de coluna repetidos")
    for c in cols:
        if not NAME_RE.match(str(c.get("name", ""))):
            errs.append(f"nome de coluna invalido: {c.get('name')!r}")
        if c.get("agg") not in AGGS:
            errs.append(f"coluna {c.get('name')}: agg {c.get('agg')!r} invalido (use {sorted(AGGS)})")
        if c.get("serie") not in set(available_series):
            errs.append(f"coluna {c.get('name')}: serie {c.get('serie')!r} nao existe na Silver")
    ok = not errs
    return [CheckResult("gold", "config_valid", cfg.get("gold_table", "?"), "error", ok, len(errs), "; ".join(errs))]


def render_sql(cfg: dict, config_name: str = "gold_painel.yaml") -> str:
    env = Environment(loader=FileSystemLoader(str(config.TEMPLATE_DIR)), undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    cols = [{**c, "agg_sql": AGGS[c["agg"]]} for c in cfg["columns"]]
    series = sorted({c["serie"] for c in cols})
    return env.get_template("gold_pivot.sql.j2").render(
        config_name=config_name, table=cfg["gold_table"], trunc=GRAINS[cfg["grain"]],
        columns=cols, series_sql=", ".join(f"'{s}'" for s in series),
    )


def check_built(con, cfg: dict) -> list[CheckResult]:
    t = cfg["gold_table"]
    n = con.execute(f"select count(*) from gold.{t}").fetchone()[0]
    have = {r[0] for r in con.execute(
        "select column_name from information_schema.columns where table_schema='gold' and table_name=?", [t]).fetchall()}
    results = [CheckResult("gold", "has_rows", t, "error", n > 0, 0 if n else 1, f"{n} linhas")]
    for c in cfg["columns"]:
        if c["name"] not in have:
            results.append(CheckResult("gold", "column_exists", c["name"], "error", False, 1, "coluna nao foi criada"))
            continue
        nn = con.execute(f"select count({c['name']}) from gold.{t}").fetchone()[0]
        results.append(CheckResult("gold", "column_not_empty", c["name"], "error", nn > 0, 0 if nn else 1, f"{nn} valores"))
    return results


def build(con, cfg: dict, generated_dir: Path, config_name: str = "gold_painel.yaml"):
    sql = render_sql(cfg, config_name)
    generated_dir.mkdir(parents=True, exist_ok=True)
    (generated_dir / f"gold_{cfg['gold_table']}.sql").write_text(sql, encoding="utf-8")
    con.execute(sql)
    results = check_built(con, cfg)
    return results
