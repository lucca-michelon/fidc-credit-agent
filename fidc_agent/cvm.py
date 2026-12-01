"""Load FIDC monthly reports (Informe Mensal) from CVM open data.

CVM publishes one zip per month for the current period and one zip per year
(with one CSV per month inside) for older periods. Both use the same file
names: inf_mensal_fidc_<table>_<YYYYMM>.csv, semicolon-separated, latin-1.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

BASE = "https://dados.cvm.gov.br/dados/FIDC/DOC/INF_MENSAL/DADOS"
TABLES = ["I", "II", "IV", "V", "VI", "VII", "X_1", "X_2", "X_3", "X_6"]


def normalize_cnpj(cnpj: str) -> str:
    """Return the CNPJ in the CVM format: 00.000.000/0000-00."""
    digits = re.sub(r"\D", "", cnpj)
    if len(digits) != 14:
        raise ValueError(f"Invalid CNPJ: {cnpj}")
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def month_range(end: str, n: int) -> list[str]:
    """Last n months ending at `end` (YYYYMM), oldest first."""
    y, m = int(end[:4]), int(end[4:])
    out = []
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


class CVMSource:
    """Downloads and caches CVM zips; returns one table filtered by CNPJ."""

    def __init__(self, cache_dir: str | Path = "data/cache"):
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self._zips: dict[str, zipfile.ZipFile] = {}

    def _zip_url(self, ym: str) -> str:
        monthly = f"{BASE}/inf_mensal_fidc_{ym}.zip"
        annual = f"{BASE}/HIST/inf_mensal_fidc_{ym[:4]}.zip"
        return annual if int(ym[:4]) <= 2024 else monthly

    def _open(self, url: str) -> zipfile.ZipFile | None:
        if url in self._zips:
            return self._zips[url]
        path = self.cache / url.rsplit("/", 1)[-1]
        if not path.exists():
            r = requests.get(url, timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            path.write_bytes(r.content)
        zf = zipfile.ZipFile(io.BytesIO(path.read_bytes()))
        self._zips[url] = zf
        return zf

    def latest_month(self, today: date | None = None) -> str:
        """Most recent month with a published report (CVM lags ~1-2 months)."""
        today = today or date.today()
        for ym in month_range(f"{today.year}{today.month:02d}", 6)[::-1]:
            url = self._zip_url(ym)
            if url.endswith(f"{ym}.zip"):
                if requests.head(url, timeout=30).status_code == 200:
                    return ym
        raise RuntimeError("No recent CVM report found")

    def table(self, tab: str, months: list[str], cnpj: str) -> pd.DataFrame:
        frames = []
        for ym in months:
            zf = self._open(self._zip_url(ym))
            name = f"inf_mensal_fidc_tab_{tab}_{ym}.csv"
            if zf is None or name not in zf.namelist():
                continue
            with zf.open(name) as fh:
                df = pd.read_csv(fh, sep=";", encoding="latin-1", dtype=str)
            frames.append(df)
        return _filter(frames, cnpj)


class FixtureSource:
    """Reads a JSON extract {table: csv_text}. Used by tests and --offline."""

    def __init__(self, path: str | Path):
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        self.tables = {tab: pd.read_csv(io.StringIO(csv), sep=";", dtype=str) for tab, csv in raw.items()}

    def latest_month(self, today=None) -> str:
        return self.tables["IV"]["DT_COMPTC"].max().replace("-", "")[:6]

    def table(self, tab: str, months: list[str], cnpj: str) -> pd.DataFrame:
        df = self.tables.get(tab)
        if df is None:
            return pd.DataFrame()
        df = df[df["DT_COMPTC"].str.replace("-", "").str[:6].isin(months)]
        return _filter([df], cnpj)


def _filter(frames: list[pd.DataFrame], cnpj: str) -> pd.DataFrame:
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    # Older files use CNPJ_FUNDO instead of CNPJ_FUNDO_CLASSE
    if "CNPJ_FUNDO_CLASSE" not in df.columns and "CNPJ_FUNDO" in df.columns:
        df = df.rename(columns={"CNPJ_FUNDO": "CNPJ_FUNDO_CLASSE"})
    df = df[df["CNPJ_FUNDO_CLASSE"] == cnpj].copy()
    df["DT_COMPTC"] = pd.to_datetime(df["DT_COMPTC"])
    # After CVM Resolution 175 some months carry both a "Fundo" and a "Classe"
    # row for the same fund. Keep one level per month, preferring "Classe".
    if "TP_FUNDO_CLASSE" in df.columns and not df.empty:
        df["_rank"] = (df["TP_FUNDO_CLASSE"] != "Classe").astype(int)
        best = df.groupby("DT_COMPTC")["_rank"].transform("min")
        df = df[df["_rank"] == best].drop(columns="_rank")
    for col in df.columns:
        if col.startswith("TAB_") and ("_VL_" in col or "_PR_" in col or "_QT_" in col or "_NR_" in col):
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.sort_values("DT_COMPTC").reset_index(drop=True)


def load_fund(source, cnpj: str, months: int = 24, end: str | None = None) -> dict[str, pd.DataFrame]:
    """All tables for one fund over the last `months` months."""
    cnpj = normalize_cnpj(cnpj)
    end = end or source.latest_month()
    window = month_range(end, months)
    data = {tab: source.table(tab, window, cnpj) for tab in TABLES}
    if data["IV"].empty:
        raise LookupError(f"No CVM reports found for {cnpj} between {window[0]} and {window[-1]}")
    return data
