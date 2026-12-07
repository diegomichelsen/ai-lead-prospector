"""Uma regra de negócio por teste. Dados fictícios de data/ e casos montados a partir de data/avaliacao.json."""

from __future__ import annotations

import copy
import json
import os
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("MODO_IA", "simulado")

from src.avaliacao import avaliar, rodar_caso  # noqa: E402
from src.config import Config  # noqa: E402
from src.fontes import Conector, buscar_com_retry  # noqa: E402
from src.mensagens import OPT_OUT, validar  # noqa: E402
from src.motor import ErroFluxo  # noqa: E402
from src.observabilidade import Execucao  # noqa: E402
from src.prospeccao import montar_motor, montar_payload, publicar_painel, rodar_semana  # noqa: E402
from src.rag import BaseConhecimento  # noqa: E402
from src.relatorios import gerar_relatorios  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CASOS = {c["id"]: c for c in json.loads((RAIZ / "data" / "avaliacao.json").read_text(encoding="utf-8"))}


@pytest.fixture(scope="module")
def cfg(tmp_path_factory) -> Config:
    tmp = tmp_path_factory.mktemp("saida")
    return replace(Config(), pasta_saida=tmp, pasta_docs=tmp / "docs", banco=":memory:", slack_webhook_url="", smtp_host="")


@pytest.fixture(scope="module")
def base(cfg) -> BaseConhecimento:
    return BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)


@pytest.fixture(scope="module")
def semana(cfg):
    motor = montar_motor(cfg, Execucao(silencioso=True), caminho_banco=":memory:", auditoria=False)
    rodar_semana(motor)
    return motor


def caso(cid: str, **mudancas) -> dict:
    c = copy.deepcopy(CASOS[cid])
    c.update(mudancas)
    return c


# ----------------------------------------------------------------------------- semana completa
def test_semana_roda_os_28_ciclos_de_6_horas(semana):
    assert len(semana.banco.ciclos()) == 28


def test_nenhum_lead_duplicado_por_email_ou_perfil(semana):
    leads = semana.banco.leads()
    emails = Counter(lead["email"] for lead in leads if lead.get("email"))
    perfis = Counter(lead["linkedin"] for lead in leads if lead.get("linkedin"))
    assert max(emails.values()) == 1 and max(perfis.values()) == 1


def test_reentrega_da_fonte_nao_cria_lead_novo(semana):
    ciclos = semana.banco.ciclos()
    assert sum(c["reentregas"] for c in ciclos) > 0  # sobreposição de 60 min devolve registros já vistos
    antes = len(semana.banco.leads())
    semana.banco.con.execute("DELETE FROM cursores")  # fonte devolve a semana inteira de novo
    semana.abrir(28)
    semana.captar(28)
    semana.deduplicar(28)
    assert len(semana.banco.leads()) == antes
    r = semana.lote(28)["resumo"]
    assert r["reentregas"] > 100 and r["novos"] == 0


def test_fonte_fora_do_ar_mantem_cursor_e_recupera_no_ciclo_seguinte(semana):
    ciclos = {c["n"]: c for c in semana.banco.ciclos()}
    assert ciclos[17]["fontes"]["linkedin_publico"]["ok"] is False and ciclos[17]["falhas"]
    # o ciclo 18 lê o perfil público desde o cursor antigo: nenhum registro se perde
    total = len(semana.dados.registros["linkedin_publico"])
    lidos = semana.banco.con.execute("select count(*) from capturas where fonte='linkedin_publico'").fetchone()[0]
    assert lidos == total


def test_falha_transitoria_recupera_no_retry(semana):
    c9 = next(c for c in semana.banco.ciclos() if c["n"] == 9)
    assert c9["fontes"]["noticias"] == {"ok": True, "tentativas": 2, "registros": c9["fontes"]["noticias"]["registros"]}


def test_opt_out_bloqueia_lead_sem_mensagem(semana):
    bloqueados = [lead for lead in semana.banco.leads() if lead["status"] == "bloqueado"]
    assert bloqueados
    assert all(not lead.get("mensagem") and not lead.get("canais") for lead in bloqueados)


