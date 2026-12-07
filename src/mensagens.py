"""
Mensagem personalizada sugerida (o vendedor aprova; o sistema nunca envia sozinho).

- Abertura: o sinal real mais forte do lead (vaga, notícia, página visitada, webinar).
- Corpo: frases extraídas, sem reescrever, da oferta e do case do setor recuperados pelo RAG,
  com a citação guardada junto da mensagem.
- Canal pela base legal: e-mail só com consentimento e e-mail corporativo; perfil público recebe
  nota de conexão do LinkedIn (até 300 caracteres) e roteiro de ligação para o telefone comercial.
- `validar()` é o guardrail: opt-out presente no e-mail, nenhum número que não esteja no case,
  na oferta ou no sinal, frases da base iguais às da fonte, empresa citada, limite do LinkedIn,
  nada de promessa proibida e nenhum marcador de template sobrando.
"""

from __future__ import annotations

import os
import re

from src.qualificacao import descrever_sinal

OPT_OUT = "Se preferir não receber contatos da Vértice, responda SAIR e removemos seus dados da nossa lista."
PROIBIDAS = ("garantido", "garantia de", "100% de", "grátis", "gratuito", "imperdível", "última chance", "sem risco")
PERGUNTA = {"Automação de BPO financeiro": "como são feitos hoje a conciliação bancária e o fechamento mensal",
            "Torre de controle logística": "como vocês acompanham hoje os atrasos e as ocorrências de entrega",
            "Gestão de contratos de facilities": "como vocês medem hoje a margem de cada contrato",
            "Operação de consultoria": "como vocês fazem hoje o apontamento de horas e o faturamento dos projetos",
            "Dados e BI gerenciado": "como os indicadores chegam hoje à diretoria",
            "Integração com ERP": "como está o plano de migração para o ERP novo"}
OBJECAO_POR_CONTEXTO = [  # (condição, seção de objecoes.md) — a resposta vem da base, com citação
    (lambda lead, tipos: tipos & {"troca_erp", "expansao", "nova_filial", "investimento"}, "Agora não é o momento"),
    (lambda lead, tipos: (lead.get("funcionarios") or 0) < 100, "Não temos equipe de TI"),
    (lambda lead, tipos: lead.get("area") in ("financeiro", "tecnologia"), "Já temos ERP"),
    (lambda lead, tipos: True, "Preço"),
]


def vendedor() -> str:
    return os.getenv("VENDEDOR_NOME", "Lia Torres")


def abertura(lead: dict, sinal: dict | None, sinais: list[dict] | None = None) -> str:
    """Frase de abertura pelo sinal mais forte; se ele for do contato (site, webinar), cita também o da empresa."""
    emp = lead.get("empresa") or "sua empresa"
    frase = _abertura(lead, sinal, emp)
    if sinal and sinal["fonte"] in ("formulario_site", "webinar"):
        da_empresa = next((s for s in sinais or [] if s["fonte"] in ("vagas_publicas", "noticias")), None)
        if da_empresa:
            extra = _abertura(lead, da_empresa, emp)
            frase += " " + extra.replace("Vi que a", "Vi também que a", 1).replace("Vi a notícia", "Vi também a notícia", 1)
    return frase


def _abertura(lead: dict, sinal: dict | None, emp: str) -> str:
    if not sinal:
        return f"Acompanho empresas de {(lead.get('setor') or 'serviços B2B').split(' (')[0].lower()} e a {emp} chamou minha atenção."
    t = sinal["tipo"]
    return {
        "precos": "Vi que você conferiu os planos da Vértice no nosso site.",
        "calculadora-roi": "Vi que você simulou o retorno na nossa calculadora de ROI.",
        "contato": "Obrigado pelo pedido de contato no nosso site.",
        "ebook-automacao-bpo": "Obrigado por baixar o nosso e-book de automação de BPO.",
        "webinar_presenca": "Obrigado por participar do nosso webinar sobre automação de BPO e operações com IA.",
        "webinar_inscricao": "Vi sua inscrição no nosso webinar sobre automação de BPO e operações com IA.",
        "vaga": f"Vi que a {emp} abriu vaga para {sinal['titulo']}.",
        "troca_erp": f"Vi a notícia de que a {emp} iniciou a troca de ERP.",
    }.get(t, f"Vi a notícia: {sinal['titulo']}.")


