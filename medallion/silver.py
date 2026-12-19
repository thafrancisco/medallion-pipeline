"""SILVER: limpa, tipa, valida e grava em formato LONGO (data, serie_id, valor).
Serie nova = linhas novas, sem mudar o schema."""
import logging

import pandas as pd

from . import quality
from .ops import raise_on_errors

log = logging.getLogger("medallion")


def _parse(serie_id, items) -> pd.DataFrame:
    df = pd.DataFrame(items, columns=["data", "valor"])
    return pd.DataFrame({
        "data": pd.to_datetime(df["data"], format="%d/%m/%Y", errors="coerce"),
        "serie_id": serie_id,
        "valor": pd.to_numeric(df["valor"], errors="coerce").astype("float64"),
    })


def transform(con, run_id, sources_cfg, rl) -> int:
    rows = con.execute(
        "select serie_id, payload from bronze.sgs_raw where run_id=? order by ingested_at", [run_id]
    ).fetchall()
    results, frames = [], []
    for serie_id, payload in rows:
        res, items = quality.check_contract(serie_id, payload)
        results.append(res)
        if items is None or not items:
            continue
        df = _parse(serie_id, items)
        results += quality.validate_batch(serie_id, df, sources_cfg["series"][serie_id])
        frames.append(df)
    rl.record(results)
    raise_on_errors(results)  # nada e gravado na Silver se algo falhou

    if not frames:
        log.info("silver: nenhum dado novo")
        return 0
    batch = pd.concat(frames).drop_duplicates(["serie_id", "data"], keep="last")
    con.register("batch_df", batch)
    con.execute("begin")
    con.execute("delete from silver.series_long s using batch_df b where s.serie_id=b.serie_id and s.data=cast(b.data as date)")
    con.execute("insert into silver.series_long select cast(data as date), serie_id, valor, ?, current_timestamp from batch_df", [run_id])
    con.execute("commit")
    con.unregister("batch_df")

    table_results = quality.check_silver_table(con)
    rl.record(table_results)
    raise_on_errors(table_results)
    log.info("silver: %d linhas upsert", len(batch))
    return len(batch)
