import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
TEMPLATE_DIR = ROOT / "sql" / "templates"


def db_path() -> Path:
    return Path(os.getenv("MEDALLION_DB", ROOT / "data" / "warehouse.duckdb"))


def load_yaml(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_sources(path=None) -> dict:
    return load_yaml(path or CONFIG_DIR / "sources.yaml")


def load_gold(path=None) -> dict:
    return load_yaml(path or CONFIG_DIR / "gold_painel.yaml")
