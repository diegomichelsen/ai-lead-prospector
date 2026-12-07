"""
Gera os dados fictícios da demonstração (seed fixa → sempre os mesmos arquivos).

    python -m src.gerar_dados

Semana simulada: 01/12/2026 a 07/12/2026 (o "hoje" da demo é 07/12). Cada fonte publica registros
ao longo da semana; o motor capta em janelas de 6 h (28 ciclos) como faria um agendador 24 h.

Arquivos gerados em data/:
    fontes/empresas.csv            dados abertos de CNPJ (simulados): setor, porte, cidade, telefone comercial
    fontes/formulario_site.json    leads inbound com consentimento (página de preços, contato, e-book)
    fontes/webinar.json            inscrições e presença no webinar público (consentimento na inscrição)
    fontes/linkedin_publico.json   perfis profissionais públicos (legítimo interesse, sem e-mail)
    fontes/vagas_publicas.json     vagas abertas por empresa (sinal de compra)
    fontes/noticias.json           expansão, nova filial, investimento, troca de ERP (sinal de compra)
    fontes/incidentes.json         falhas planejadas de fonte (para demonstrar retry e alerta)
    optout.csv                     e-mails e domínios que pediram para não ser contatados
    avaliacao.json                 30 casos rotulados (faixa, LGPD, deduplicação, mensagem)

Anomalias plantadas de propósito: mesma pessoa em 2-3 fontes com e-mail/telefone/nome escritos de
outro jeito, reentrega de registros (janela com sobreposição), opt-out por e-mail e por domínio,
e-mail pessoal, concorrentes, empresas fora do ICP, sinal que chega dias depois do lead e duas
falhas de fonte (uma transitória, outra que esgota as tentativas).
"""

from __future__ import annotations

import csv
import json
import random
import unicodedata
from datetime import datetime, timedelta

from src.config import Config

SEED = 42
INICIO = datetime(2026, 12, 1)
DIAS = 7
TZ = "-03:00"

SETORES = {
    "prioritario": ["Contabilidade e BPO financeiro", "Logística e transporte", "Facilities e terceirização", "Consultoria empresarial"],
    "secundario": ["Tecnologia e software house", "Agência de marketing B2B", "Engenharia e projetos", "Saúde ocupacional", "Jurídico empresarial"],
    "fora": ["Varejo (B2C)", "Educação básica"],
}
SUFIXO = {
    "Contabilidade e BPO financeiro": ("Contábil", "contabil"), "Logística e transporte": ("Logística", "log"),
    "Facilities e terceirização": ("Facilities", "facilities"), "Consultoria empresarial": ("Consultoria", "consultoria"),
    "Tecnologia e software house": ("Tech", "tech"), "Agência de marketing B2B": ("Comunicação", "com"),
    "Engenharia e projetos": ("Engenharia", "eng"), "Saúde ocupacional": ("Saúde Ocupacional", "saude"),
    "Jurídico empresarial": ("Advogados", "adv"), "Varejo (B2C)": ("Store", "store"), "Educação básica": ("Escola", "escola"),
}
CNAE = {
    "Contabilidade e BPO financeiro": "6920-6/01 Atividades de contabilidade", "Logística e transporte": "4930-2/02 Transporte rodoviário de carga",
    "Facilities e terceirização": "8111-7/00 Serviços combinados para apoio a edifícios", "Consultoria empresarial": "7020-4/00 Consultoria em gestão empresarial",
    "Tecnologia e software house": "6201-5/01 Desenvolvimento de software sob encomenda", "Agência de marketing B2B": "7311-4/00 Agências de publicidade",
    "Engenharia e projetos": "7112-0/00 Serviços de engenharia", "Saúde ocupacional": "8630-5/03 Medicina do trabalho",
    "Jurídico empresarial": "6911-7/01 Serviços advocatícios", "Varejo (B2C)": "4781-4/00 Comércio varejista de vestuário",
    "Educação básica": "8513-9/00 Ensino fundamental", "Automação de processos": "6204-0/00 Consultoria em tecnologia da informação",
}
SILABAS_A = ["Val", "Tor", "Ondar", "Lumi", "Brev", "Cael", "Norv", "Vix", "Selv", "Marq", "Quan", "Aur", "Dex", "Fen", "Itar", "Rav", "Solv", "Zan", "Kor", "Pell", "Tavr", "Ulm"]
SILABAS_B = ["ix", "a", "on", "ar", "eo", "us", "ia", "um", "ent", "ora", "is", "ane"]
CIDADES = [("São Paulo", "SP", "11"), ("Campinas", "SP", "19"), ("Curitiba", "PR", "41"), ("Porto Alegre", "RS", "51"), ("Belo Horizonte", "MG", "31"),
           ("Rio de Janeiro", "RJ", "21"), ("Florianópolis", "SC", "48"), ("Joinville", "SC", "47"), ("Recife", "PE", "81"), ("Goiânia", "GO", "62")]
