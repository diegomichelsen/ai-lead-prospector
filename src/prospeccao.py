"""
Prospecção inteligente de leads B2B, 24 h: executa a semana da demo e publica o painel.

    python -m src.prospeccao              # 28 ciclos + vendedor simulado + relatórios + avaliação + painel
    python -m src.prospeccao --sem-envio  # não registra e-mail/Slack (só gera os arquivos)

Etapas por ciclo (src/motor.py): captar → deduplicar → enriquecer → qualificar → mensagens → fechar.
No fim do dia o vendedor simulado trabalha a fila (src/vendedor.py), e no fim da semana saem os
relatórios diário e semanal (HTML, PDF e e-mail).

Arquivos gerados:
    output/prospeccao.db        SQLite com leads, capturas, sinais, histórico e ciclos
    output/leads.xlsx           exportação para o CRM (fila de hoje + todos os leads)
    output/auditoria.jsonl      uma decisão de qualificação por linha
    output/execucao.log         log da execução
    output/email_*.eml          e-mails dos relatórios (simulados sem SMTP)
    docs/relatorios/*.html|pdf  relatórios diário e semanal
    docs/resultado.json         payload do painel (também embutido em docs/index.html)
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import re
import sys
from datetime import datetime, timedelta, timezone

from src.banco import Banco
from src.config import VERSAO, Config
from src.fontes import FONTES, carregar_dados
from src.llm import RedatorClaude, ia_habilitada
from src.motor import ROTULO_STATUS, Motor
from src.observabilidade import Execucao, LogEstruturado
from src.rag import BaseConhecimento
from src.relatorios import funil, gerar_relatorios
from src.vendedor import trabalhar_fila

log = logging.getLogger("prospeccao")

CAMPOS_LEAD = ["id", "nome", "primeiro_nome", "cargo", "senioridade", "area", "empresa", "empresa_informada", "dominio", "cnpj", "setor", "setor_grupo",
               "cnae", "funcionarios", "porte", "cidade", "uf", "email", "email_tipo", "telefone", "telefone_comercial", "linkedin", "canais", "base_legal",
               "consentimento", "fontes", "fontes_nomes", "nota", "faixa", "potencial", "motivo", "componentes", "sinais", "historico_nota", "analise",
               "mensagem", "status", "bloqueio", "anotacoes", "criado_em", "criado_ciclo", "dia"]


def montar_motor(cfg: Config, ex: Execucao | None = None, caminho_banco: str | None = None, auditoria: bool = True, reiniciar: bool = True) -> Motor:
    dados = carregar_dados(cfg.pasta_dados)
    banco = Banco(caminho_banco or cfg.caminho_banco)
    if reiniciar:
        banco.reiniciar()
    base = BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)
    redator = None
    if ia_habilitada():
        try:
            redator = RedatorClaude()
        except Exception as erro:  # noqa: BLE001
            log.warning("Claude indisponível (%s): mensagens pelo modelo determinístico", erro)
    trilha = LogEstruturado(cfg.pasta_saida / "auditoria.jsonl") if auditoria else None
    return Motor(cfg, dados, banco, base, ex or Execucao(), trilha, redator)


def fim_do_dia(motor: Motor, n: int) -> str | None:
    """Se o ciclo n fecha um dia, devolve a data (AAAA-MM-DD) desse dia."""
    _, fim = motor.janelas[n]
    return (fim - timedelta(days=1)).date().isoformat() if fim.hour == 0 else None


def rodar_semana(motor: Motor, ao_fechar=None) -> None:
    ultimo = max(motor.janelas)
    for n in motor.janelas:
        motor.rodar_ciclo(n)
        dia = fim_do_dia(motor, n)
        if dia and n != ultimo:
            trabalhar_fila(motor, dia)
        if ao_fechar:
            ao_fechar(n)


# ----------------------------------------------------------------------------- payload
def lead_publico(lead: dict, historico: list[dict]) -> dict:
    x = {k: lead.get(k) for k in CAMPOS_LEAD}
    if x.get("analise"):  # textos da base vão uma vez só em payload["base"]
        a = x["analise"]
        x["analise"] = {"por_que_agora": a["por_que_agora"], "abordagem": a["abordagem"]["fonte"],
                        "case": a["case"]["fonte"] if a.get("case") else None, "objecao": a["objecao"]["fonte"] if a.get("objecao") else None}
    if x.get("mensagem"):
        x["mensagem"] = {k: v for k, v in x["mensagem"].items() if k != "frases_base"}
    x["historico"] = [{k: h[k] for k in ("quando", "ciclo", "de", "para", "por", "detalhe")} for h in historico]
    return x


def calcular_kpis(leads: list[dict], ciclos: list[dict], historico: list[dict], hoje: str) -> dict:
    fila = [lead for lead in leads if lead["status"] in ("aguardando_aprovacao", "revisao")]
    atingiu: dict[str, set] = {}
    for h in historico:
        atingiu.setdefault(h["lead_id"], set()).add(h["para"])
    contatados = sum("contatado" in s for s in atingiu.values())
    responderam = sum("respondeu" in s for s in atingiu.values())
    ms = [c["ms"] for c in ciclos]
    return {
        "registros": sum(c["captados"] for c in ciclos), "leads": len(leads), "mesclados": sum(c["mesclados"] for c in ciclos),
        "reentregas": sum(c["reentregas"] for c in ciclos), "sinais": sum(c["sinais_novos"] for c in ciclos),
        "a": sum(lead.get("faixa") == "A" for lead in leads), "b": sum(lead.get("faixa") == "B" for lead in leads),
        "c": sum(lead.get("faixa") == "C" for lead in leads), "d": sum(lead.get("faixa") == "D" for lead in leads),
        "bloqueados_optout": sum(lead["status"] == "bloqueado" for lead in leads), "concorrentes": sum(lead.get("bloqueio") == "concorrente" for lead in leads),
        "fila_hoje": len(fila), "quentes_fila": sum(lead.get("faixa") == "A" for lead in fila), "novos_hoje": sum(lead["dia"] == hoje for lead in leads),
        "mensagens": sum(1 for lead in leads if lead.get("mensagem")), "mensagens_validas": sum(1 for lead in leads if (lead.get("mensagem") or {}).get("valida")),
        "aprovados": sum("aprovado" in s for s in atingiu.values()), "contatados": contatados, "responderam": responderam,
        "reunioes": sum("reuniao" in s for s in atingiu.values()), "taxa_resposta": round(responderam / contatados, 3) if contatados else None,
        "promovidos": sum(len(c["promovidos"]) for c in ciclos), "ciclos": len(ciclos), "ciclos_com_falha": sum(1 for c in ciclos if c["falhas"]),
        "retries": sum(max(0, f["tentativas"] - 1) for c in ciclos for f in c["fontes"].values()),
        "ciclo_ms_medio": round(sum(ms) / len(ms), 1) if ms else None, "ciclo_ms_max": max(ms) if ms else None,
    }


def montar_payload(motor: Motor, ex: Execucao, relatorios: dict | None = None, avaliacao: dict | None = None, entregas: list | None = None,
                   parcial: bool = False) -> dict:
    cfg = motor.cfg
    leads = motor.banco.leads()
    hist = motor.banco.historico()
    por_lead: dict[str, list] = {}
    for h in hist:
        por_lead.setdefault(h["lead_id"], []).append(h)
    ciclos = motor.banco.ciclos()
    hoje = (motor.janelas[max(motor.janelas)][1] - timedelta(seconds=1)).date().isoformat()
    fila = sorted([lead for lead in leads if lead["status"] in ("aguardando_aprovacao", "revisao")], key=lambda x: (-(x["nota"] or 0), x["id"]))
    setores: dict[str, dict] = {}
    for lead in leads:
        s = setores.setdefault(lead.get("setor") or "Não identificado", {"total": 0, "ab": 0, "grupo": lead.get("setor_grupo")})
        s["total"] += 1
        s["ab"] += lead.get("faixa") in ("A", "B")
    por_fonte: dict[str, dict] = {}
    for lead in leads:
        for f in lead.get("fontes_nomes", []):
            x = por_fonte.setdefault(f, {"leads": 0, "ab": 0})
            x["leads"] += 1
            x["ab"] += lead.get("faixa") in ("A", "B")
    fontes = [{"id": k, "nome": v["nome"], "detalhe": v["detalhe"], "base_legal": v["base_legal"], "tipo": v["tipo"],
               "registros": len(motor.dados.registros.get(k, [])), "unidade": "registros"} for k, v in FONTES.items()]
    fontes += [{"id": "cnpj", "nome": "Dados abertos de CNPJ", "detalhe": "setor (CNAE), porte, cidade, telefone comercial", "base_legal": "dado público",
                "tipo": "enriquecimento", "registros": len(motor.dados.empresas), "unidade": "empresas"},
               {"id": "rag", "nome": "Base de conhecimento (RAG)", "detalhe": "ICP, oferta, cases e objeções", "base_legal": "interno",
                "tipo": "conhecimento", "registros": len(motor.base.trechos), "unidade": "trechos"},
               {"id": "optout", "nome": "Lista de opt-out", "detalhe": "e-mails e domínios que pediram para não ser contatados", "base_legal": "LGPD art. 18",
                "tipo": "supressão", "registros": len(motor.dados.optout), "unidade": "registros"}]
    kpis = calcular_kpis(leads, ciclos, hist, hoje)
    return {
        "meta": {"gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "versao": VERSAO, "ambiente": cfg.ambiente,
                 "python": platform.python_version(), "duracao_ms": ex.duracao_ms, "redator": motor.redator.nome if motor.redator else "modelo determinístico",
                 "hoje": hoje, "semana": [motor.inicio.date().isoformat(), hoje], "parcial": parcial, "total_ciclos": len(motor.janelas),
                 "parametros": {"intervalo_horas": cfg.intervalo_horas, "sobreposicao_min": cfg.sobreposicao_min, "tentativas_fonte": cfg.tentativas_fonte,
                                "faixa_a": cfg.faixa_a, "faixa_b": cfg.faixa_b, "faixa_c": cfg.faixa_c, "sinal_validade_dias": cfg.sinal_validade_dias,
                                "limite_linkedin": cfg.limite_linkedin}},
        "fontes": fontes, "kpis": kpis,
        "funil": funil(leads, hist, kpis["registros"]),
        "distribuicao": {"faixa": {f: kpis[f.lower()] for f in "ABCD"}, "setor": setores, "fonte": {FONTES[k]["nome"]: v for k, v in por_fonte.items()},
                         "status": {ROTULO_STATUS.get(s, s): sum(lead["status"] == s for lead in leads) for s in dict.fromkeys(lead["status"] for lead in leads)}},
        "ciclos": ciclos, "fila_hoje": [lead["id"] for lead in fila], "alertas": motor.alertas,
        "leads": [lead_publico(lead, por_lead.get(lead["id"], [])) for lead in leads],
        "base": {t.citacao: t.texto for t in motor.base.trechos},
        "relatorios": {k: {kk: vv for kk, vv in v.items() if kk not in ("fila",)} for k, v in (relatorios or {}).items()},
        "avaliacao": avaliacao or {}, "entregas": entregas or [], "etapas": ex.resumo_etapas(), "eventos": ex.eventos,
    }


# ----------------------------------------------------------------------------- entregas
def exportar_excel(leads: list[dict], fila_ids: list[str], destino) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    colunas = [("Nota", "nota"), ("Faixa", "faixa"), ("Nome", "nome"), ("Cargo", "cargo"), ("Empresa", "empresa"), ("Setor", "setor"),
               ("Funcionários", "funcionarios"), ("Cidade", "cidade"), ("E-mail", "email"), ("Telefone", "telefone"), ("Telefone comercial", "telefone_comercial"),
               ("LinkedIn", "linkedin"), ("Base legal", "base_legal"), ("Status", "status"), ("Motivo", "motivo")]
    por_id = {lead["id"]: lead for lead in leads}
    for i, (titulo, lista) in enumerate((("Contatar hoje", [por_id[x] for x in fila_ids]), ("Todos os leads", leads))):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = titulo
        ws.append([c for c, _ in colunas])
        for lead in lista:
            pode_email = "email" in lead.get("canais", [])
            ws.append([lead.get("nota"), lead.get("faixa"), lead["nome"], lead.get("cargo"), lead.get("empresa"), lead.get("setor"), lead.get("funcionarios"),
                       lead.get("cidade"), lead.get("email") if pode_email else "", lead.get("telefone") if "telefone" in lead.get("canais", []) else "",
                       lead.get("telefone_comercial"), lead.get("linkedin"), lead.get("base_legal"), ROTULO_STATUS.get(lead["status"], lead["status"]), lead.get("motivo")])
        for cel in ws[1]:
            cel.font = Font(bold=True, color="FFFFFF")
            cel.fill = PatternFill("solid", fgColor="0B2A3C")
        ws.freeze_panes = "A2"
        for j, (c, _) in enumerate(colunas, 1):
            largura = max([len(str(c))] + [len(str(ws.cell(r, j).value or "")) for r in range(2, min(ws.max_row, 60) + 1)])
            ws.column_dimensions[get_column_letter(j)].width = min(60, largura + 2)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return {"nome": "Exportação para o CRM (Excel)", "destino": f"output/{destino.name}", "itens": len(leads), "modo": "arquivo"}


def publicar_painel(payload: dict, cfg: Config) -> None:
    cfg.pasta_docs.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    (cfg.pasta_docs / "resultado.json").write_text(texto + "\n", encoding="utf-8")
    index = cfg.pasta_docs / "index.html"
    if index.exists():
        html = index.read_text(encoding="utf-8")
        seguro = texto.replace("</", "<\\/")
        bloco = f'<!--DATA_START--><script id="dados" type="application/json">{seguro}</script><!--DATA_END-->'
        novo = re.sub(r"<!--DATA_START-->.*?<!--DATA_END-->", lambda _: bloco, html, flags=re.S)
        index.write_text(novo, encoding="utf-8")


def executar(cfg: Config | None = None, enviar: bool = True) -> dict:
    cfg = cfg or Config()
    ex = Execucao()
    motor = montar_motor(cfg, ex)
    ex.evento(f"Prospecção 24 h · {len(motor.janelas)} ciclos de {cfg.intervalo_horas} h · fontes: {', '.join(v['nome'] for v in FONTES.values())}"
              f" · mensagens: {motor.redator.nome if motor.redator else 'modelo determinístico'}")
    rodar_semana(motor)
    ex.ciclo = None
    leads, hist, ciclos = motor.banco.leads(), motor.banco.historico(), motor.banco.ciclos()
    hoje = datetime.fromisoformat(ciclos[-1]["inicio"]).date()
    with ex.etapa("relatorios"):
        relatorios, entregas = gerar_relatorios(leads, hist, ciclos, motor.alertas, hoje, cfg, enviar)
        ex.evento(f"Relatórios diário e semanal gerados (HTML + PDF) · e-mail para {cfg.email_relatorio}: {entregas[0]['modo'] if entregas else 'não enviado'}")
    with ex.etapa("avaliacao"):
        from src.avaliacao import avaliar

        aval = avaliar(cfg)
        ex.evento(f"Avaliação automática: {aval['metricas']['aprovados']}/{aval['metricas']['casos']} casos · gate {'aprovado' if aval['aprovado'] else 'REPROVADO'}",
                  "INFO" if aval["aprovado"] else "ERROR")
    payload = montar_payload(motor, ex)
    entregas = [exportar_excel(leads, payload["fila_hoje"], cfg.pasta_saida / "leads.xlsx")] + entregas
    entregas.append({"nome": "Alertas no Slack (leads quentes e falhas de fonte)", "destino": "#vendas", "itens": len(motor.alertas),
                     "modo": "slack" if cfg.slack_webhook_url else "simulado"})
    k = payload["kpis"]
    ex.evento(f"Concluído · {k['registros']} registros → {k['leads']} leads únicos · A {k['a']} · B {k['b']} · fila de hoje {k['fila_hoje']} · "
              f"{k['contatados']} contatados · {k['reunioes']} reuniões")
    payload = montar_payload(motor, ex, relatorios, aval, entregas)
    publicar_painel(payload, cfg)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Prospecção inteligente de leads B2B (demo com dados fictícios)")
    parser.add_argument("--sem-envio", action="store_true", help="não registra e-mail nem alertas (só gera os arquivos)")
    args = parser.parse_args()
    cfg = Config()
    cfg.pasta_saida.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(cfg.pasta_saida / "execucao.log", mode="w", encoding="utf-8")])
    try:
        p = executar(cfg, enviar=not args.sem_envio)
    except Exception:
        log.exception("Falha na prospecção")
        return 1
    k = p["kpis"]
    print(f"\n{k['registros']} registros · {k['leads']} leads · A {k['a']} B {k['b']} C {k['c']} D {k['d']} · fila {k['fila_hoje']} · "
          f"avaliação {p['avaliacao']['metricas']['aprovados']}/{p['avaliacao']['metricas']['casos']} · {p['meta']['duracao_ms']} ms")
    return 0 if p["avaliacao"].get("aprovado") else 1


if __name__ == "__main__":
    sys.exit(main())