def escolher_conteudo(lead: dict, base) -> dict:
    """RAG: oferta pelo contexto do lead (sinais + setor + área) e case pelo setor."""
    tipos = {s["tipo"] for s in lead.get("sinais", [])}
    consulta = " ".join([lead.get("setor") or "", lead.get("area") or ""] + [s["titulo"] for s in lead.get("sinais", []) if s["tipo"] == "vaga"])
    if "troca_erp" in tipos:
        consulta = "integração ERP troca " + consulta
    oferta = (base.buscar(consulta, arquivo="oferta.md", top_k=1) or base.buscar("dados BI indicadores", arquivo="oferta.md", top_k=1))[0]
    case = base.buscar(f"case {lead.get('setor') or ''}", arquivo="cases.md", top_k=1)
    sec_obj = next(sec for cond, sec in OBJECAO_POR_CONTEXTO if cond(lead, tipos))
    objecao = base.trecho(f"objecoes.md › {sec_obj}")
    return {"oferta": oferta, "case": case[0] if case else None,
            "objecao": {"citacao": objecao.citacao, "titulo": objecao.titulo, "texto": objecao.texto} if objecao else None}


def montar(lead: dict, base, cfg) -> dict:
    """Mensagem do modelo determinístico (sempre disponível, sem custo)."""
    c = escolher_conteudo(lead, base)
    sinais = lead.get("sinais", [])
    principal = sinais[0] if sinais else None
    nome = lead.get("primeiro_nome") or "tudo bem"
    emp = lead.get("empresa") or "sua empresa"
    frases_oferta = base.frases(c["oferta"]["citacao"])
    frase_case = base.frases(c["case"]["citacao"])[0] if c["case"] else ""
    fontes = [c["oferta"]["citacao"]] + ([c["case"]["citacao"]] if c["case"] else [])
    abre = abertura(lead, principal, sinais)
    email = None
    if "email" in lead.get("canais", []):
        corpo = "\n\n".join(p for p in [
            f"Olá, {nome}, tudo bem?",
            f"{abre} {' '.join(frases_oferta)}",
            (f"Um exemplo: {frase_case[0].lower()}{frase_case[1:]}" if frase_case else ""),
            f"Faz sentido conversarmos 20 minutos nesta semana para ver se isso se aplica à {emp}?",
            f"{vendedor()} · Vértice Automação",
            OPT_OUT,
        ] if p)
        email = {"assunto": f"{emp} · {c['oferta']['titulo']}", "corpo": corpo}
    tema = c["oferta"]["titulo"][0].lower() + c["oferta"]["titulo"][1:]
    linkedin = None
    if "linkedin" in lead.get("canais", []):
        curta = abre if len(abre) < 110 else f"Vi a novidade da {emp}."
        linkedin = f"Olá, {nome}! {curta} Trabalho com {tema} para empresas como a {emp}. Posso te mandar um case curto?"
        if len(linkedin) > cfg.limite_linkedin:
            linkedin = f"Olá, {nome}! Trabalho com {tema} para empresas como a {emp}. Posso te mandar um case curto?"
    roteiro = [f"Abertura: {abre}", f"Diagnóstico: na {emp}, {PERGUNTA.get(c['oferta']['titulo'], 'como esse processo funciona hoje')}? Quanto disso ainda é manual?"]
    if frase_case:
        roteiro.append(f"Prova: {frase_case}")
    roteiro.append("Próximo passo: propor uma conversa de 20 minutos com quem decide.")
    canais = lead.get("canais", [])
    principal_canal = next((c for c in ("email", "linkedin", "telefone", "telefone_comercial") if c in canais), None)
    return {"canal_principal": principal_canal, "email": email, "linkedin": linkedin, "roteiro_ligacao": roteiro,
            "fontes": fontes, "frases_base": frases_oferta + ([frase_case] if frase_case else []), "gerada_por": "modelo", "conteudo": c}


