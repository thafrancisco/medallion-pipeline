"""Mostra no terminal: ultimas execucoes, testes que falharam e a Gold. Util para prints do README."""
import duckdb

from . import config


def main():
    con = duckdb.connect(str(config.db_path()), read_only=True)
    print("\n== ops.pipeline_runs (ultimas 5) ==")
    print(con.sql("select run_id, status, source, left(message, 70) as message from ops.pipeline_runs order by started_at desc limit 5"))
    print("\n== ops.dq_results (resumo da ultima execucao) ==")
    print(con.sql("""select layer, check_name, count(*) as testes, sum((not passed)::int) as falhas
                     from ops.dq_results where run_id = (select run_id from ops.pipeline_runs order by started_at desc limit 1)
                     group by 1,2 order by 1,2"""))
    tables = [r[0] for r in con.execute("select table_name from information_schema.tables where table_schema='gold'").fetchall()]
    for t in tables:
        print(f"\n== gold.{t} (ultimas 6 linhas) ==")
        print(con.sql(f"select * from gold.{t} order by periodo desc limit 6"))


if __name__ == "__main__":
    main()
