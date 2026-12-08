"""MCP server do Radar: regras das tools (só leitura, LGPD, sem envio) e conversa real pelo protocolo MCP via stdio."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from src.mcp_radar.consultas import AVISO_ENVIO, LeadNaoEncontrado, Radar

RAIZ = Path(__file__).resolve().parents[1]
TOOLS = {"fila_de_hoje", "buscar_leads", "explicar_nota", "sugerir_mensagem", "consultar_base", "verificar_optout", "resumo_semana"}
PII = re.compile(r"@[\w.-]+\.exemplo|\+55\d{8,}|\(\d{2}\) \d{4}-\d{4}|linkedin\.exemplo/in/")


@pytest.fixture(scope="module")
def radar() -> Radar:
    return Radar()


def _primeiro(radar: Radar, **filtro) -> dict:
    return next(lead for lead in radar.leads.values() if all(lead.get(k) == v for k, v in filtro.items()))


# ── regras das tools ──────────────────────────────────────────────────────
def test_fila_de_hoje_segue_o_painel_e_avisa_que_nada_e_enviado(radar):
    fila = radar.fila_de_hoje(limite=50)
    assert [lead["id"] for lead in fila["leads"]] == radar.payload["fila_hoje"]
    assert {lead["faixa"] for lead in fila["leads"]} <= {"A", "B"}
    faixas = [lead["faixa"] for lead in fila["leads"]]
    assert faixas == sorted(faixas), "quentes (A) vêm antes de B"
    assert all(lead["por_que_agora"] and lead["motivo"] for lead in fila["leads"])
    assert fila["aviso"] == AVISO_ENVIO


def test_respostas_nao_trazem_email_telefone_nem_perfil(radar):
    lead = radar.payload["fila_hoje"][0]
    for resposta in (radar.fila_de_hoje(50), radar.buscar_leads(limite=200), radar.explicar_nota(lead)):
        assert not PII.search(json.dumps(resposta, ensure_ascii=False))


def test_optout_aparece_so_como_bloqueado(radar):
    lead = _primeiro(radar, bloqueio="optout")
    for resposta in (radar.explicar_nota(lead["id"]), radar.sugerir_mensagem(lead["id"])):
        assert resposta["bloqueio"] == "optout"
        assert lead["nome"] not in json.dumps(resposta, ensure_ascii=False)
    assert radar.sugerir_mensagem(lead["id"])["mensagem"] is None
    achados = radar.buscar_leads(texto=lead["nome"], limite=200)["leads"]
    assert lead["id"] not in {x["id"] for x in achados}, "não dá para achar quem saiu da lista pelo nome"


def test_concorrente_e_faixa_c_d_nao_recebem_mensagem(radar):
    assert "Concorrente" in radar.sugerir_mensagem(_primeiro(radar, bloqueio="concorrente")["id"])["motivo"]
    for faixa in ("C", "D"):
        lead = _primeiro(radar, faixa=faixa, bloqueio=None)
        assert radar.sugerir_mensagem(lead["id"])["mensagem"] is None


def test_mensagem_sugerida_cita_fontes_e_e_rascunho(radar):
    resp = radar.sugerir_mensagem(radar.payload["fila_hoje"][0])
    assert resp["fontes"] and all("›" in f for f in resp["fontes"])
    assert resp["guardrails"]["valida"] is True
    assert resp["aviso"] == AVISO_ENVIO


def test_explicar_nota_soma_e_cita_o_icp(radar):
    for lid in radar.payload["fila_hoje"]:
        exp = radar.explicar_nota(lid)
        assert sum(c["pontos"] for c in exp["componentes"]) == exp["nota"]
        assert all(c["fonte"].startswith("icp.md ›") and c["trecho_icp"] for c in exp["componentes"])


def test_buscar_leads_filtra_sem_acento_e_valida_faixa(radar):
    clinicas = radar.buscar_leads(texto="clinica", faixa="a,b", limite=200)
    assert clinicas["total"] > 0
    assert all(lead["faixa"] in "AB" and "Clínica" in (lead["setor"] + lead["empresa"] + lead["motivo"]) for lead in clinicas["leads"])
    notas = [lead["nota"] for lead in clinicas["leads"]]
    assert notas == sorted(notas, reverse=True)
    with pytest.raises(ValueError):
        radar.buscar_leads(faixa="Z")


def test_consultar_base_acha_objecao(radar):
    assert radar.consultar_base("já tenho contador")["resultados"][0]["secao"] == "objecoes.md › Já tenho contador"
    assert "icp.md › Base legal e LGPD" in radar.consultar_base()["secoes"]


def test_verificar_optout_usa_a_lista(radar):
    contato = sorted(radar.lista_optout)[0]
    assert radar.verificar_optout(contato.upper())["optout"] is True
    assert radar.verificar_optout("ninguem@nao-existe.exemplo")["optout"] is False


def test_lead_inexistente_da_erro_claro(radar):
    with pytest.raises(LeadNaoEncontrado, match="buscar_leads"):
        radar.explicar_nota("LD-NAOEXISTE")


# ── protocolo MCP (stdio) ─────────────────────────────────────────────────
def _json(resultado) -> dict:
    return json.loads(resultado.content[0].text)


def _conversa() -> dict:
    async def rodar() -> dict:
        params = StdioServerParameters(command=sys.executable, args=["-m", "src.mcp_radar"], cwd=str(RAIZ))
        async with Client(params, read_timeout_seconds=30) as cliente:
            tools = (await cliente.list_tools()).tools
            fila = await cliente.call_tool("fila_de_hoje", {"limite": 3})
            primeiro = _json(fila)["leads"][0]["id"]
            nota = await cliente.call_tool("explicar_nota", {"lead_id": primeiro})
            erro = await cliente.call_tool("explicar_nota", {"lead_id": "LD-NAOEXISTE"})
            return {"tools": tools, "fila": fila, "nota": nota, "erro": erro}

    return asyncio.run(rodar())


@pytest.fixture(scope="module")
def conversa() -> dict:
    return _conversa()


def test_stdio_lista_as_tools_todas_so_leitura(conversa):
    tools = {t.name: t for t in conversa["tools"]}
    assert set(tools) == TOOLS
    for t in tools.values():
        assert t.description
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False


def test_stdio_responde_fila_e_nota(conversa):
    fila = conversa["fila"]
    assert not fila.is_error and _json(fila)["mostrando"] == 3
    nota = _json(conversa["nota"])
    assert sum(c["pontos"] for c in nota["componentes"]) == nota["nota"]


def test_stdio_erro_vira_resposta_de_erro_sem_derrubar_o_server(conversa):
    assert conversa["erro"].is_error
    assert "buscar_leads" in conversa["erro"].content[0].text


# ── skill ─────────────────────────────────────────────────────────────────
def test_skill_tem_frontmatter_e_so_cita_tools_que_existem():
    texto = (RAIZ / "skills" / "qualificar-lead" / "SKILL.md").read_text(encoding="utf-8")
    meta = re.match(r"^---\n(.*?)\n---\n", texto, re.S)
    assert meta and "name: qualificar-lead" in meta.group(1) and "description:" in meta.group(1)
    citadas = set(re.findall(r"`([a-z_]+)`", texto)) & {n for n in re.findall(r"`([a-z]+_[a-z_]+)`", texto)}
    assert TOOLS <= citadas | {"resumo_semana"}, "a skill ensina o uso das tools principais"
    assert not (citadas - TOOLS - {"por_que_agora", "historico_nota", "cortes_faixa", "mcp_radar"}), citadas - TOOLS