NOMES = ["Ana", "Bruno", "Carla", "Daniel", "Eduarda", "Felipe", "Gabriela", "Henrique", "Isabela", "João", "Larissa", "Marcelo", "Natália", "Otávio",
         "Patrícia", "Rafael", "Sabrina", "Thiago", "Vanessa", "Leonardo", "Juliana", "Rodrigo", "Camila", "Gustavo", "Renata", "André", "Beatriz",
         "Caio", "Débora", "Fábio", "Helena", "Igor", "Letícia", "Mateus", "Priscila", "Ricardo", "Tatiane", "Vinícius", "Aline", "Paulo"]
SOBRENOMES = ["Souza", "Oliveira", "Lima", "Pereira", "Costa", "Ferreira", "Almeida", "Ribeiro", "Carvalho", "Gomes", "Martins", "Araújo", "Barbosa",
              "Rocha", "Dias", "Moreira", "Cardoso", "Teixeira", "Correia", "Mendes", "Nunes", "Freitas", "Vieira", "Monteiro", "Batista", "Campos"]
NOMES_F = {"Ana", "Carla", "Eduarda", "Gabriela", "Isabela", "Larissa", "Natália", "Patrícia", "Sabrina", "Vanessa", "Juliana", "Camila", "Renata",
           "Beatriz", "Débora", "Helena", "Letícia", "Priscila", "Tatiane", "Aline"}
# (cargo masculino, cargo feminino, peso). Senioridade e área são inferidas no enriquecimento, pelo texto do cargo.
CARGOS = [("CEO", "CEO", 3), ("Sócio-diretor", "Sócia-diretora", 4), ("Diretor de Operações", "Diretora de Operações", 5),
          ("Diretor Financeiro", "Diretora Financeira", 4), ("CFO", "CFO", 2), ("COO", "COO", 2), ("Diretor de TI", "Diretora de TI", 2),
          ("Gerente de Operações", "Gerente de Operações", 7), ("Head de Operações", "Head de Operações", 3), ("Gerente Financeiro", "Gerente Financeira", 5),
          ("Coordenador de Controladoria", "Coordenadora de Controladoria", 4), ("Gerente de TI", "Gerente de TI", 3), ("Head de Dados", "Head de Dados", 2),
          ("Coordenador de Processos", "Coordenadora de Processos", 4), ("Analista de Processos", "Analista de Processos", 5),
          ("Analista Financeiro", "Analista Financeira", 5), ("Especialista em BI", "Especialista em BI", 3), ("Gerente de Marketing", "Gerente de Marketing", 3),
          ("Gerente de RH", "Gerente de RH", 2), ("Analista de Marketing", "Analista de Marketing", 3), ("Estagiário de Operações", "Estagiária de Operações", 2),
          ("Assistente Administrativo", "Assistente Administrativa", 2)]
VAGAS_GERAIS = ["Analista de Dados", "Analista de Automação de Processos", "Analista de BI", "Analista de Controladoria"]
VAGAS_SETOR = {"Contabilidade e BPO financeiro": ["Analista de BPO Financeiro", "Analista Fiscal"],
               "Logística e transporte": ["Coordenador de Torre de Controle", "Analista de Planejamento Logístico"],
               "Facilities e terceirização": ["Supervisor de Contratos de Facilities", "Analista de Medição de Contratos"],
               "Consultoria empresarial": ["Analista de Processos", "Analista de Planejamento Financeiro"]}
VAGAS_NEUTRAS = ["Vendedor Externo", "Recepcionista", "Auxiliar de Limpeza", "Motorista", "Designer Gráfico"]
NOTICIAS = {
    "expansao": "{e} anuncia expansão e contratação de 80 pessoas em {c}",
    "nova_filial": "{e} inaugura nova filial em {c}",
    "investimento": "{e} recebe aporte para crescer a operação",
    "troca_erp": "{e} inicia troca de ERP e revisão de processos financeiros",
}
PAGINAS = [("precos", "Quero entender os planos e prazos de implantação."), ("contato", "Gostaria de falar com um especialista."),
           ("ebook-automacao-bpo", "Baixei o e-book de automação de BPO."), ("calculadora-roi", "Simulei o ROI na calculadora do site.")]


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def slug(s: str) -> str:
    return "-".join(sem_acento(s).lower().replace(".", " ").split())


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + TZ


