-- GERADO AUTOMATICAMENTE a partir de gold_painel.yaml. Nao edite a mao.
create or replace table gold.painel_macro as
select
    cast(date_trunc('month', data) as date) as periodo
    , arg_max(valor, data) filter (where serie_id = 'selic') as selic
    , arg_max(valor, data) filter (where serie_id = 'ipca') as ipca
    , avg(valor) filter (where serie_id = 'dolar') as dolar_medio
    , arg_max(valor, data) filter (where serie_id = 'igpm') as igpm
from silver.series_long
where serie_id in ('dolar', 'igpm', 'ipca', 'selic')
group by 1
order by 1