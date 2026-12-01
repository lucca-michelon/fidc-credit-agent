"""Turn raw CVM tables into the indicators a credit committee looks at."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import pandas as pd

SEGMENTS = {
    "TAB_II_A_VL_INDUST": "Industrial",
    "TAB_II_B_VL_IMOBIL": "Imobiliário",
    "TAB_II_C1_VL_COMERC": "Comercial",
    "TAB_II_C2_VL_VAREJO": "Varejo",
    "TAB_II_C3_VL_ARREND": "Arrendamento mercantil",
    "TAB_II_D1_VL_SERV": "Serviços",
    "TAB_II_D2_VL_SERV_PUBLICO": "Serviços públicos",
    "TAB_II_D3_VL_SERV_EDUC": "Educação",
    "TAB_II_D4_VL_ENTRET": "Entretenimento",
    "TAB_II_E_VL_AGRONEG": "Agronegócio",
    "TAB_II_F1_VL_CRED_PESSOA": "Crédito pessoal",
    "TAB_II_F2_VL_CRED_PESSOA_CONSIG": "Consignado",
    "TAB_II_F3_VL_CRED_CORP": "Crédito corporativo",
    "TAB_II_F4_VL_MIDMARKET": "Middle market",
    "TAB_II_F5_VL_VEICULO": "Veículos",
    "TAB_II_F6_VL_IMOBIL_EMPRESA": "Imobiliário empresarial",
    "TAB_II_F7_VL_IMOBIL_RESID": "Imobiliário residencial",
    "TAB_II_F8_VL_OUTRO": "Financeiro (outros)",
    "TAB_II_G_VL_CREDITO": "Cartão de crédito",
    "TAB_II_H1_VL_PESSOA": "Factoring PF",
    "TAB_II_H2_VL_CORP": "Factoring PJ",
    "TAB_II_I1_VL_PRECAT": "Precatórios",
    "TAB_II_I2_VL_TRIBUT": "Créditos tributários",
    "TAB_II_I3_VL_ROYALTIES": "Royalties",
    "TAB_II_I4_VL_OUTRO": "Setor público (outros)",
    "TAB_II_J_VL_JUDICIAL": "Ações judiciais",
    "TAB_II_K_VL_MARCA": "Propriedade intelectual",
}

OVER_90 = [f"B{i}" for i in range(4, 11)]  # buckets above 90 days past due


def short_name(name: str) -> str:
    """'X FUNDO DE INVESTIMENTO EM DIREITOS CREDITÓRIOS ... LIMITADA' -> 'X FIDC ...'."""
    n = re.sub(r"\s+", " ", name).strip()
    n = re.sub(r"FUNDO DE INVESTIMENTO EM DIREITOS CREDIT[OÓ]RIOS", "FIDC", n, flags=re.I)
    n = re.sub(r"[-–\s]*RESPONSABILIDADE (LIMITADA|ILIMITADA)|RESP LIMI\w*", "", n, flags=re.I)
    return n.strip(" -")


def tranche(label: str) -> str:
    """Map CVM class/series labels to Sênior / Mezanino / Subordinada."""
    s = unicodedata.normalize("NFKD", str(label)).encode("ascii", "ignore").decode().lower()
    if "mezan" in s:
        return "Mezanino"
    if "subord" in s:
        return "Subordinada"
    if "senior" in s:
        return "Sênior"
    return "Outra"


@dataclass
class FundMetrics:
    cnpj: str
    name: str
    admin: str
    ref_date: pd.Timestamp
    months: int
    pl: pd.Series                      # PL by month
    tranche_value: pd.DataFrame        # value by tranche and month
    subordination: pd.Series           # (mezz + sub) / total
    tranche_returns: pd.DataFrame      # monthly % by tranche (value-weighted)
    senior_gap: pd.Series              # real - expected, senior, by month
    delinquency: pd.DataFrame          # ratio, over-90 ratio by month
    provision_ratio: pd.Series
    retained_risk_share: float         # receivables where the seller keeps the risk
    cedentes: list[tuple[str, float]]
    segments: list[tuple[str, float]]
    repurchase_12m: float              # repurchases + substitutions / avg portfolio
    investors: int
    latest: dict = field(default_factory=dict)


def _last(series: pd.Series, default=float("nan")):
    s = series.dropna()
    return s.iloc[-1] if len(s) else default


def compute(cnpj: str, t: dict[str, pd.DataFrame]) -> FundMetrics:
    iv, i = t["IV"], t["I"]
    pl = iv.set_index("DT_COMPTC")["TAB_IV_A_VL_PL"]
    ref = pl.index.max()

    # Capital structure
    x2 = t["X_2"].copy()
    if not x2.empty:
        x2["tranche"] = x2["TAB_X_CLASSE_SERIE"].map(tranche)
        x2["value"] = x2["TAB_X_QT_COTA"] * x2["TAB_X_VL_COTA"]
        tv = x2.pivot_table(index="DT_COMPTC", columns="tranche", values="value", aggfunc="sum").fillna(0)
    else:
        tv = pd.DataFrame(index=pl.index)
    for col in ["Sênior", "Mezanino", "Subordinada"]:
        if col not in tv:
            tv[col] = 0.0
    total = tv.sum(axis=1).replace(0, float("nan"))
    subordination = (tv["Mezanino"] + tv["Subordinada"]) / total

    # Returns by tranche, weighted by the value of each series
    x3 = t["X_3"].copy()
    if not x3.empty and not x2.empty:
        x3["tranche"] = x3["TAB_X_CLASSE_SERIE"].map(tranche)
        x3 = x3.merge(x2[["DT_COMPTC", "TAB_X_CLASSE_SERIE", "value"]], on=["DT_COMPTC", "TAB_X_CLASSE_SERIE"], how="left")
        x3["value"] = x3["value"].fillna(1.0)
        x3["w"] = x3["TAB_X_VL_RENTAB_MES"] * x3["value"]
        g = x3.groupby(["DT_COMPTC", "tranche"])
        rets = (g["w"].sum() / g["value"].sum()).unstack()
    else:
        rets = pd.DataFrame()

    # Senior: realized vs expected performance
    x6 = t["X_6"].copy()
    if not x6.empty:
        x6 = x6[x6["TAB_X_CLASSE_SERIE"].map(tranche) == "Sênior"]
        gap = (x6["TAB_X_PR_DESEMP_REAL"] - x6["TAB_X_PR_DESEMP_ESPERADO"]).groupby(x6["DT_COMPTC"]).min()
    else:
        gap = pd.Series(dtype=float)

    # Portfolio health (tab V: seller transferred the risk; tab VI: seller kept it)
    def agg(prefix: str, letter: str, cols: list[str] | None = None) -> pd.Series:
        parts = []
        for tab in ["V", "VI"]:
            df = t[tab]
            if df.empty:
                continue
            if cols is None:
                c = [x for x in df.columns if x.startswith(f"TAB_{tab}_{letter}_VL_")]
            else:
                c = [x for x in df.columns if any(x.startswith(f"TAB_{tab}_{b}_") for b in cols)]
            parts.append(df.set_index("DT_COMPTC")[c].sum(axis=1))
        return sum(parts) if parts else pd.Series(dtype=float)

    to_mature = agg("", "A")
    overdue = agg("", "B")
    over90 = agg("", "B", OVER_90)
    book = (to_mature + overdue).replace(0, float("nan"))
    delinquency = pd.DataFrame({"inad": overdue / book, "inad_90": over90 / book})

    dc = (i["TAB_I2A_VL_DIRCRED_RISCO"].fillna(0) + i["TAB_I2B_VL_DIRCRED_SEM_RISCO"].fillna(0)).values
    prov = (i["TAB_I2A11_VL_REDUCAO_RECUP"].fillna(0) + i["TAB_I2B11_VL_REDUCAO_RECUP"].fillna(0)).values
    provision = pd.Series(prov / pd.Series(dc).replace(0, float("nan")).values, index=i["DT_COMPTC"])

    last_i = i.iloc[-1]
    dc_last = last_i["TAB_I2A_VL_DIRCRED_RISCO"] + last_i["TAB_I2B_VL_DIRCRED_SEM_RISCO"]
    retained = last_i["TAB_I2B_VL_DIRCRED_SEM_RISCO"] / dc_last if dc_last else float("nan")

    # Where the money comes from: sellers (cedentes) and segments
    ced = {}
    for grp in ["A", "B"]:
        for k in range(1, 10):
            doc = last_i.get(f"TAB_I2{grp}12_CPF_CNPJ_CEDENTE_{k}")
            pct = last_i.get(f"TAB_I2{grp}12_PR_CEDENTE_{k}")
            if isinstance(doc, str) and doc.strip() and pd.notna(pct):
                ced[doc] = max(ced.get(doc, 0.0), float(pct))
    cedentes = sorted(ced.items(), key=lambda x: -x[1])

    segs = []
    ii = t["II"]
    if not ii.empty:
        row = ii.iloc[-1]
        tot = row.get("TAB_II_VL_CARTEIRA") or sum(row.get(c, 0) or 0 for c in SEGMENTS)
        for col, label in SEGMENTS.items():
            v = row.get(col)
            if pd.notna(v) and tot and v / tot >= 0.001:
                segs.append((label, v / tot))
        segs.sort(key=lambda x: -x[1])

    # Repurchases and substitutions by the seller (can hide delinquency)
    vii = t["VII"]
    rep = float("nan")
    if not vii.empty:
        last12 = vii[vii["DT_COMPTC"] > ref - pd.DateOffset(months=12)]
        moved = last12["TAB_VII_D_2_VL_RECOMPRA"].fillna(0).sum() + last12["TAB_VII_C_2_VL_SUBST"].fillna(0).sum()
        avg_book = book.loc[book.index > ref - pd.DateOffset(months=12)].mean()
        rep = moved / avg_book if avg_book else float("nan")

    x1 = t["X_1"]
    investors = int(x1[x1["DT_COMPTC"] == x1["DT_COMPTC"].max()]["TAB_X_NR_COTST"].sum()) if not x1.empty else 0

    m = FundMetrics(
        cnpj=cnpj,
        name=short_name(str(last_i["DENOM_SOCIAL"])),
        admin=str(last_i.get("ADMIN", "") or "").strip(),
        ref_date=ref,
        months=len(pl),
        pl=pl,
        tranche_value=tv,
        subordination=subordination,
        tranche_returns=rets,
        senior_gap=gap,
        delinquency=delinquency,
        provision_ratio=provision,
        retained_risk_share=retained,
        cedentes=cedentes,
        segments=segs,
        repurchase_12m=rep,
        investors=investors,
    )
    m.latest = summary(m)
    return m


def _compound(r: pd.Series) -> float:
    r = r.dropna()
    return float(((1 + r / 100).prod() - 1) * 100) if len(r) else float("nan")


def summary(m: FundMetrics) -> dict:
    ref = m.ref_date
    last12 = lambda s: s[s.index > ref - pd.DateOffset(months=12)] if len(s) else s
    pl_12 = m.pl[m.pl.index <= ref - pd.DateOffset(months=12)]
    out = {
        "pl": float(m.pl.iloc[-1]),
        "pl_growth_12m": float(m.pl.iloc[-1] / pl_12.iloc[-1] - 1) if len(pl_12) else float("nan"),
        "subordination": float(_last(m.subordination)),
        "subordination_min_12m": float(last12(m.subordination).min()) if len(m.subordination) else float("nan"),
        "inad": float(_last(m.delinquency["inad"])),
        "inad_90": float(_last(m.delinquency["inad_90"])),
        "inad_max_12m": float(last12(m.delinquency["inad"]).max()) if len(m.delinquency) else float("nan"),
        "provision": float(_last(m.provision_ratio)),
        "retained_risk_share": float(m.retained_risk_share),
        "top_cedente": m.cedentes[0][1] / 100 if m.cedentes else float("nan"),
        "top_segment": m.segments[0] if m.segments else ("n/d", float("nan")),
        "repurchase_12m": float(m.repurchase_12m),
        "investors": m.investors,
        "senior_misses_12m": int((last12(m.senior_gap) < -0.01).sum()),
        "senior_months_reported": int(len(last12(m.senior_gap))),
    }
    for tr in ["Sênior", "Mezanino", "Subordinada"]:
        if tr in m.tranche_returns:
            r = last12(m.tranche_returns[tr])
            out[f"ret_12m_{tr}"] = _compound(r)
            out[f"neg_months_12m_{tr}"] = int((r < 0).sum())
    return out