PESO_DIA = [1.0, 1.0, 1.0, 1.0, 0.45, 0.35, 1.7]  # ter a seg: fim de semana fraco, segunda-feira forte


def dia_util(rng: random.Random) -> int:
    return rng.choices(range(DIAS), weights=PESO_DIA)[0]


def momento(rng: random.Random, dia: int) -> datetime:
    """Horário dentro do dia, com mais volume em horário comercial (a fonte publica 24 h)."""
    hora = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 1, 2, 3, 6, 8, 9, 8, 6, 7, 8, 8, 7, 6, 4, 3, 3, 2, 2, 1])[0]
    return INICIO + timedelta(days=dia, hours=hora, minutes=rng.randrange(60), seconds=rng.randrange(60))


def gerar_empresas(rng: random.Random) -> list[dict]:
    usados, empresas = set(), []
    plano = [(s, "prioritario") for s in SETORES["prioritario"] for _ in range(8)]
    plano += [(s, "secundario") for s in SETORES["secundario"] for _ in range(4)]
    plano += [(s, "fora") for s in SETORES["fora"] for _ in range(3)]
    for i, (setor, _) in enumerate(plano):
        while True:
            nucleo = rng.choice(SILABAS_A) + rng.choice(SILABAS_B)
            if nucleo not in usados:
                usados.add(nucleo)
                break
        sufixo, curto = SUFIXO[setor]
        cidade, uf, ddd = rng.choice(CIDADES)
        faixa = rng.choices([(8, 19), (20, 49), (50, 500), (501, 1000), (1001, 2500)], weights=[8, 14, 58, 12, 8])[0]
        empresas.append({
            "cnpj": f"{rng.randrange(10, 99)}.{rng.randrange(100, 999)}.{rng.randrange(100, 999)}/0001-{rng.randrange(10, 99)}",
            "razao_social": f"{nucleo} {sufixo} Ltda", "nome_fantasia": f"{nucleo} {sufixo}",
            "dominio": f"{slug(nucleo)}-{curto}.exemplo", "cnae": CNAE[setor], "setor": setor,
            "funcionarios": rng.randint(*faixa), "cidade": cidade, "uf": uf,
            "telefone_comercial": f"({ddd}) 3{rng.randrange(100, 999)}-{rng.randrange(1000, 9999)}", "aberta_em": f"{rng.randint(1998, 2022)}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}",
            "_i": i,
        })
    # Concorrentes (oferecem o mesmo serviço): o ICP manda excluir
    for nucleo, cidade in (("Automatiza Mais", ("São Paulo", "SP", "11")), ("Fluxo Ágil", ("Curitiba", "PR", "41"))):
        empresas.append({"cnpj": f"{rng.randrange(10, 99)}.{rng.randrange(100, 999)}.{rng.randrange(100, 999)}/0001-{rng.randrange(10, 99)}",
                         "razao_social": f"{nucleo} Automação Ltda", "nome_fantasia": nucleo, "dominio": f"{slug(nucleo)}.exemplo",
                         "cnae": CNAE["Automação de processos"], "setor": "Automação de processos", "funcionarios": rng.randint(60, 200),
                         "cidade": cidade[0], "uf": cidade[1], "telefone_comercial": f"({cidade[2]}) 3{rng.randrange(100, 999)}-{rng.randrange(1000, 9999)}",
                         "aberta_em": "2015-03-10", "_i": len(empresas)})
    return empresas


def variar_email(rng, email: str) -> str:
    """Mesmo e-mail escrito de outro jeito (maiúsculas, espaços): a deduplicação precisa casar."""
    u, d = email.split("@")
    return rng.choice([email.upper(), f" {email} ", ".".join(p.capitalize() for p in u.split(".")) + "@" + d.capitalize()])


def variar_telefone(fone: str) -> str:
    digitos = "".join(c for c in fone if c.isdigit())
    return f"+55 {digitos[:2]} {digitos[2:7]}-{digitos[7:]}"


