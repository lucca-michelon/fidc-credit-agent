"""Tests run on a real extract of CVM data (examples/sample_cvm_extract.json)."""

import re
from pathlib import Path

import pytest

from fidc_agent.cvm import FixtureSource, load_fund, month_range, normalize_cnpj
from fidc_agent.metrics import compute, short_name, tranche
from fidc_agent.narrative import template_opinion
from fidc_agent.rating import rate
from fidc_agent.report import render

SAMPLE = Path(__file__).parents[1] / "examples" / "sample_cvm_extract.json"
GAZIN = "29492605000129"       # senior + subordinated, seller keeps the risk
CLOUDWALK = "57609282000146"   # senior + mezzanine + subordinated
CREDITAS = "59929098000109"    # young fund, generic segment reported


@pytest.fixture(scope="module")
def source():
    return FixtureSource(SAMPLE)


def run(source, cnpj):
    m = compute(normalize_cnpj(cnpj), load_fund(source, cnpj, months=24))
    return m, rate(m.latest)


def test_cnpj_and_months():
    assert normalize_cnpj("29492605000129") == "29.492.605/0001-29"
    with pytest.raises(ValueError):
        normalize_cnpj("123")
    assert month_range("202602", 3) == ["202512", "202601", "202602"]


def test_tranche_labels():
    assert tranche("Subclasse Sênior Série 1") == "Sênior"
    assert tranche("Subclasse Senior Subclasse 1") == "Sênior"
    assert tranche("Subclasse Subordinada Mezanino 1 | Série 1") == "Mezanino"
    assert tranche("Subclasse Subordinada Subordinada 1 |") == "Subordinada"
    assert short_name("GAZIN FUNDO DE INVESTIMENTO EM DIREITOS CREDITÓRIOS MULTISSEGMENTOS - RESPONSABILIDADE LIMITADA") \
        == "GAZIN FIDC MULTISSEGMENTOS"


def test_gazin_structure(source):
    m, r = run(source, GAZIN)
    s = m.latest
    assert s["pl"] == pytest.approx(2_848_767_995.43)
    # 150,000 subordinated quotas x R$ 13,468.76 over the sum of all quotas
    assert s["subordination"] == pytest.approx(0.709, abs=0.001)
    assert s["retained_risk_share"] > 0.9
    assert any("coobrigação" in f or "sem transferência" in f for f in r.flags)


def test_cloudwalk_negative_senior(source):
    m, r = run(source, CLOUDWALK)
    s = m.latest
    assert m.tranche_value["Mezanino"].iloc[-1] > 0
    assert s["neg_months_12m_Sênior"] >= 3
    assert next(f for f in r.factors if f.name.startswith("Desempenho")).points < 15


def test_creditas_flags(source):
    _, r = run(source, CREDITAS)
    assert any("genérico" in f for f in r.flags)
    assert any("excesso" in f for f in r.flags)


def test_score_bounds(source):
    for cnpj in (GAZIN, CLOUDWALK, CREDITAS):
        _, r = run(source, cnpj)
        assert 0 <= r.score <= 100
        assert r.grade in {"A+", "A", "B+", "B", "C", "D"}


def test_report_renders(source, tmp_path):
    m, r = run(source, GAZIN)
    text = template_opinion(m.name, m.latest, r)
    assert not re.search(r"\bnan\b", text, re.I)
    path = render(m, r, text, "template", tmp_path)
    md = path.read_text(encoding="utf-8")
    assert "GAZIN FIDC MULTISSEGMENTOS" in md
    assert not re.search(r"\bnan\b", md, re.I)
    assert len(list(tmp_path.glob("*.svg"))) == 3


def test_unknown_fund(source):
    with pytest.raises(LookupError):
        load_fund(source, "11111111000191", months=12)
