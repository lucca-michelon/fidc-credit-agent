"""Credit opinion: written by Claude when an API key is set, by template otherwise.

The LLM only receives the computed indicators, never raw files, and is told to
use no number that is not in the input. The math stays in Python; the model
writes the opinion a committee member would read first.
"""

from __future__ import annotations

import json
import math
import os

import requests

from .rating import Rating

MODEL = os.getenv("FIDC_AGENT_MODEL", "claude-sonnet-5-5")

PROMPT = """Você é analista de crédito estruturado preparando um parecer para o comitê de crédito.
Escreva um parecer de 3 parágrafos curtos, em português, sobre o FIDC abaixo:
1. Estrutura e proteção da cota sênior (subordinação, rentabilidade das classes).
2. Qualidade da carteira e origem dos recursos (inadimplência, cedentes, segmentos, recompras).
3. Conclusão: principais riscos e o que pedir ao gestor antes de investir.

Regras: use apenas números presentes nos dados. Não invente informação.
Se um dado estiver ausente, diga que não foi reportado. Sem títulos, sem listas.

Dados:
{data}
"""


def _clean(x):
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def llm_opinion(name: str, summary: dict, rating: Rating) -> str | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    data = {
        "fundo": name,
        "indicadores": {k: _clean(v) for k, v in summary.items()},
        "score_interno": {"nota": rating.grade, "pontos": rating.score,
                          "fatores": [(f.name, f.value, f.points, f.max_points) for f in rating.factors]},
        "alertas": rating.flags,
    }
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 900,
              "messages": [{"role": "user", "content": PROMPT.format(data=json.dumps(data, ensure_ascii=False, indent=1))}]},
        timeout=90,
    )
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"]).strip()


def _pct(x) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "não reportado"
    return f"{x:.1%}".replace(".", ",")


def template_opinion(name: str, s: dict, rating: Rating) -> str:
    """Deterministic opinion used when no API key is available."""
    pl_mm = f"{s['pl']/1e6:,.0f}".replace(",", ".")
    ret = lambda tr: _pct(s[f"ret_12m_{tr}"] / 100) if f"ret_12m_{tr}" in s else None

    p1 = (f"O {name} tem PL de R$ {pl_mm} milhões e subordinação de {_pct(s['subordination'])}, "
          f"que é o colchão que protege a cota sênior.")
    if ret("Sênior"):
        p1 += f" Nos últimos 12 meses a sênior rendeu {ret('Sênior')}"
        p1 += f" e a subordinada {ret('Subordinada')}." if ret("Subordinada") else "."
    neg = s.get("neg_months_12m_Sênior", 0)
    if neg:
        p1 += f" A cota sênior teve {neg} meses de rentabilidade negativa, o que é incomum para a classe mais protegida."

    seg, seg_share = s["top_segment"]
    p2 = (f"A inadimplência da carteira está em {_pct(s['inad'])} ({_pct(s['inad_90'])} acima de 90 dias), "
          f"com pico de {_pct(s['inad_max_12m'])} em 12 meses. O principal segmento é {seg.lower()} ({_pct(seg_share)})")
    p2 += f" e o maior cedente responde por {_pct(s['top_cedente'])} da carteira." if not math.isnan(s["top_cedente"]) else "."
    if s["retained_risk_share"] > 0.5:
        p2 += (f" Como {_pct(s['retained_risk_share'])} dos créditos foram cedidos com coobrigação, "
               "a qualidade do fundo depende mais da saúde financeira do cedente do que da carteira em si.")

    weak = [f.name.lower() for f in sorted(rating.factors, key=lambda f: f.points / f.max_points)
            if f.points / f.max_points < 0.7][:2]
    p3 = f"Score interno {rating.grade} ({rating.score:g}/100). "
    p3 += ("Pontos de atenção: " + " e ".join(weak) + ". ") if weak else "Nenhum fator ficou abaixo de 70% da pontuação. "
    p3 += ("Antes de investir, peça ao gestor explicações sobre os alertas abaixo."
           if rating.flags else "Os dados públicos não dispararam alertas.")
    return "\n\n".join([p1, p2, p3])