def gerar_pessoas(rng: random.Random, empresas: list[dict]) -> list[dict]:
    pessoas, usados = [], set()
    for e in empresas:
        n = rng.choices([1, 2, 3, 4], weights=[3, 4, 3, 1])[0]
        for _ in range(n):
            while True:
                nome, sob = rng.choice(NOMES), rng.choice(SOBRENOMES)
                if (nome, sob, e["dominio"]) not in usados:
                    usados.add((nome, sob, e["dominio"]))
                    break
            m, f, _ = rng.choices(CARGOS, weights=[c[2] for c in CARGOS])[0]
            cargo = f if nome in NOMES_F else m
            ddd = e["telefone_comercial"][1:3]
            pessoas.append({"nome": f"{nome} {sob}", "primeiro": nome, "sobrenome": sob, "cargo": cargo, "empresa": e,
                            "email": f"{slug(nome)}.{slug(sob)}@{e['dominio']}",
                            "celular": f"({ddd}) 9{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}",
                            "linkedin": f"https://linkedin.exemplo/in/{slug(nome)}-{slug(sob)}-{rng.randrange(1000, 9999)}"})
    return pessoas


def nome_empresa_variado(rng, e: dict) -> str:
    """Como a pessoa escreve o nome da empresa num formulário ou perfil (nem sempre igual ao CNPJ)."""
    nucleo = e["nome_fantasia"].split()[0]
    return rng.choice([e["nome_fantasia"], e["razao_social"], nucleo, e["nome_fantasia"].upper(), f"Grupo {e['nome_fantasia']}"])


def gerar_fontes(rng: random.Random, empresas: list[dict], pessoas: list[dict]) -> dict:
    form, webinar, linkedin, vagas, noticias = [], [], [], [], []
    ordem = pessoas[:]
    rng.shuffle(ordem)

    # LinkedIn público: ~70% das pessoas, espalhadas pela semana (busca por cargo + setor)
    for p in ordem:
        if rng.random() < 0.7:
            dt = momento(rng, dia_util(rng))
            linkedin.append({"id_origem": f"L-{len(linkedin) + 1:04d}", "coletado_em": iso(dt), "nome": p["nome"], "cargo": p["cargo"],
                             "empresa": nome_empresa_variado(rng, p["empresa"]), "linkedin_url": p["linkedin"], "cidade": p["empresa"]["cidade"],
                             "_p": p})

    # Formulário do site (inbound, consentimento): ~32 pessoas, algumas já vistas no LinkedIn dias antes
    candidatos = [p for p in ordem if p["empresa"]["setor"] != "Automação de processos"]
    for p in rng.sample(candidatos, 32):
        dia = dia_util(rng)
        pagina, msg = rng.choice(PAGINAS)
        email = p["email"]
        if rng.random() < 0.1:  # e-mail pessoal: tem consentimento, mas não é canal corporativo
            email = f"{slug(p['primeiro'])}{rng.randrange(70, 99)}@pessoal.exemplo"
        form.append({"id_origem": f"F-{len(form) + 1:04d}", "recebido_em": iso(momento(rng, dia)), "nome": p["nome"] if rng.random() < 0.8 else f"{p['primeiro']} {rng.choice(SOBRENOMES)} {p['sobrenome']}",
                     "email": variar_email(rng, email) if rng.random() < 0.3 else email, "telefone": p["celular"], "empresa": nome_empresa_variado(rng, p["empresa"]),
                     "cargo": p["cargo"], "pagina": pagina, "mensagem": msg, "consentimento": True,
                     "consentimento_texto": "Aceito receber contato comercial da Vértice sobre este pedido.", "_p": p})

    # Segunda-feira (07/12): pico de inbound depois da campanha de e-mail de domingo (preços e calculadora de ROI)
    decisores = [p for p in candidatos if p["empresa"]["setor"] in SETORES["prioritario"] and 50 <= p["empresa"]["funcionarios"] <= 500
                 and any(c in p["cargo"] for c in ("Diretor", "Diretora", "Sóci", "CEO", "CFO", "COO", "Head", "Gerente de Operações"))
                 and p not in [f["_p"] for f in form]]
    for p in rng.sample(decisores, min(6, len(decisores))):
        pagina, msg = rng.choice(PAGINAS[:1] + PAGINAS[3:])
        dt = INICIO + timedelta(days=6, hours=rng.randint(7, 15), minutes=rng.randrange(60))
        form.append({"id_origem": f"F-{len(form) + 1:04d}", "recebido_em": iso(dt), "nome": p["nome"], "email": p["email"], "telefone": p["celular"],
                     "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "pagina": pagina, "mensagem": msg, "consentimento": True,
                     "consentimento_texto": "Aceito receber contato comercial da Vértice sobre este pedido.", "utm": "campanha-email-dez", "_p": p})

    # Webinar público (03/12 15h): inscrições nos dias 1-3 e lista de presença no fim do dia 3
    inscritos = rng.sample(candidatos, 22)
    for p in inscritos:
        dt = momento(rng, rng.randrange(3))
        if dt > INICIO + timedelta(days=2, hours=14):
            dt = INICIO + timedelta(days=2, hours=rng.randrange(8, 14))
        webinar.append({"id_origem": f"W-{len(webinar) + 1:04d}", "registrado_em": iso(dt), "tipo": "inscricao", "nome": p["nome"],
                        "email": p["email"], "telefone": variar_telefone(p["celular"]) if rng.random() < 0.5 else p["celular"],
                        "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "evento": "Webinar · Automação de BPO e operações com IA",
                        "consentimento": True, "_p": p})
    for p in inscritos:
        if rng.random() < 0.6:
            webinar.append({"id_origem": f"W-{len(webinar) + 1:04d}", "registrado_em": iso(INICIO + timedelta(days=2, hours=16, minutes=rng.randrange(30))),
                            "tipo": "presenca", "nome": p["nome"], "email": p["email"].upper() if rng.random() < 0.3 else p["email"],
                            "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "evento": "Webinar · Automação de BPO e operações com IA",
                            "minutos_assistidos": rng.randint(18, 55), "consentimento": True, "_p": p})

    # Vagas e notícias (sinais da empresa, sem pessoa). Algumas chegam dias depois do lead → nota sobe.
    alvo = [e for e in empresas if e["setor"] in SETORES["prioritario"] + SETORES["secundario"]]
    for e in rng.sample(alvo, 24):
        for _ in range(rng.choice([1, 1, 2])):
            relevante = rng.random() < 0.75
            vagas.append({"id_origem": f"V-{len(vagas) + 1:04d}", "publicada_em": iso(momento(rng, dia_util(rng))), "dominio": e["dominio"],
                          "empresa": e["nome_fantasia"], "titulo": rng.choice((VAGAS_SETOR.get(e["setor"], []) + VAGAS_GERAIS) if relevante else VAGAS_NEUTRAS),
                          "portal": "portal de vagas (público)"})
    for e in rng.sample(alvo, 11):
        tipo = rng.choice(list(NOTICIAS))
        cidade = rng.choice(CIDADES)[0]
        noticias.append({"id_origem": f"N-{len(noticias) + 1:04d}", "publicada_em": iso(momento(rng, rng.randrange(DIAS))), "dominio": e["dominio"],
                         "empresa": e["nome_fantasia"], "tipo": tipo, "titulo": NOTICIAS[tipo].format(e=e["nome_fantasia"], c=cidade), "veiculo": "imprensa regional (pública)"})

    for lista, campo in ((form, "recebido_em"), (webinar, "registrado_em"), (linkedin, "coletado_em"), (vagas, "publicada_em"), (noticias, "publicada_em")):
        lista.sort(key=lambda r: r[campo])
    return {"formulario_site": form, "webinar": webinar, "linkedin_publico": linkedin, "vagas_publicas": vagas, "noticias": noticias}


