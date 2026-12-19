import duckdb
import pytest
import yaml

from medallion import config, run
from medallion.ops import DataQualityError


@pytest.fixture
def env(tmp_path):
    return dict(db_path=tmp_path / "w.duckdb", export_dir=tmp_path / "exp", generated_dir=tmp_path / "gen")


def q(env, sql):
    con = duckdb.connect(str(env["db_path"]), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def cols(env, table="painel_macro"):
    return [r[0] for r in q(env, f"select column_name from information_schema.columns where table_name='{table}' order by ordinal_position")]


def write_gold(tmp_path, columns, table="painel_macro"):
    p = tmp_path / "gold.yaml"
    p.write_text(yaml.safe_dump({"gold_table": table, "grain": "mensal", "columns": columns}))
    return p


def test_happy_path(env):
    run.run_pipeline(source="fixture", **env)
    assert cols(env) == ["periodo", "selic", "ipca", "dolar_medio"]
    assert q(env, "select status from ops.pipeline_runs")[0][0] == "success"
    assert q(env, "select count(*) from ops.dq_results where not passed")[0][0] == 0


def test_idempotent(env):
    run.run_pipeline(source="fixture", **env)
    a = q(env, "select count(*) from silver.series_long")[0][0]
    g = q(env, "select count(*) from gold.painel_macro")[0][0]
    run.run_pipeline(source="fixture", **env)
    assert q(env, "select count(*) from silver.series_long")[0][0] == a
    assert q(env, "select count(*) from gold.painel_macro")[0][0] == g


def test_gold_follows_yaml_without_code_changes(env, tmp_path):
    run.run_pipeline(source="fixture", **env)
    new = write_gold(tmp_path, [
        {"name": "ipca", "serie": "ipca", "agg": "last"},
        {"name": "igpm", "serie": "igpm", "agg": "last"},
        {"name": "dolar_max", "serie": "dolar", "agg": "max"},
    ])
    run.run_pipeline(gold_only=True, gold_config=new, **env)
    assert cols(env) == ["periodo", "ipca", "igpm", "dolar_max"]


def test_unknown_serie_is_blocked_and_old_gold_survives(env, tmp_path):
    run.run_pipeline(source="fixture", **env)
    bad = write_gold(tmp_path, [{"name": "x", "serie": "nao_existe", "agg": "last"}])
    with pytest.raises(DataQualityError):
        run.run_pipeline(gold_only=True, gold_config=bad, **env)
    assert cols(env) == ["periodo", "selic", "ipca", "dolar_medio"]


def test_invalid_aggregation_is_blocked(env, tmp_path):
    run.run_pipeline(source="fixture", **env)
    bad = write_gold(tmp_path, [{"name": "x", "serie": "selic", "agg": "mediana"}])
    with pytest.raises(DataQualityError):
        run.run_pipeline(gold_only=True, gold_config=bad, **env)


@pytest.mark.parametrize("sim,check", [
    ("drift", "api_contract"), ("duplicates", "unique_key"),
    ("outlier", "range"), ("nulls", "not_null"),
])
def test_bad_data_never_reaches_silver(env, sim, check):
    with pytest.raises(DataQualityError):
        run.run_pipeline(source="fixture", simulate=sim, **env)
    assert q(env, "select count(*) from silver.series_long")[0][0] == 0
    assert q(env, "select status from ops.pipeline_runs")[0][0] == "failed"
    assert q(env, f"select count(*) from ops.dq_results where check_name='{check}' and not passed")[0][0] >= 1
    assert q(env, "select count(*) from bronze.sgs_raw")[0][0] > 0  # o cru fica guardado para auditoria


def test_catalog_has_required_fields():
    for s, c in config.load_sources()["series"].items():
        assert {"code", "freq", "min", "max", "max_age_days"} <= set(c), s