def test_concorrente_vai_para_faixa_d(semana):
    conc = [lead for lead in semana.banco.leads() if lead.get("bloqueio") == "concorrente"]
    assert conc and all(lead["faixa"] == "D" and not lead.get("mensagem") for lead in conc)


def test_toda_mensagem_sugerida_passa_nos_guardrails(semana, base, cfg):
    com_msg = [lead for lead in semana.banco.leads() if lead.get("mensagem")]
    assert com_msg
    for lead in com_msg:
        assert validar(lead["mensagem"], lead, base, cfg) == [], lead["id"]


def test_nada_e_contatado_sem_aprovacao_humana(semana):
    hist = semana.banco.historico()
    aprovados = {h["lead_id"] for h in hist if h["para"] == "aprovado"}
    contatados = {h["lead_id"] for h in hist if h["para"] == "contatado"}
    assert contatados and contatados <= aprovados
    assert all(h["por"] != "motor" for h in hist if h["para"] in ("aprovado", "contatado") and h["de"] != h["para"])


def test_nota_tem_componentes_com_citacao_do_icp(semana):
    for lead in semana.banco.leads():
        if lead.get("nota") is None:
            continue
        assert 0 <= lead["nota"] <= 100
        assert all(c["fonte"].startswith("icp.md ›") for c in lead["componentes"])


# ----------------------------------------------------------------------------- regras por caso
def test_decisor_com_sinal_forte_e_quente(cfg, base):
    leads, _ = rodar_caso(caso("Q01"), cfg, base)
    assert leads[0]["faixa"] == "A" and leads[0]["status"] == "aguardando_aprovacao"


def test_mesma_pessoa_em_duas_fontes_vira_um_lead(cfg, base):
    leads, _ = rodar_caso(caso("D02"), cfg, base)
    assert len(leads) == 1 and len(leads[0]["fontes"]) == 2


def test_mesmo_registro_duas_vezes_e_idempotente(cfg, base):
    c = caso("Q01")
    c["registros"] = c["registros"] * 2
    leads, ciclo = rodar_caso(c, cfg, base)
    assert len(leads) == 1 and ciclo["reentregas"] == 1


def test_email_pessoal_nao_vira_canal_de_email(cfg, base):
    c = caso("Q01")
    c["registros"][0]["email"] = "marina.teste@pessoal.exemplo"
    leads, _ = rodar_caso(c, cfg, base)
    assert "email" not in leads[0]["canais"]
    assert not (leads[0].get("mensagem") or {}).get("email")


def test_contato_na_lista_de_opt_out_e_bloqueado(cfg, base):
    c = caso("Q01", optout=["marina.teste@sorriso-pleno-clinica.exemplo"])
    leads, _ = rodar_caso(c, cfg, base)
    assert leads[0]["status"] == "bloqueado" and not leads[0].get("mensagem")


def test_perfil_publico_usa_legitimo_interesse_sem_email(cfg, base):
    c = caso("D02")
    c["registros"] = c["registros"][:1]
    leads, _ = rodar_caso(c, cfg, base)
    assert leads[0]["base_legal"] == "legitimo_interesse" and "email" not in leads[0]["canais"]


# ----------------------------------------------------------------------------- guardrails da mensagem
@pytest.fixture()
def lead_com_msg(cfg, base):
    leads, _ = rodar_caso(caso("Q01"), cfg, base)
    return leads[0]


def test_guardrail_barra_numero_inventado(lead_com_msg, base, cfg):
    msg = copy.deepcopy(lead_com_msg["mensagem"])
    msg["email"]["corpo"] += "\nGarantimos 73% de redução."
    assert any("número sem fonte" in p for p in validar(msg, lead_com_msg, base, cfg))


def test_guardrail_exige_opt_out_no_email(lead_com_msg, base, cfg):
    msg = copy.deepcopy(lead_com_msg["mensagem"])
    msg["email"]["corpo"] = msg["email"]["corpo"].replace(OPT_OUT, "")
    assert "e-mail sem opção de opt-out" in validar(msg, lead_com_msg, base, cfg)