def numeros(texto: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", texto or ""))


def validar(msg: dict, lead: dict, base, cfg) -> list[str]:
    """Guardrails da mensagem. Lista vazia = aprovada para ir à fila do vendedor."""
    problemas = []
    textos = [msg.get("linkedin") or ""] + msg.get("roteiro_ligacao", []) + ([msg["email"]["assunto"], msg["email"]["corpo"]] if msg.get("email") else [])
    tudo = "\n".join(textos)
    permitidos = {"20"}  # "20 minutos" da chamada para ação
    for cit in msg.get("fontes", []):
        t = base.trecho(cit)
        permitidos |= numeros(t.texto if t else "")
    for s in lead.get("sinais", []):
        permitidos |= numeros(s.get("titulo", ""))
    permitidos |= numeros(lead.get("empresa") or "")
    inventados = numeros(tudo) - permitidos
    if inventados:
        problemas.append(f"número sem fonte: {', '.join(sorted(inventados))}")
    if msg.get("email"):
        if OPT_OUT not in msg["email"]["corpo"]:
            problemas.append("e-mail sem opção de opt-out")
        if "email" not in lead.get("canais", []):
            problemas.append("e-mail sem consentimento ou e-mail não corporativo")
        if len(msg["email"]["corpo"]) > 1500:
            problemas.append("e-mail longo demais")
    if not msg.get("canal_principal"):
        problemas.append("nenhum canal permitido pela base legal")
    if len(msg.get("linkedin") or "") > cfg.limite_linkedin:
        problemas.append(f"nota do LinkedIn acima de {cfg.limite_linkedin} caracteres")
    if lead.get("empresa") and lead["empresa"] not in tudo:
        problemas.append("mensagem não cita a empresa do lead")
    if re.search(r"[{}]|\bNone\b|\bnull\b", tudo):
        problemas.append("marcador de template sobrando")
    if any(p in tudo.lower() for p in PROIBIDAS):
        problemas.append("promessa proibida")
    for frase in msg.get("frases_base", []):
        if not any(frase in (base.trecho(c).texto if base.trecho(c) else "") for c in msg.get("fontes", [])):
            problemas.append("frase da base alterada ou sem fonte")
            break
    if msg.get("gerada_por") == "claude" and msg.get("email") and not base.fundamentada(re.split(r"(?<=[.!?])\s+", msg["email"]["corpo"]), msg["fontes"], 0.35):
        problemas.append("texto do Claude pouco fundamentado na oferta e no case citados")
    return problemas


def gerar(lead: dict, base, cfg, redator=None) -> dict:
    """Modelo determinístico; com Claude habilitado, ele reescreve e o texto passa pelos mesmos guardrails."""
    msg = montar(lead, base, cfg)
    if redator is not None:
        try:
            ia = redator.escrever(lead, msg)
            candidata = {**msg, **ia, "gerada_por": "claude", "frases_base": []}
            problemas = validar(candidata, lead, base, cfg)
            if not problemas:
                msg = candidata
            else:
                msg["aviso"] = "mensagem do Claude reprovada nos guardrails (" + "; ".join(problemas) + "): mantida a do modelo"
        except Exception as erro:  # noqa: BLE001
            msg["aviso"] = f"Claude indisponível ({type(erro).__name__}): mantida a mensagem do modelo"
    msg["problemas"] = validar(msg, lead, base, cfg)
    msg["valida"] = not msg["problemas"]
    msg.pop("conteudo", None)
    return msg


def analise(lead: dict, base) -> dict:
    """Resumo para o vendedor: por que agora, ângulo de abordagem e objeção provável (com fontes)."""
    c = escolher_conteudo(lead, base)
    sinais = lead.get("sinais", [])
    return {
        "por_que_agora": "; ".join(descrever_sinal(s) for s in sinais[:3]) or "sem sinal recente: abordar pelo fit de setor e porte",
        "abordagem": {"titulo": c["oferta"]["titulo"], "texto": c["oferta"]["texto"], "fonte": c["oferta"]["citacao"]},
        "case": {"titulo": c["case"]["titulo"], "texto": c["case"]["texto"], "fonte": c["case"]["citacao"]} if c["case"] else None,
        "objecao": {"titulo": c["objecao"]["titulo"], "resposta": c["objecao"]["texto"], "fonte": c["objecao"]["citacao"]} if c["objecao"] else None,
    }
