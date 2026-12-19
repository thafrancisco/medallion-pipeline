"""Orquestrador: Bronze -> Silver -> Gold, com testes, log e alerta.
Uso:  python -m medallion.run [--source http|fixture] [--gold-only] [--simulate drift|duplicates|outlier|nulls]"""
import argparse
import logging
import sys
from pathlib import Path

from . import alerts, bronze, config, db, gold, ops, quality, silver
from .ops import DataQualityError, RunLogger, raise_on_errors

log = logging.getLogger("medallion")


def export_ops(con, export_dir: Path, last_runs: int = 30) -> None:
    """Exporta o historico de execucoes e de testes para alimentar a pagina 'Qualidade dos dados' do Power BI."""
    export_dir.mkdir(parents=True, exist_ok=True)
    runs = "(select run_id from ops.pipeline_runs order by started_at desc limit %d)" % last_runs
    con.execute(f"copy (select * from ops.pipeline_runs where run_id in {runs} order by started_at desc) "
                f"to '{(export_dir / 'ops_pipeline_runs.csv').as_posix()}' (header, delimiter ',')")
    con.execute(f"copy (select * from ops.dq_results where run_id in {runs} order by checked_at desc) "
                f"to '{(export_dir / 'ops_dq_results.csv').as_posix()}' (header, delimiter ',')")


def run_pipeline(source="http", simulate=None, gold_only=False, db_path=None,
                 sources_config=None, gold_config=None, export_dir=None, generated_dir=None) -> str:
    export_dir = Path(export_dir or config.ROOT / "data" / "exports")
    generated_dir = Path(generated_dir or config.ROOT / "generated")
    sources = config.load_sources(sources_config)
    gold_cfg = config.load_gold(gold_config)
    gold_name = Path(gold_config).name if gold_config else "gold_painel.yaml"

    con = db.connect(db_path)
    run_id = ops.new_run_id()
    rl = RunLogger(con, run_id, "silver existente" if gold_only else source)
    rl.start()
    try:
        if not gold_only:
            n = bronze.ingest(con, run_id, sources, source, simulate)
            log.info("bronze: %d payloads gravados", n)
            silver.transform(con, run_id, sources, rl)

        available = [r[0] for r in con.execute("select distinct serie_id from silver.series_long").fetchall()]
        res = gold.validate_config(gold_cfg, available)
        rl.record(res)
        raise_on_errors(res)

        used = sorted({c["serie"] for c in gold_cfg["columns"]})
        fresh = quality.check_freshness(con, sources["series"], used)
        rl.record(fresh)
        raise_on_errors(fresh)

        res = gold.build(con, gold_cfg, generated_dir, gold_name)
        rl.record(res)
        raise_on_errors(res)

        t = gold_cfg["gold_table"]
        export_dir.mkdir(parents=True, exist_ok=True)
        con.execute(f"copy gold.{t} to '{(export_dir / (t + '.csv')).as_posix()}' (header, delimiter ',')")
        con.execute(f"copy gold.{t} to '{(export_dir / (t + '.parquet')).as_posix()}' (format parquet)")
        rows = con.execute(f"select count(*) from gold.{t}").fetchone()[0]
        rl.finish("success", f"gold.{t}: {rows} linhas")
        return run_id
    except Exception as e:
        rl.finish("failed", str(e))
        raise
    finally:
        try:
            export_ops(con, export_dir)  # exporta mesmo quando a execucao falha: a falha aparece no painel
        except Exception as e:  # noqa: BLE001
            log.warning("nao consegui exportar tabelas ops: %s", e)
        con.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["http", "fixture"], default="http",
                   help="http = API real do BCB | fixture = dados sinteticos offline")
    p.add_argument("--simulate", choices=["drift", "duplicates", "outlier", "nulls"],
                   help="(so com --source fixture) injeta uma falha para mostrar os testes funcionando")
    p.add_argument("--gold-only", action="store_true", help="so recria a Gold a partir da Silver (use apos mudar o YAML)")
    a = p.parse_args(argv)
    if a.simulate and a.source != "fixture":
        p.error("--simulate exige --source fixture")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    try:
        run_pipeline(a.source, a.simulate, a.gold_only)
        return 0
    except DataQualityError as e:
        log.error("PIPELINE BLOQUEADO PELOS TESTES DE QUALIDADE\n%s", e)
        alerts.send_alert(str(e))
    except Exception as e:  # noqa: BLE001
        log.exception("PIPELINE FALHOU")
        alerts.send_alert(f"{type(e).__name__}: {e}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
