from pathlib import Path

import duckdb

from . import config

DDL = """
create schema if not exists bronze;
create schema if not exists silver;
create schema if not exists gold;
create schema if not exists ops;

create table if not exists bronze.sgs_raw (
    run_id varchar, serie_id varchar, serie_code integer,
    source_url varchar, ingested_at timestamp, payload varchar
);

create table if not exists silver.series_long (
    data date, serie_id varchar, valor double,
    _run_id varchar, _loaded_at timestamp
);

create table if not exists ops.pipeline_runs (
    run_id varchar, started_at timestamp, finished_at timestamp,
    status varchar, source varchar, message varchar
);

create table if not exists ops.dq_results (
    run_id varchar, checked_at timestamp, layer varchar, check_name varchar,
    target varchar, severity varchar, passed boolean, failed_rows bigint, details varchar
);
"""


def connect(path=None) -> duckdb.DuckDBPyConnection:
    path = path or config.db_path()
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(DDL)
    return con