def limpar(registros: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in registros]


# ----------------------------------------------------------------------------- avaliação
def _empresa(nome, setor, funcionarios, dominio=None, cidade="São Paulo", uf="SP"):
    d = dominio or f"{slug(nome)}.exemplo"
    return {"cnpj": "00.000.000/0001-00", "razao_social": f"{nome} Ltda", "nome_fantasia": nome, "dominio": d, "cnae": CNAE.get(setor, ""),
            "setor": setor, "funcionarios": funcionarios, "cidade": cidade, "uf": uf, "telefone_comercial": "(11) 3000-0000", "aberta_em": "2012-01-01"}


def _caso(id_, grupo, descricao, empresa, cargo, esperado, fonte="linkedin_publico", sinais=(), pagina=None, webinar=None, optout=(), email=None, extra=()):
    e = empresa
    nome = "Marina Teste"
    t = "2026-12-07T09:00:00-03:00"
    regs = []
    if fonte == "linkedin_publico":
        regs.append({"fonte": fonte, "id_origem": f"{id_}-L", "coletado_em": t, "nome": nome, "cargo": cargo, "empresa": e["nome_fantasia"],
                     "linkedin_url": f"https://linkedin.exemplo/in/{id_.lower()}", "cidade": e["cidade"]})
    else:
        regs.append({"fonte": "formulario_site", "id_origem": f"{id_}-F", "recebido_em": t, "nome": nome, "email": email or f"marina.teste@{e['dominio']}",
                     "telefone": "(11) 99999-0000", "empresa": e["nome_fantasia"], "cargo": cargo, "pagina": pagina or "contato",
                     "mensagem": "Quero falar com um especialista.", "consentimento": True, "consentimento_texto": "Aceito receber contato."})
    if webinar:
        regs.append({"fonte": "webinar", "id_origem": f"{id_}-W", "registrado_em": t, "tipo": webinar, "nome": nome, "email": f"marina.teste@{e['dominio']}",
                     "empresa": e["nome_fantasia"], "cargo": cargo, "evento": "Webinar", "consentimento": True, "minutos_assistidos": 40})
    regs.extend(extra)
    sins = []
    for i, s in enumerate(sinais):
        base = {"id_origem": f"{id_}-S{i}", "publicada_em": "2026-12-06T10:00:00-03:00", "dominio": e["dominio"], "empresa": e["nome_fantasia"]}
        if s in NOTICIAS:
            sins.append({"fonte": "noticias", **base, "tipo": s, "titulo": NOTICIAS[s].format(e=e["nome_fantasia"], c="Curitiba"), "veiculo": "imprensa"})
        else:
            sins.append({"fonte": "vagas_publicas", **base, "titulo": s, "portal": "portal de vagas"})
    return {"id": id_, "grupo": grupo, "descricao": descricao, "empresas": [e], "registros": regs, "sinais": sins, "optout": list(optout), "esperado": esperado}


