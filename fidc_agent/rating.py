"""Transparent scorecard that turns the indicators into an internal rating.

This is an illustrative model, not a rating agency methodology. Every point is
traceable to one indicator, so the committee can see why a fund scored low.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Factor:
    name: str
    value: str
    points: float
    max_points: float
    comment: str


@dataclass
class Rating:
    grade: str
    score: float
    factors: list[Factor]
    flags: list[str]


SCALE = [(85, "A+"), (75, "A"), (65, "B+"), (55, "B"), (45, "C"), (0, "D")]


def _pct(x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/d"
    return f"{x:.1%}".replace(".", ",")


def _band(x: float, bands: list[tuple[float, float]], default: float) -> float:
    if x is None or math.isnan(x):
        return default
    for limit, pts in bands:
        if x >= limit:
            return pts
    return bands[-1][1]


def rate(s: dict) -> Rating:
    f: list[Factor] = []

    sub = s["subordination"]
    pts = _band(sub, [(0.30, 30), (0.20, 24), (0.12, 16), (0.06, 8), (0, 0)], 10)
    f.append(Factor("Subordinação", _pct(sub), pts, 30,
                    "Colchão das cotas mezanino e subordinada que absorve perdas antes da sênior."))

    inad = s["inad"]
    pts = _band(-inad if not math.isnan(inad) else inad,
                [(-0.02, 25), (-0.05, 20), (-0.10, 12), (-0.20, 5), (-1, 0)], 12)
    f.append(Factor("Inadimplência da carteira", _pct(inad), pts, 25,
                    f"Créditos vencidos e não pagos sobre a carteira. Acima de 90 dias: {_pct(s['inad_90'])}."))

    n_rep = s["senior_months_reported"]
    misses = s["senior_misses_12m"]
    if n_rep == 0:
        pts, val = 8, "sem dados"
    else:
        pts = 15 if misses == 0 else 10 if misses <= 2 else 5 if misses <= 5 else 0
        val = f"{misses} de {n_rep} meses abaixo"
    f.append(Factor("Desempenho da sênior vs. meta", val, pts, 15,
                    "Meses em que a cota sênior rendeu menos que o benchmark prometido."))

    neg = s.get("neg_months_12m_Subordinada")
    if neg is None:
        pts, val = 5, "sem cota subordinada"
    else:
        pts = 10 if neg == 0 else 6 if neg == 1 else 3 if neg <= 3 else 0
        val = f"{neg} meses negativos"
    f.append(Factor("Saúde da cota subordinada", val, pts, 10,
                    "Rentabilidade negativa na subordinada indica perdas sendo absorvidas."))

    top = s["top_cedente"]
    pts = _band(-top if not math.isnan(top) else top, [(-0.20, 10), (-0.50, 6), (-0.80, 3), (-1.01, 1)], 6)
    f.append(Factor("Concentração no maior cedente", _pct(top), pts, 10,
                    "Quanto da carteira depende de um único originador."))

    pl = s["pl"]
    pts = 10 if pl >= 1e9 else 7 if pl >= 3e8 else 4 if pl >= 1e8 else 2
    f.append(Factor("Escala (PL)", "R$ " + f"{pl/1e6:,.0f}".replace(",", ".") + " MM", pts, 10,
                    "Fundos maiores tendem a ter carteira mais pulverizada e estrutura mais madura."))

    score = sum(x.points for x in f)
    grade = next(g for lim, g in SCALE if score >= lim)

    flags = []
    if not math.isnan(s["repurchase_12m"]) and s["repurchase_12m"] > 0.05:
        flags.append(f"Recompras e substituições somam {_pct(s['repurchase_12m'])} da carteira em 12 meses: "
                     "o cedente pode estar escondendo inadimplência.")
    if not math.isnan(s["retained_risk_share"]) and s["retained_risk_share"] > 0.5:
        flags.append(f"{_pct(s['retained_risk_share'])} da carteira foi cedida sem transferência substancial de risco "
                     "(o cedente responde pela inadimplência): o risco real é o do cedente, avalie o balanço dele.")
    if not math.isnan(s["pl_growth_12m"]) and s["pl_growth_12m"] < -0.30:
        flags.append(f"PL caiu {_pct(-s['pl_growth_12m'])} em 12 meses.")
    if not math.isnan(s["subordination_min_12m"]) and s["subordination_min_12m"] < min(0.15, sub - 0.03):
        flags.append(f"A subordinação chegou a {_pct(s['subordination_min_12m'])} nos últimos 12 meses.")
    if not math.isnan(s["inad_max_12m"]) and s["inad_max_12m"] > max(inad * 2, 0.05):
        flags.append(f"Pico de inadimplência de {_pct(s['inad_max_12m'])} nos últimos 12 meses.")
    seg, seg_share = s["top_segment"]
    if "outros" in seg.lower() and seg_share > 0.5:
        flags.append(f"{_pct(seg_share)} da carteira está classificada como '{seg}', um campo genérico: "
                     "confirme com o gestor qual é o lastro real.")
    sub_ret = s.get("ret_12m_Subordinada", float("nan"))
    if not math.isnan(sub_ret) and sub_ret > 100:
        flags.append(f"Subordinada rendeu {_pct(sub_ret / 100)} em 12 meses: cota residual pequena acumulando o excesso "
                     "de spread. Comum em fundo novo, mas o colchão real depende do valor em reais, não da rentabilidade.")
    if s["investors"] and s["investors"] <= 5:
        flags.append(f"Apenas {s['investors']} cotistas somando todas as séries: estrutura concentrada, "
                     "típica de fundo com poucos investidores institucionais ou do próprio cedente.")

    return Rating(grade, score, f, flags)