def test_guardrail_limita_nota_do_linkedin(lead_com_msg, base, cfg):
    msg = copy.deepcopy(lead_com_msg["mensagem"])
    msg["linkedin"] = (msg.get("linkedin") or lead_com_msg["empresa"]) + " x" * 200
    assert any("LinkedIn" in p for p in validar(msg, lead_com_msg, base, cfg))


# ----------------------------------------------------------------------------- fluxo humano
def test_contato_sem_aprovacao_e_recusado(cfg):
    motor = montar_motor(cfg, Execucao(silencioso=True), caminho_banco=":memory:", auditoria=False)
    for n in range(1, 5):
        motor.rodar_ciclo(n)
    lead = next(lead for lead in motor.banco.leads() if lead["status"] == "aguardando_aprovacao")
    with pytest.raises(ErroFluxo):
        motor.registrar_contato(lead["id"], "teste", "2026-12-02T09:00:00-03:00")
    with pytest.raises(ErroFluxo):
        motor.mudar_status(lead["id"], "reuniao", "teste", "2026-12-02T09:00:00-03:00")
    motor.aprovar(lead["id"], "teste", "2026-12-02T09:00:00-03:00")
    canal = lead["mensagem"]["canal_principal"]
    assert motor.registrar_contato(lead["id"], "teste", "2026-12-02T09:05:00-03:00", canal)["status"] == "contatado"


# ----------------------------------------------------------------------------- conector com retry
def test_retry_com_backoff_recupera_falha_transitoria():
    reg = [{"id_origem": "x", "recebido_em": "2026-12-01T10:00:00-03:00"}]
    inc = [{"fonte": "formulario_site", "ciclo": 1, "falhas_seguidas": 2, "erro": "HTTP 503"}]
    from src.fontes import data

    dados, tent, erro = buscar_com_retry(Conector("formulario_site", reg, inc), None, data("2026-12-02T00:00:00-03:00"), 1, 3, 0)
    assert dados and tent == 3 and erro is None


def test_retry_esgotado_devolve_erro():
    inc = [{"fonte": "noticias", "ciclo": 1, "falhas_seguidas": 5, "erro": "timeout"}]
    from src.fontes import data

    dados, tent, erro = buscar_com_retry(Conector("noticias", [], inc), None, data("2026-12-02T00:00:00-03:00"), 1, 3, 0)
    assert dados is None and tent == 3 and erro == "timeout"


# ----------------------------------------------------------------------------- saídas
def test_relatorios_html_pdf_e_email_simulado(semana, cfg):
    leads, hist, ciclos = semana.banco.leads(), semana.banco.historico(), semana.banco.ciclos()
    from datetime import date

    rel, entregas = gerar_relatorios(leads, hist, ciclos, semana.alertas, date(2026, 12, 7), cfg, True)
    for tipo in ("diario", "semanal"):
        assert (cfg.pasta_docs / "relatorios" / f"{tipo}.html").exists()
        pdf = (cfg.pasta_docs / "relatorios" / f"{tipo}.pdf").read_bytes()
        assert pdf.startswith(b"%PDF")
    assert all(e["modo"] == "simulado" for e in entregas)
    assert rel["semanal"]["kpis"]["novos"] == len(leads)


def test_payload_embutido_no_painel_sem_quebrar_script(semana, cfg):
    payload = montar_payload(semana, semana.ex)
    payload["leads"][0]["nome"] = "</script><b>x"
    cfg.pasta_docs.mkdir(parents=True, exist_ok=True)
    (cfg.pasta_docs / "index.html").write_text('<html><!--DATA_START--><script id="dados" type="application/json">{}</script><!--DATA_END--></html>')
    publicar_painel(payload, cfg)
    html = (cfg.pasta_docs / "index.html").read_text()
    assert html.count("</script>") == 1
    assert json.loads((cfg.pasta_docs / "resultado.json").read_text())["kpis"]["leads"] == len(semana.banco.leads())


def test_avaliacao_passa_no_gate(cfg):
    r = avaliar(cfg)
    assert r["aprovado"], r["gate"]