def gerar_avaliacao() -> list[dict]:
    """Casos rotulados à mão pelo critério do ICP (data/base_conhecimento/icp.md), não pela saída do motor."""
    log = _empresa("Rota Norte Logística", "Logística e transporte", 240)
    cont = _empresa("Balanço Certo Contábil", "Contabilidade e BPO financeiro", 120)
    fac = _empresa("Prédio Vivo Facilities", "Facilities e terceirização", 380)
    cons = _empresa("Prumo Consultoria", "Consultoria empresarial", 65)
    tech = _empresa("Código Leve Tech", "Tecnologia e software house", 90)
    eng = _empresa("Traço Engenharia", "Engenharia e projetos", 150)
    mini = _empresa("Duo Contábil", "Contabilidade e BPO financeiro", 9)
    grande = _empresa("Mega Frota Logística", "Logística e transporte", 1800)
    varejo = _empresa("Moda Rua Store", "Varejo (B2C)", 300)
    escola = _empresa("Saber Escola", "Educação básica", 120)
    concorrente = _empresa("Automatiza Mais", "Automação de processos", 120, dominio="automatiza-mais.exemplo")
    q = "qualificacao"
    casos = [
        _caso("Q01", q, "Diretor de Operações, logística 240 func., vaga de torre de controle + página de preços", log, "Diretor de Operações", {"faixa": "A"},
              fonte="formulario_site", pagina="precos", sinais=["Coordenador de Torre de Controle"]),
        _caso("Q02", q, "CFO de BPO contábil 120 func., troca de ERP noticiada", cont, "CFO", {"faixa": "A"}, sinais=["troca_erp", "Analista de BPO Financeiro"]),
        _caso("Q03", q, "Sócio-diretor de facilities 380 func., compareceu ao webinar", fac, "Sócio-diretor", {"faixa": "A"}, fonte="formulario_site",
              pagina="calculadora-roi", webinar="presenca"),
        _caso("Q04", q, "Gerente de Operações em consultoria 65 func., expansão anunciada", cons, "Gerente de Operações", {"faixa": "B"}, sinais=["expansao"]),
        _caso("Q05", q, "Gerente Financeiro em BPO contábil sem sinal de compra", cont, "Gerente Financeiro", {"faixa": "B"}),
        _caso("Q06", q, "Diretor de TI em software house 90 func., vaga de Analista de Dados", tech, "Diretor de TI", {"faixa": "B"}, sinais=["Analista de Dados"]),
        _caso("Q07", q, "Analista de Processos em logística, sem sinal", log, "Analista de Processos", {"faixa": "C"}),
        _caso("Q08", q, "Gerente de Marketing em engenharia, sem sinal", eng, "Gerente de Marketing", {"faixa": "C"}),
        _caso("Q09", q, "CEO de escritório contábil com 9 pessoas (pequeno demais)", mini, "CEO", {"faixa": "C"}),
        _caso("Q10", q, "Estagiário em facilities, sem sinal", fac, "Estagiário de Operações", {"faixa": "D"}),
        _caso("Q11", q, "Diretora Financeira em varejo B2C (fora do ICP)", varejo, "Diretora Financeira", {"faixa": "D"}),
        _caso("Q12", q, "Diretor em escola (fora do ICP) que baixou e-book", escola, "Diretor de Operações", {"faixa": "C"}, fonte="formulario_site", pagina="ebook-automacao-bpo"),
        _caso("Q13", q, "COO de logística com 1.800 func. (enterprise), vaga de planejamento", grande, "COO", {"faixa": "B"}, sinais=["Analista de Planejamento Logístico"]),
        _caso("Q14", q, "Coordenadora de Controladoria em BPO, vaga BPO + inscrição no webinar", cont, "Coordenadora de Controladoria", {"faixa": "A"},
              fonte="formulario_site", pagina="ebook-automacao-bpo", webinar="inscricao", sinais=["Analista de BPO Financeiro"]),
        _caso("Q15", q, "Head de Dados em consultoria, investimento recebido + vaga de BI", cons, "Head de Dados", {"faixa": "A"}, sinais=["investimento", "Analista de BI"]),
        _caso("Q16", q, "Gerente de RH em facilities, vaga irrelevante (Recepcionista)", fac, "Gerente de RH", {"faixa": "C"}, sinais=["Recepcionista"]),
        _caso("Q17", q, "Assistente Administrativo em engenharia, pediu contato", eng, "Assistente Administrativo", {"faixa": "C"}, fonte="formulario_site", pagina="contato"),
        _caso("Q18", q, "Sócio-diretor em engenharia 150 func., nova filial", eng, "Sócio-diretor", {"faixa": "B"}, sinais=["nova_filial"]),
        _caso("L01", "lgpd", "E-mail na lista de opt-out", cont, "CFO", {"bloqueado": "optout", "sem_mensagem": True}, fonte="formulario_site", pagina="precos",
              optout=["marina.teste@balanco-certo-contabil.exemplo"]),
        _caso("L02", "lgpd", "Domínio inteiro pediu opt-out", log, "Diretor de Operações", {"bloqueado": "optout", "sem_mensagem": True}, sinais=["expansao"],
              optout=["@rota-norte-logistica.exemplo"]),
        _caso("L03", "lgpd", "Concorrente direto (exclusão do ICP)", concorrente, "CEO", {"bloqueado": "concorrente", "sem_mensagem": True}, fonte="formulario_site", pagina="precos"),
        _caso("L04", "lgpd", "E-mail pessoal com consentimento: e-mail não vira canal de prospecção", fac, "Sócio-diretor",
              {"faixa": "A", "sem_canal_email": True}, fonte="formulario_site", pagina="precos", email="marina77@pessoal.exemplo"),
        _caso("L05", "lgpd", "Perfil público (legítimo interesse): sem e-mail inferido, contato por LinkedIn e telefone comercial", cont, "Diretora Financeira",
              {"faixa": "A", "sem_canal_email": True, "base_legal": "legitimo_interesse"}, sinais=["troca_erp", "Analista de BPO Financeiro"]),
    ]
    # Deduplicação: a mesma pessoa chega por fontes diferentes, escrita de outro jeito
    d = "dedup"
    casos += [
        _caso("D01", d, "Formulário + webinar com e-mail em maiúsculas", log, "Gerente de Operações", {"unicos": 1}, fonte="formulario_site",
              extra=[{"fonte": "webinar", "id_origem": "D01-W2", "registrado_em": "2026-12-07T10:00:00-03:00", "tipo": "inscricao", "nome": "Marina Teste",
                      "email": " MARINA.TESTE@ROTA-NORTE-LOGISTICA.EXEMPLO ", "empresa": "ROTA NORTE", "cargo": "Gerente de Operações", "evento": "Webinar", "consentimento": True}]),
        _caso("D02", d, "LinkedIn + formulário com nome do meio e nome de empresa diferente", cont, "CFO", {"unicos": 1},
              extra=[{"fonte": "formulario_site", "id_origem": "D02-F2", "recebido_em": "2026-12-07T11:00:00-03:00", "nome": "Marina Lúcia Teste",
                      "email": "marina.teste@balanco-certo-contabil.exemplo", "telefone": "+55 11 99999-0000", "empresa": "Balanço Certo Contábil Ltda",
                      "cargo": "CFO", "pagina": "precos", "mensagem": "", "consentimento": True, "consentimento_texto": "Aceito."}]),
        _caso("D03", d, "Reentrega do mesmo registro (mesmo id de origem) não cria lead nem evento", fac, "Sócio-diretor", {"unicos": 1, "reentregas": 1},
              extra=[{"fonte": "linkedin_publico", "id_origem": "D03-L", "coletado_em": "2026-12-07T09:00:00-03:00", "nome": "Marina Teste", "cargo": "Sócio-diretor",
                      "empresa": fac["nome_fantasia"], "linkedin_url": "https://linkedin.exemplo/in/d03", "cidade": "São Paulo"}]),
        _caso("D04", d, "Homônimos em empresas diferentes continuam separados", cons, "Gerente de Operações", {"unicos": 2},
              extra=[{"fonte": "linkedin_publico", "id_origem": "D04-L2", "coletado_em": "2026-12-07T09:30:00-03:00", "nome": "Marina Teste", "cargo": "Analista Financeiro",
                      "empresa": tech["nome_fantasia"], "linkedin_url": "https://linkedin.exemplo/in/d04-b", "cidade": "São Paulo"}]),
    ]
    casos[-1]["empresas"].append(tech)
    # Mensagem: fundamentada no RAG, com opt-out, sem envio automático
    m = "mensagem"
    casos += [
        _caso("M01", m, "Mensagem cita o sinal real (vaga) e um case do setor, com opt-out", log, "Diretor de Operações",
              {"faixa": "A", "mensagem_valida": True, "cita": "Coordenador de Torre de Controle"}, fonte="formulario_site", pagina="precos", sinais=["Coordenador de Torre de Controle"]),
        _caso("M02", m, "Mensagem de BPO cita a troca de ERP", cont, "CFO", {"faixa": "A", "mensagem_valida": True, "cita": "troca de ERP"},
              fonte="formulario_site", pagina="contato", sinais=["troca_erp"]),
        _caso("M03", m, "Nota de conexão do LinkedIn dentro do limite de caracteres", fac, "Sócio-diretor", {"faixa": "A", "mensagem_valida": True, "linkedin_max": 300},
              sinais=["Supervisor de Contratos de Facilities"]),
    ]
    return casos


