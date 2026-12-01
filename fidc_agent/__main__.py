"""CLI: python -m fidc_agent <CNPJ> [--months 24] [--out reports]"""

from __future__ import annotations

import argparse
import sys

from .cvm import CVMSource, FixtureSource, load_fund, normalize_cnpj
from .metrics import compute
from .narrative import MODEL, llm_opinion, template_opinion
from .rating import rate
from .report import render


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Credit report for a FIDC from public CVM data.")
    p.add_argument("cnpj", help="CNPJ of the fund (any format)")
    p.add_argument("--months", type=int, default=24, help="history window (default: 24)")
    p.add_argument("--end", help="last month YYYYMM (default: latest published)")
    p.add_argument("--out", default="reports", help="output folder")
    p.add_argument("--offline", metavar="JSON", help="read a saved extract instead of downloading from CVM")
    p.add_argument("--no-llm", action="store_true", help="skip the Claude opinion even if a key is set")
    a = p.parse_args(argv)

    source = FixtureSource(a.offline) if a.offline else CVMSource()
    cnpj = normalize_cnpj(a.cnpj)
    print(f"Fetching CVM reports for {cnpj}...")
    tables = load_fund(source, cnpj, a.months, a.end)
    m = compute(cnpj, tables)
    r = rate(m.latest)

    opinion, src = None, "template (sem chave de API)"
    if not a.no_llm:
        try:
            opinion = llm_opinion(m.name, m.latest, r)
            if opinion:
                src = f"Claude ({MODEL}) a partir dos indicadores calculados"
        except Exception as e:  # report still useful without the LLM
            print(f"LLM unavailable ({e}); using template opinion.", file=sys.stderr)
    opinion = opinion or template_opinion(m.name, m.latest, r)

    path = render(m, r, opinion, src, a.out)
    print(f"{m.name}\nScore: {r.grade} ({r.score:g}/100)\nReport: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
