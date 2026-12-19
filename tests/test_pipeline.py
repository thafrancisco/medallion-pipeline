import duckdb
import pytest
import yaml

from medallion import config, run
from medallion.ops import DataQualityError

BASE_COLUMNS = [
    {"name": "selic", "serie": "selic", "agg": "last"},
    {"name": "ipca", "serie": "ipca", "agg": "last"},
    {"name": "dolar_medio", "serie": "dolar", "agg": "avg"},
]


def write_gold(path, columns, table="painel_macro"):
    path.write_text(yaml.safe_dump({"gold_table": table, "grain": "mensal", "columns": columns}))
    return path


@pytest.fixture
def env(tmp_path):
    # Os testes usam a PROPRIA config da Gold: mudar config/gold_painel.yaml nao quebra os testes.
    return dict(
        db_path=tmp_path / "w.duckdb",
        export_dir=tmp_path / "exp",
        generated_dir=tmp_path / "gen",
        gold_config=write_gold(tmp_path / "base_gold.yaml", BASE_COLUMNS),
    )


def q(env, sql):
    con = duckdb.connect(str(env["db_path"]), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def cols(env, table="painel_macro"):
    return [r[0] for r in q(env, f"select column_name from information_schema.columns where table_name='{table}' order by ordinal_position")]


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
    new = write_gold(tmp_path / "new_gold.yaml", [
        {"name": "ipca", "serie": "ipca", "agg": "last"},
        {"name": "igpm", "serie": "igpm", "agg": "last"},
        {"name": "dolar_max", "serie": "dolar", "agg": "max"},
    ])
    run.run_pipeline(gold_only=True, **{**env, "gold_config": new})
    assert cols(env) == ["periodo", "ipca", "igpm", "dolar_max"]


def test_unknown_serie_is_blocked_and_old_gold_survives(env, tmp_path):
    run.run_pipeline(source="fixture", **env)
    bad = write_gold(tmp_path / "bad_gold.yaml", [{"name": "x", "serie": "nao_existe", "agg": "last"}])
    with pytest.raises(DataQualityError):
        run.run_pipeline(gold_only=True, **{**env, "gold_config": bad})
    assert cols(env) == ["periodo", "selic", "ipca", "dolar_medio"]


def test_invalid_aggregation_is_blocked(env, tmp_path):
    run.run_pipeline(source="fixture", **env)
    bad = write_gold(tmp_path / "bad_gold.yaml", [{"name": "x", "serie": "selic", "agg": "mediana"}])
    with pytest.raises(DataQualityError):
        run.run_pipeline(gold_only=True, **{**env, "gold_config": bad})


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


def test_real_gold_config_is_valid():
    # Protege VOCE: se o config/gold_painel.yaml real tiver erro de indentacao ou serie inexistente, o CI avisa.
    from medallion import gold
    cfg = config.load_gold()
    available = config.load_sources()["series"].keys()
    assert all(r.passed for r in gold.validate_config(cfg, available))


def test_ops_tables_are_exported_even_when_run_fails(env):
    with pytest.raises(DataQualityError):
        run.run_pipeline(source="fixture", simulate="drift", **env)
    runs = (env["export_dir"] / "ops_pipeline_runs.csv").read_text()
    dq = (env["export_dir"] / "ops_dq_results.csv").read_text()
    assert "failed" in runs
    assert "api_contract" in dq and "false" in dq