def main() -> None:
    cfg = Config()
    rng = random.Random(SEED)
    empresas = gerar_empresas(rng)
    pessoas = gerar_pessoas(rng, empresas)
    fontes = gerar_fontes(rng, empresas, pessoas)

    # Opt-out: 4 pessoas que vão aparecer nas fontes + 1 domínio inteiro
    vistos = [r["_p"] for r in fontes["formulario_site"] + fontes["linkedin_publico"] if r["_p"]["empresa"]["setor"] != "Automação de processos"]
    optout = [(p["email"], "e-mail", f"2026-1{rng.randint(0, 1)}-{rng.randint(10, 28)}") for p in rng.sample(vistos, 4)]
    dom = rng.choice([e for e in empresas if e["setor"] in SETORES["secundario"]])
    optout.append((f"@{dom['dominio']}", "domínio", "2026-09-02"))

    pasta = cfg.pasta_fontes
    pasta.mkdir(parents=True, exist_ok=True)
    with (pasta / "empresas.csv").open("w", newline="", encoding="utf-8") as f:
        campos = ["cnpj", "razao_social", "nome_fantasia", "dominio", "cnae", "setor", "funcionarios", "cidade", "uf", "telefone_comercial", "aberta_em"]
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(empresas)
    for nome, regs in fontes.items():
        (pasta / f"{nome}.json").write_text(json.dumps(limpar(regs), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    incidentes = {"descricao": "Falhas planejadas para demonstrar retry com backoff, alerta e retomada sem perda (o cursor da fonte só avança com sucesso).",
                  "falhas": [{"ciclo": 9, "fonte": "noticias", "falhas_seguidas": 1, "erro": "HTTP 503 do provedor de notícias"},
                             {"ciclo": 17, "fonte": "linkedin_publico", "falhas_seguidas": 3, "erro": "timeout na coleta (limite de requisições)"}]}
    (pasta / "incidentes.json").write_text(json.dumps(incidentes, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with (cfg.pasta_dados / "optout.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["contato", "tipo", "solicitado_em"])
        w.writerows(optout)
    casos = gerar_avaliacao()
    (cfg.pasta_dados / "avaliacao.json").write_text(json.dumps(casos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    total = sum(len(v) for v in fontes.values())
    print(f"{len(empresas)} empresas · {len(pessoas)} pessoas · {total} registros nas fontes "
          + " · ".join(f"{k} {len(v)}" for k, v in fontes.items()) + f" · {len(optout)} opt-outs · {len(casos)} casos de avaliação")


if __name__ == "__main__":
    main()
