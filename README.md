# Pipeline Medallion com Gold configurável (BCB + DuckDB + Power BI)

![pipeline](https://github.com/thafrancisco/medallion-pipeline/actions/workflows/pipeline.yml/badge.svg)

Pipeline de engenharia analítica que coleta séries macroeconômicas da **API pública do Banco Central (SGS)**,
organiza em **Bronze → Silver → Gold** e só entrega o número ao Power BI **depois de passar por testes de qualidade**.

**O diferencial:** a Gold não é fixa. As colunas são declaradas em [`config/gold_painel.yaml`](config/gold_painel.yaml).
Quer outra coluna amanhã? Edite o YAML e rode um comando. Nenhuma linha de código muda.

**Stack:** Python · DuckDB · SQL · Jinja2 · pandera · pytest · GitHub Actions · Power BI (PBIP/TMDL)

## Painel no Power BI

O painel lê **somente a Gold e o histórico de qualidade** publicados pelo pipeline no repositório. Sem planilha manual, sem copiar e colar.

### Panorama macro
![Panorama macro](docs/powerbi_panorama.png)

### Qualidade dos dados
![Qualidade dos dados](docs/powerbi_qualidade.png)

Projeto versionado em [`powerbi/`](powerbi/) (`painel_macro.pbip`), com modelo semântico em TMDL. Para abrir: Power BI Desktop → abrir o `.pbip` → **Atualizar**.

### Modelo semântico

| Tabela | Origem | Papel |
|---|---|---|
| `Gold` | `data/exports/painel_macro.csv` | Indicadores por período (colunas dinâmicas, vindas do YAML) |
| `Execucoes` | `data/exports/ops_pipeline_runs.csv` | Histórico das execuções do pipeline |
| `Testes` | `data/exports/ops_dq_results.csv` | Resultado de cada teste de qualidade (relacionada a `Execucoes` por `run_id`) |
| `_Medidas` | (tabela só de medidas) | Todas as medidas DAX, organizadas em pastas |

### Medidas (tabela `_Medidas`, organizadas em pastas)

| Pasta | Medida | O que mostra |
|---|---|---|
| 1 Panorama macro \ Indicadores | `Selic Atual` | Último valor disponível da Selic meta |
| | `Dólar Atual` | Último dólar médio mensal |
| | `IPCA 12m` | Inflação acumulada nos últimos 12 meses (composta) |
| 1 Panorama macro \ Juros | `Juro Real` | `(1 + Selic) / (1 + IPCA 12m) - 1` |
| 2 Qualidade dos dados \ Última execução | `Último Run` | Identificador da execução mais recente |
| | `Status Última Execução` | `success` ou `failed` |
| | `Testes Última Execução` | Quantidade de testes rodados |
| | `Falhas Última Execução` | Quantidade de testes reprovados |
| | `Aprovação Última Execução` | Percentual de testes aprovados |
| 2 Qualidade dos dados \ Histórico | `Execuções com Falha` | Total de execuções que falharam |
| | `Testes no Histórico` | Total de testes registrados |

## Arquitetura e linhagem de dados

```mermaid
flowchart LR
  A["API BCB SGS"] -->|"JSON cru + run_id, URL, horário"| B[("BRONZE<br/>bronze.sgs_raw")]
  B -->|"contrato + tipagem + dedup"| C[("SILVER<br/>silver.series_long<br/>data, serie_id, valor")]
  Y[/"config/gold_painel.yaml"/] --> G{"Gerador<br/>Jinja2 gera o SQL"}
  C --> G
  G --> D[("GOLD<br/>gold.painel_macro")]
  D --> E["CSV / Parquet"] --> P["Power BI"]
  B -.-> Q{"Testes de<br/>qualidade"}
  C -.-> Q
  D -.-> Q
  Q -->|"resultado"| O[("ops.dq_results<br/>ops.pipeline_runs")]
  O --> P
  Q -->|"falha"| L["Alerta Slack / Discord / Telegram"]
```

| Camada | O que faz | Por que assim |
|---|---|---|
| **Bronze** | Guarda o JSON exatamente como veio, com `run_id`, URL e horário | Permite auditar e reprocessar sem chamar a API de novo |
| **Silver** | Valida, tipa e grava em formato **longo** `(data, serie_id, valor)` | Série nova = linhas novas, sem mudar o schema |
| **Gold** | Pivot gerado a partir do YAML (`agg`: last, first, avg, sum, min, max; `grain`: diário a anual) | Colunas mudam por configuração |

## Testes de qualidade (rodam entre as camadas)

| Teste | Onde | Se falhar |
|---|---|---|
| Contrato da API (chaves esperadas `data`, `valor`) | Bronze → Silver | Bloqueia |
| Schema/tipos (pandera) | Silver | Bloqueia |
| Nulos | Silver | Bloqueia |
| Chave única `(serie_id, data)` | Silver | Bloqueia |
| Faixa plausível (ex.: Selic entre 0 e 50) | Silver | Bloqueia |
| Frescor (dado mais recente não pode estar velho demais) | Silver | Bloqueia |
| YAML válido e séries existentes | Gold | Bloqueia; **a Gold anterior permanece intacta** |
| Gold tem linhas e colunas não vazias | Gold | Bloqueia |

Cada teste fica registrado em `ops.dq_results`, cada execução em `ops.pipeline_runs` (ambas exportadas para o painel), e falhas disparam alerta por webhook.
Dado ruim **nunca chega na Silver**: o cru fica na Bronze para investigação.

## Demonstração

### Gold gerada a partir do YAML
![Gold com a coluna igpm ativada](docs/peek.png)

> Os valores vazios (`NULL`) de IPCA e IGP-M no mês corrente são esperados: o IBGE e a FGV ainda não divulgaram o dado daquele mês.

### Pipeline barrando uma mudança de formato da API
![Teste de contrato bloqueando o pipeline](docs/drift.png)

Outras falhas simuladas: `--simulate duplicates | outlier | nulls`.

## Como rodar

Pré-requisito: Python 3.12 ou mais novo.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest                                   # 12 testes devem passar
python -m medallion.run --source http    # roda com a API real do BCB
python -m medallion.peek                 # mostra execuções, testes e a Gold
```

Sem internet? Use `--source fixture` (dados **sintéticos**, só para testar).
Os resultados ficam em `data/exports/` (`painel_macro.csv`, `.parquet`, `ops_pipeline_runs.csv`, `ops_dq_results.csv`).

## Mudando a Gold (a parte variável)

1. Abra `config/gold_painel.yaml` e adicione uma coluna:
   ```yaml
   - name: igpm
     serie: igpm      # precisa existir em config/sources.yaml
     agg: last
   ```
2. Rode `python -m medallion.run --gold-only` (recria a Gold a partir da Silver, sem chamar a API).
3. O SQL gerado fica em [`generated/gold_painel_macro.sql`](generated/gold_painel_macro.sql).

Para uma série **nova** (que não está no catálogo): ache o código no [SGS](https://www3.bcb.gov.br/sgspub/), adicione em `config/sources.yaml`
(`code`, `freq`, `min`, `max`, `max_age_days`), rode o pipeline completo e depois use-a no YAML da Gold.

## Execução automática (GitHub Actions)

[`.github/workflows/pipeline.yml`](.github/workflows/pipeline.yml) roda de segunda a sexta: testes → pipeline com a API real → commit da Gold e do histórico de qualidade em `data/exports/`
(o histórico é publicado mesmo quando o pipeline falha, para a falha aparecer no painel).
Alertas: crie os *secrets* `ALERT_WEBHOOK_URL` (Slack/Discord) e/ou `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`. São opcionais.

## Decisões técnicas

- **DuckDB**: banco em arquivo único, sem servidor, roda em qualquer máquina.
- **Idempotência**: a Silver faz upsert por `(serie_id, data)`; rodar duas vezes não duplica (coberto por teste).
- **Carga incremental**: depois da primeira carga, busca só desde o último dado menos `lookback_days` (pega revisões).
- **Janelas de 9 anos**: a API do BCB limita consultas de séries diárias a 10 anos.
- **Falha explícita > dado silenciosamente errado**: o pipeline prefere parar a publicar número duvidoso.
- **Painel desacoplado**: o Power BI lê apenas a Gold e os logs; nenhuma regra de negócio fica escondida no painel.

## Estrutura do repositório

```
config/        sources.yaml (catálogo) | gold_painel.yaml (colunas da Gold)
medallion/     bronze.py silver.py gold.py quality.py ops.py alerts.py run.py peek.py fixtures.py
sql/templates/ gold_pivot.sql.j2
tests/         test_pipeline.py
generated/     SQL gerado da Gold
data/exports/  CSV/Parquet consumidos pelo Power BI
powerbi/       painel_macro.pbip (modelo semântico em TMDL + relatório)
docs/          prints usados neste README
```

## Próximos passos

- Migrar as transformações para dbt (`dbt-duckdb`) mantendo os mesmos testes.
- Testes de contrato específicos por série e relatório de qualidade em HTML.
- Publicar o painel no Power BI Service com atualização agendada.

## Autor

**Thamirys Francisco** · [GitHub](https://github.com/thafrancisco)
