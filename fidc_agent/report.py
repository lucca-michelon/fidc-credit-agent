"""Markdown credit report with charts."""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
matplotlib.rcParams["svg.fonttype"] = "none"
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mtick  # noqa: E402

from .metrics import FundMetrics  # noqa: E402
from .rating import Rating  # noqa: E402

COLORS = {"Sênior": "#2563eb", "Mezanino": "#f59e0b", "Subordinada": "#dc2626"}


def pct(x, digits=1):
    return "n/d" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{digits}%}".replace(".", ",")


def mm(x):
    return "n/d" if x is None or (isinstance(x, float) and math.isnan(x)) else "R$ " + f"{x/1e6:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".") + " MM"


def fmt_doc(d: str) -> str:
    d = "".join(c for c in d if c.isdigit())
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return d


def _style(ax, title):
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.25)


def charts(m: FundMetrics, out: Path, slug: str) -> list[str]:
    files = []

    fig, ax = plt.subplots(figsize=(8, 4.0))
    tv = m.tranche_value[[c for c in ["Sênior", "Mezanino", "Subordinada"] if m.tranche_value[c].sum() > 0]] / 1e6
    ax.stackplot(tv.index, *[tv[c] for c in tv.columns], labels=tv.columns,
                 colors=[COLORS[c] for c in tv.columns], alpha=0.85)
    ax2 = ax.twinx()
    ax2.plot(m.subordination.index, m.subordination * 100, color="black", lw=1.8, label="Subordinação (%)")
    ax2.set_ylim(0, max(100, (m.subordination.max() or 0) * 110))
    ax2.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax.set_ylabel("R$ milhões")
    _style(ax, "Estrutura de cotas e subordinação")
    ax2.spines[["top"]].set_visible(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=4, fontsize=8, frameon=False)
    fig.tight_layout()
    f = f"{slug}_estrutura.svg"
    fig.savefig(out / f, dpi=150)
    plt.close(fig)
    files.append(f)

    if not m.tranche_returns.empty:
        fig, ax = plt.subplots(figsize=(8, 3.2))
        for c in [c for c in ["Sênior", "Mezanino", "Subordinada"] if c in m.tranche_returns]:
            r = m.tranche_returns[c].dropna()
            ax.plot(r.index, ((1 + r / 100).cumprod() - 1) * 100, label=c, color=COLORS[c], lw=2)
        ax.yaxis.set_major_formatter(mtick.PercentFormatter())
        _style(ax, "Rentabilidade acumulada por classe")
        ax.legend(fontsize=8, frameon=False)
        fig.tight_layout()
        f = f"{slug}_rentabilidade.svg"
        fig.savefig(out / f, dpi=150)
        plt.close(fig)
        files.append(f)

    fig, ax = plt.subplots(figsize=(8, 3.0))
    d = m.delinquency.dropna(how="all") * 100
    ax.plot(d.index, d["inad"], color="#dc2626", lw=2, label="Inadimplência total")
    ax.plot(d.index, d["inad_90"], color="#7f1d1d", lw=1.5, ls="--", label="Acima de 90 dias")
    ax.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax.set_ylim(bottom=0)
    _style(ax, "Inadimplência da carteira de direitos creditórios")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    f = f"{slug}_inadimplencia.svg"
    fig.savefig(out / f, dpi=150)
    plt.close(fig)
    files.append(f)
    return files


def render(m: FundMetrics, r: Rating, opinion: str, opinion_source: str, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    slug = "".join(c for c in m.cnpj if c.isdigit())
    imgs = charts(m, out, slug)
    s = m.latest
    ref = m.ref_date.strftime("%m/%Y")

    rets = []
    for tr in ["Sênior", "Mezanino", "Subordinada"]:
        if f"ret_12m_{tr}" in s:
            v = s[f"ret_12m_{tr}"]
            rets.append(f"| {tr} | {pct(v/100 if not math.isnan(v) else v)} | {s[f'neg_months_12m_{tr}']} |")

    ced = "\n".join(f"| {fmt_doc(d)} | {pct(p/100)} |" for d, p in m.cedentes[:5]) or "| Não reportado | |"
    seg = "\n".join(f"| {n} | {pct(v)} |" for n, v in m.segments[:6]) or "| Não reportado | |"
    fac = "\n".join(f"| {f.name} | {f.value} | {f.points:g} / {f.max_points:g} | {f.comment} |" for f in r.factors)
    flags = "\n".join(f"- ⚠️ {x}" for x in r.flags) or "- Nenhum alerta automático disparado."

    md = f"""# Relatório de crédito — {m.name}

**CNPJ:** {m.cnpj} · **Administrador:** {m.admin or 'n/d'} · **Data-base:** {ref} · **Histórico analisado:** {m.months} meses
Fonte: Informes Mensais de FIDC, Portal de Dados Abertos da CVM.

## Resumo

| Score interno | PL | Subordinação | Inadimplência | Maior cedente | Cotistas |
|:---:|:---:|:---:|:---:|:---:|:---:|
| **{r.grade}** ({r.score:g}/100) | {mm(s['pl'])} | {pct(s['subordination'])} | {pct(s['inad'])} | {pct(s['top_cedente'])} | {s['investors']} |

## Parecer

{opinion}

<sub>Parecer gerado por {opinion_source}.</sub>

## 1. Estrutura e proteção da cota sênior

![estrutura]({imgs[0]})

Variação do PL em 12 meses: **{pct(s['pl_growth_12m'])}**. Menor subordinação em 12 meses: **{pct(s['subordination_min_12m'])}**.

## 2. Rentabilidade histórica por classe

| Classe | Rentabilidade 12m | Meses negativos (12m) |
|---|---:|---:|
{chr(10).join(rets) or '| Não reportado | | |'}

{f'![rentabilidade]({imgs[1]})' if len(imgs) == 3 else ''}

Meses em que a sênior ficou abaixo da meta: **{s['senior_misses_12m']}** de {s['senior_months_reported']} reportados.

## 3. Saúde da carteira

![inadimplencia]({imgs[-1]})

| Indicador | Valor |
|---|---:|
| Inadimplência total | {pct(s['inad'])} |
| Inadimplência acima de 90 dias | {pct(s['inad_90'])} |
| Pico de inadimplência (12m) | {pct(s['inad_max_12m'])} |
| Provisão para perdas / carteira | {pct(s['provision'])} |
| Recompras + substituições (12m) / carteira | {pct(s['repurchase_12m'])} |

## 4. De onde vem o dinheiro

Carteira cedida **sem** transferência substancial de risco (cedente coobrigado): **{pct(s['retained_risk_share'])}**.

**Maiores cedentes**

| CPF/CNPJ | % da carteira |
|---|---:|
{ced}

**Segmentos**

| Segmento | % da carteira |
|---|---:|
{seg}

## 5. Score interno

| Fator | Valor | Pontos | Por que importa |
|---|---|---:|---|
{fac}

**Alertas**

{flags}

---
<sub>Score ilustrativo, construído para demonstração. Não é rating de agência nem recomendação de investimento.</sub>
"""
    path = out / f"{slug}.md"
    path.write_text(md, encoding="utf-8")
    return path
