"""
Qualificação: nota 0-100 explicável, faixa de potencial e motivo, com a regra do ICP citada (RAG).

    nota = setor (0-25) + porte (0-20) + decisor (0-20) + sinais de compra (0-35)

Cada componente vira uma linha com pontos, motivo e a seção do ICP que o justifica
(`icp.md › Sinais de compra`), recuperada da base de conhecimento. Sinais valem só dentro da
validade (SINAL_VALIDADE_DIAS). Cortes do ICP: concorrente é descartado sem mensagem; contato
sem poder de decisão e sem sinal vai para D; setor fora do ICP só fica em nutrição se veio por
conta própria (formulário ou webinar).

A nota é determinística de propósito: o mesmo lead sempre recebe a mesma nota, dá para auditar e
explicar ao vendedor. O Claude (opcional) escreve a análise e a mensagem, nunca muda a nota.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from src.texto import palavras

PONTOS_SETOR = {"prioritario": 25, "secundario": 15, "fora": 0, "desconhecido": 0, "concorrente": 0}
PONTOS_DECISOR = {"c_level": 20, "gestao": 14, "analista": 7, "desconhecida": 7, "apoio": 0}
TETO_SINAIS = 35
PONTOS_SINAL = {"precos": 15, "simulador-impostos": 15, "teto_simples": 12, "vaga": 12, "webinar_presenca": 10, "webinar_inscricao": 5,
                "expansao": 8, "nova_filial": 8, "investimento": 8, "contato": 8, "guia-simples": 5}
ROTULO_SINAL = {"precos": "visitou a página de planos", "simulador-impostos": "usou o simulador de impostos", "teto_simples": "perto do teto do Simples",
                "webinar_presenca": "assistiu ao webinar", "webinar_inscricao": "inscreveu-se no webinar", "expansao": "expansão anunciada",
                "nova_filial": "nova filial", "investimento": "aporte de investimento", "contato": "pediu contato no site",
                "guia-simples": "baixou o guia do Simples"}
# Vagas que mostram rotina contábil, fiscal ou de folha crescendo (as outras não contam como sinal)
VAGA_RELEVANTE = {"financeiro", "financeira", "fiscal", "pessoal", "dp", "contabil", "faturamento", "administrativo", "administrativa", "folha", "tributario"}
CITACAO = {"setor_prioritario": "icp.md › Setores prioritários", "setor_secundario": "icp.md › Setores secundários", "setor_fora": "icp.md › Fora do ICP",
           "porte": "icp.md › Porte ideal", "decisor": "icp.md › Decisores", "sinais": "icp.md › Sinais de compra",
           "exclusao": "icp.md › Concorrentes e exclusões", "faixas": "icp.md › Faixas de potencial"}
FAIXAS = {"A": "Quente · contatar hoje", "B": "Morno · contatar na semana", "C": "Nutrição", "D": "Descartar"}
SENIORIDADE = {"c_level": "C-level/diretoria", "gestao": "gestão", "analista": "analista/especialista", "apoio": "apoio", "desconhecida": "cargo não identificado"}


def vaga_relevante(titulo: str) -> bool:
    return bool(set(palavras(titulo)) & VAGA_RELEVANTE)


def sinais_do_lead(lead: dict, sinais_empresa: list[dict], agora: datetime, validade_dias: int) -> list[dict]:
    """Junta sinais do próprio contato (página, webinar) e da empresa (vagas, notícias) ainda válidos."""
    limite = agora - timedelta(days=validade_dias)
    saida = []
    for s in lead.get("sinais_proprios", []):
        saida.append({**s, "pontos": PONTOS_SINAL.get(s["tipo"], 0)})
    for s in sinais_empresa:
        tipo = "vaga" if s["fonte"] == "vagas_publicas" else s["tipo"]
        if tipo == "vaga" and not vaga_relevante(s["titulo"]):
            continue
        saida.append({"tipo": tipo, "titulo": s["titulo"], "data": s["data"], "fonte": s["fonte"], "pontos": PONTOS_SINAL.get(tipo, 0)})
    saida = [s for s in saida if datetime.fromisoformat(s["data"]) >= limite and s["pontos"] > 0]
    # o mesmo tipo de sinal conta uma vez (a vaga mais recente, por exemplo)
    unicos: dict[str, dict] = {}
    for s in sorted(saida, key=lambda s: s["data"]):
        unicos[s["tipo"]] = s
    if "webinar_presenca" in unicos:  # inscrição só conta quando não houve presença
        unicos.pop("webinar_inscricao", None)
    return sorted(unicos.values(), key=lambda s: (-s["pontos"], s["data"]))


def faixa(nota: int, cfg) -> str:
    return "A" if nota >= cfg.faixa_a else "B" if nota >= cfg.faixa_b else "C" if nota >= cfg.faixa_c else "D"


def descrever_sinal(s: dict) -> str:
    if s["tipo"] == "vaga":
        return f"vaga aberta: {s['titulo']}"
    if s["fonte"] == "noticias":
        return s["titulo"]
    return ROTULO_SINAL.get(s["tipo"], s["tipo"])


def qualificar(lead: dict, sinais_empresa: list[dict], cfg, agora: datetime) -> dict:
    """Devolve nota, faixa, componentes (com citação do ICP), sinais considerados e motivo em uma frase."""
    grupo = lead.get("setor_grupo", "desconhecido")
    comp = []
    if grupo == "concorrente":
        return {"nota": 0, "faixa": "D", "bloqueio": "concorrente", "sinais": [], "componentes": [
            {"criterio": "Exclusão", "pontos": 0, "max": 100, "motivo": "concorrente direto (escritório de contabilidade)", "fonte": CITACAO["exclusao"]}],
            "motivo": "Concorrente direto: descartado sem mensagem, conforme o ICP."}

    p_setor = PONTOS_SETOR.get(grupo, 0)
    cit_setor = CITACAO["setor_prioritario" if grupo == "prioritario" else "setor_secundario" if grupo == "secundario" else "setor_fora"]
    motivo_setor = {"prioritario": "setor prioritário", "secundario": "setor secundário", "fora": "setor fora do ICP",
                    "desconhecido": "empresa não encontrada nos dados abertos"}[grupo]
    comp.append({"criterio": "Setor", "pontos": p_setor, "max": 25, "motivo": f"{lead.get('setor') or '—'} · {motivo_setor}", "fonte": cit_setor})

    f = lead.get("funcionarios") or 0
    p_porte = 20 if 5 <= f <= 49 else 10 if 2 <= f <= 4 or 50 <= f <= 149 else 6 if f >= 150 else 0
    comp.append({"criterio": "Porte", "pontos": p_porte, "max": 20, "motivo": f"{f} funcionários" if f else "porte desconhecido", "fonte": CITACAO["porte"]})

    sen, area = lead.get("senioridade", "desconhecida"), lead.get("area", "geral")
    p_dec = PONTOS_DECISOR.get(sen, 7)
    if area == "periférica":
        p_dec //= 2
    comp.append({"criterio": "Decisor", "pontos": p_dec, "max": 20,
                 "motivo": f"{lead.get('cargo') or '—'} · {SENIORIDADE.get(sen, sen)}" + (" · área de marketing/comercial (metade)" if area == "periférica" else ""),
                 "fonte": CITACAO["decisor"]})

    sinais = sinais_do_lead(lead, sinais_empresa, agora, cfg.sinal_validade_dias)
    p_sin = min(TETO_SINAIS, sum(s["pontos"] for s in sinais))
    comp.append({"criterio": "Sinais de compra", "pontos": p_sin, "max": TETO_SINAIS,
                 "motivo": "; ".join(f"{descrever_sinal(s)} (+{s['pontos']})" for s in sinais) or "nenhum sinal recente", "fonte": CITACAO["sinais"]})

    nota = p_setor + p_porte + p_dec + p_sin
    fx = faixa(nota, cfg)
    corte = None
    inbound = any(fo in ("formulario_site", "webinar") for fo in lead.get("fontes_nomes", []))
    if sen == "apoio" and not sinais:
        fx, corte = "D", "contato sem poder de decisão e sem sinal de compra"
    elif grupo == "fora" and not inbound:
        fx, corte = "D", "setor fora do ICP e não veio por conta própria"
    elif grupo == "fora" and fx in ("A", "B"):
        fx, corte = "C", "setor fora do ICP: só nutrição"
    if corte:
        teto = (cfg.faixa_c if fx == "D" else cfg.faixa_b) - 1
        ajuste = min(0, teto - nota)
        nota += ajuste
        comp.append({"criterio": "Corte do ICP", "pontos": ajuste, "max": 0, "motivo": corte,
                     "fonte": CITACAO["decisor"] if sen == "apoio" else CITACAO["setor_fora"]})

    partes = [lead.get("cargo") or "Contato", f"em {lead.get('empresa') or 'empresa não identificada'}"]
    if lead.get("setor"):
        partes.append(f"({lead['setor'].split(' (')[0].lower()}, {f} func.)" if f else f"({lead['setor'].lower()})")
    frase = " ".join(partes)
    if sinais:
        frase += ": " + ", ".join(descrever_sinal(s) for s in sinais[:3])
    elif corte:
        frase += f": {corte}"
    else:
        frase += ": bom fit, sem sinal de compra recente"
    return {"nota": nota, "faixa": fx, "bloqueio": None, "sinais": sinais, "componentes": comp, "motivo": frase + "."}
