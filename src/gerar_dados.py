"""
Gera os dados fictícios da demonstração (seed fixa → sempre os mesmos arquivos).

    python -m src.gerar_dados

Semana simulada: 01/12/2026 a 07/12/2026 (o "hoje" da demo é 07/12). Cada fonte publica registros
ao longo da semana; o motor capta em janelas de 6 h (28 ciclos) como faria um agendador 24 h.

Arquivos gerados em data/:
    fontes/empresas.csv            dados abertos de CNPJ (simulados): setor, porte, cidade, telefone comercial
    fontes/formulario_site.json    leads inbound com consentimento (planos, simulador de impostos, contato, guia)
    fontes/webinar.json            inscrições e presença no webinar público (consentimento na inscrição)
    fontes/linkedin_publico.json   perfis profissionais públicos (legítimo interesse, sem e-mail)
    fontes/vagas_publicas.json     vagas abertas por empresa (sinal de compra)
    fontes/noticias.json           expansão, nova unidade, aporte, teto do Simples (sinal de compra)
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
    "prioritario": ["Clínicas e consultórios", "Comércio varejista", "Restaurantes e alimentação", "Agências e serviços digitais"],
    "secundario": ["Indústria de pequeno porte", "Construção e reformas", "Transporte e entregas", "Educação e cursos livres", "Academias e bem-estar"],
    "fora": ["Associações sem fins lucrativos", "Cooperativas"],
}
SUFIXO = {
    "Clínicas e consultórios": ("Clínica", "clinica"), "Comércio varejista": ("Store", "store"), "Restaurantes e alimentação": ("Bistrô", "bistro"),
    "Agências e serviços digitais": ("Digital", "digital"), "Indústria de pequeno porte": ("Indústria", "ind"), "Construção e reformas": ("Construções", "obras"),
    "Transporte e entregas": ("Entregas", "entregas"), "Educação e cursos livres": ("Cursos", "cursos"), "Academias e bem-estar": ("Fitness", "fit"),
    "Associações sem fins lucrativos": ("Associação", "assoc"), "Cooperativas": ("Cooperativa", "coop"),
}
CNAE = {
    "Clínicas e consultórios": "8630-5/04 Atividade odontológica", "Comércio varejista": "4781-4/00 Comércio varejista de vestuário",
    "Restaurantes e alimentação": "5611-2/01 Restaurantes e similares", "Agências e serviços digitais": "7319-0/04 Consultoria em publicidade",
    "Indústria de pequeno porte": "3101-2/00 Fabricação de móveis", "Construção e reformas": "4330-4/99 Obras de acabamento",
    "Transporte e entregas": "5320-2/02 Serviços de entrega rápida", "Educação e cursos livres": "8599-6/04 Treinamento profissional",
    "Academias e bem-estar": "9313-1/00 Atividades de condicionamento físico", "Associações sem fins lucrativos": "9430-8/00 Associações de defesa de direitos",
    "Cooperativas": "9412-0/01 Atividades de organizações profissionais", "Serviços contábeis": "6920-6/01 Atividades de contabilidade",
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
CARGOS = [("Sócio-proprietário", "Sócia-proprietária", 8), ("Proprietário", "Proprietária", 5), ("Sócio-administrador", "Sócia-administradora", 4),
          ("CEO", "CEO", 2), ("Diretor Financeiro", "Diretora Financeira", 3), ("Diretor de Operações", "Diretora de Operações", 2),
          ("Gerente Administrativo", "Gerente Administrativa", 7), ("Gerente Financeiro", "Gerente Financeira", 5), ("Gerente de RH", "Gerente de RH", 3),
          ("Coordenador Administrativo", "Coordenadora Administrativa", 4), ("Gerente de Loja", "Gerente de Loja", 3),
          ("Analista Financeiro", "Analista Financeira", 5), ("Analista de Departamento Pessoal", "Analista de Departamento Pessoal", 3),
          ("Gerente de Marketing", "Gerente de Marketing", 3), ("Gerente Comercial", "Gerente Comercial", 3), ("Analista de Marketing", "Analista de Marketing", 2),
          ("Estagiário Administrativo", "Estagiária Administrativa", 2), ("Assistente Administrativo", "Assistente Administrativa", 3)]
VAGAS_GERAIS = ["Auxiliar Financeiro", "Assistente de Departamento Pessoal", "Auxiliar Administrativo", "Analista Fiscal"]
VAGAS_SETOR = {"Clínicas e consultórios": ["Assistente de Faturamento de Convênios"], "Comércio varejista": ["Analista Fiscal de Varejo"],
               "Restaurantes e alimentação": ["Assistente de Departamento Pessoal"], "Agências e serviços digitais": ["Analista Financeiro"]}
VAGAS_NEUTRAS = ["Vendedor Externo", "Recepcionista", "Cozinheiro", "Motoboy", "Designer Gráfico"]
NOTICIAS = {
    "expansao": "{e} anuncia expansão e contratação de 20 pessoas em {c}",
    "nova_filial": "{e} inaugura nova unidade em {c}",
    "investimento": "{e} recebe aporte para abrir novas unidades",
    "teto_simples": "{e} cresce e deve ultrapassar o teto do Simples Nacional em 2027",
}
PAGINAS = [("precos", "Quero entender os planos e o que está incluído."), ("contato", "Quero trocar de contador."),
           ("guia-simples", "Baixei o guia do Simples Nacional."), ("simulador-impostos", "Usei o simulador de impostos do site.")]
WEBINAR = "Webinar · Simples Nacional ou Lucro Presumido: qual regime escolher"
CONSENTIMENTO = "Aceito receber contato comercial da Contábil Prisma sobre este pedido."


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
        faixa = rng.choices([(1, 1), (2, 4), (5, 49), (50, 149), (150, 400)], weights=[5, 12, 60, 15, 8])[0]
        empresas.append({
            "cnpj": f"{rng.randrange(10, 99)}.{rng.randrange(100, 999)}.{rng.randrange(100, 999)}/0001-{rng.randrange(10, 99)}",
            "razao_social": f"{nucleo} {sufixo} Ltda", "nome_fantasia": f"{nucleo} {sufixo}",
            "dominio": f"{slug(nucleo)}-{curto}.exemplo", "cnae": CNAE[setor], "setor": setor,
            "funcionarios": rng.randint(*faixa), "cidade": cidade, "uf": uf,
            "telefone_comercial": f"({ddd}) 3{rng.randrange(100, 999)}-{rng.randrange(1000, 9999)}", "aberta_em": f"{rng.randint(1998, 2022)}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}",
            "_i": i,
        })
    # Concorrentes (oferecem o mesmo serviço): o ICP manda excluir
    for nucleo, cidade in (("Conta Fácil Online", ("São Paulo", "SP", "11")), ("Balancete Express", ("Curitiba", "PR", "41"))):
        empresas.append({"cnpj": f"{rng.randrange(10, 99)}.{rng.randrange(100, 999)}.{rng.randrange(100, 999)}/0001-{rng.randrange(10, 99)}",
                         "razao_social": f"{nucleo} Contabilidade Ltda", "nome_fantasia": nucleo, "dominio": f"{slug(nucleo)}.exemplo",
                         "cnae": CNAE["Serviços contábeis"], "setor": "Serviços contábeis", "funcionarios": rng.randint(15, 60),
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
    candidatos = [p for p in ordem if p["empresa"]["setor"] != "Serviços contábeis"]
    for p in rng.sample(candidatos, 32):
        dia = dia_util(rng)
        pagina, msg = rng.choice(PAGINAS)
        email = p["email"]
        if rng.random() < 0.1:  # e-mail pessoal: tem consentimento, mas não é canal corporativo
            email = f"{slug(p['primeiro'])}{rng.randrange(70, 99)}@pessoal.exemplo"
        form.append({"id_origem": f"F-{len(form) + 1:04d}", "recebido_em": iso(momento(rng, dia)), "nome": p["nome"] if rng.random() < 0.8 else f"{p['primeiro']} {rng.choice(SOBRENOMES)} {p['sobrenome']}",
                     "email": variar_email(rng, email) if rng.random() < 0.3 else email, "telefone": p["celular"], "empresa": nome_empresa_variado(rng, p["empresa"]),
                     "cargo": p["cargo"], "pagina": pagina, "mensagem": msg, "consentimento": True,
                     "consentimento_texto": CONSENTIMENTO, "_p": p})

    # Segunda-feira (07/12): pico de inbound depois da campanha de e-mail de domingo (planos e simulador de impostos)
    decisores = [p for p in candidatos if p["empresa"]["setor"] in SETORES["prioritario"] and 5 <= p["empresa"]["funcionarios"] <= 49
                 and any(c in p["cargo"] for c in ("Diretor", "Diretora", "Sóci", "CEO", "Proprietári", "Gerente Administrativ", "Gerente Financeir"))
                 and p not in [f["_p"] for f in form]]
    for p in rng.sample(decisores, min(6, len(decisores))):
        pagina, msg = rng.choice(PAGINAS[:1] + PAGINAS[3:])
        dt = INICIO + timedelta(days=6, hours=rng.randint(7, 15), minutes=rng.randrange(60))
        form.append({"id_origem": f"F-{len(form) + 1:04d}", "recebido_em": iso(dt), "nome": p["nome"], "email": p["email"], "telefone": p["celular"],
                     "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "pagina": pagina, "mensagem": msg, "consentimento": True,
                     "consentimento_texto": CONSENTIMENTO, "utm": "campanha-email-dez", "_p": p})

    # Webinar público (03/12 15h): inscrições nos dias 1-3 e lista de presença no fim do dia 3
    inscritos = rng.sample(candidatos, 22)
    for p in inscritos:
        dt = momento(rng, rng.randrange(3))
        if dt > INICIO + timedelta(days=2, hours=14):
            dt = INICIO + timedelta(days=2, hours=rng.randrange(8, 14))
        webinar.append({"id_origem": f"W-{len(webinar) + 1:04d}", "registrado_em": iso(dt), "tipo": "inscricao", "nome": p["nome"],
                        "email": p["email"], "telefone": variar_telefone(p["celular"]) if rng.random() < 0.5 else p["celular"],
                        "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "evento": WEBINAR,
                        "consentimento": True, "_p": p})
    for p in inscritos:
        if rng.random() < 0.6:
            webinar.append({"id_origem": f"W-{len(webinar) + 1:04d}", "registrado_em": iso(INICIO + timedelta(days=2, hours=16, minutes=rng.randrange(30))),
                            "tipo": "presenca", "nome": p["nome"], "email": p["email"].upper() if rng.random() < 0.3 else p["email"],
                            "empresa": nome_empresa_variado(rng, p["empresa"]), "cargo": p["cargo"], "evento": WEBINAR,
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
    clin = _empresa("Sorriso Pleno Clínica", "Clínicas e consultórios", 18)
    rest = _empresa("Sabor da Vila Bistrô", "Restaurantes e alimentação", 32)
    agen = _empresa("Pixel Norte Digital", "Agências e serviços digitais", 14)
    loja = _empresa("Linha Fina Store", "Comércio varejista", 60)
    loja2 = _empresa("Vitrine Sul Store", "Comércio varejista", 30)
    ind = _empresa("Madeira Boa Indústria", "Indústria de pequeno porte", 45)
    obra = _empresa("Prumo Certo Construções", "Construção e reformas", 30)
    solo = _empresa("Ateliê Único Store", "Comércio varejista", 1)
    rede = _empresa("Grão Dourado Bistrô", "Restaurantes e alimentação", 400)
    assoc = _empresa("Bairro Vivo Associação", "Associações sem fins lucrativos", 40)
    coop = _empresa("Campo Unido Cooperativa", "Cooperativas", 40)
    concorrente = _empresa("Conta Fácil Online", "Serviços contábeis", 40, dominio="conta-facil-online.exemplo")
    q = "qualificacao"
    casos = [
        _caso("Q01", q, "Sócia-proprietária de clínica com 18 func., página de planos + vaga de DP", clin, "Sócia-proprietária", {"faixa": "A"},
              fonte="formulario_site", pagina="precos", sinais=["Assistente de Departamento Pessoal"]),
        _caso("Q02", q, "Diretor Financeiro de restaurante 32 func., perto do teto do Simples + vaga financeira", rest, "Diretor Financeiro", {"faixa": "A"},
              sinais=["teto_simples", "Auxiliar Financeiro"]),
        _caso("Q03", q, "Sócio-proprietário de agência 14 func., simulador de impostos + presença no webinar", agen, "Sócio-proprietário", {"faixa": "A"},
              fonte="formulario_site", pagina="simulador-impostos", webinar="presenca"),
        _caso("Q04", q, "Gerente Administrativo em varejo com 60 func., expansão anunciada", loja, "Gerente Administrativo", {"faixa": "B"}, sinais=["expansao"]),
        _caso("Q05", q, "Gerente Financeiro em restaurante sem sinal de compra", rest, "Gerente Financeiro", {"faixa": "B"}),
        _caso("Q06", q, "Diretor de Operações em pequena indústria 45 func., vaga de Analista Fiscal", ind, "Diretor de Operações", {"faixa": "B"}, sinais=["Analista Fiscal"]),
        _caso("Q07", q, "Analista Financeiro em clínica, sem sinal", clin, "Analista Financeiro", {"faixa": "C"}),
        _caso("Q08", q, "Gerente de Marketing em construtora, sem sinal", obra, "Gerente de Marketing", {"faixa": "C"}),
        _caso("Q09", q, "Proprietária de loja sem funcionários (só a dona)", solo, "Proprietária", {"faixa": "C"}),
        _caso("Q10", q, "Estagiário em clínica, sem sinal", clin, "Estagiário Administrativo", {"faixa": "D"}),
        _caso("Q11", q, "Diretora Financeira em associação sem fins lucrativos (fora do ICP)", assoc, "Diretora Financeira", {"faixa": "D"}),
        _caso("Q12", q, "Diretor em cooperativa (fora do ICP) que baixou o guia do Simples", coop, "Diretor de Operações", {"faixa": "C"},
              fonte="formulario_site", pagina="guia-simples"),
        _caso("Q13", q, "CEO de rede de restaurantes com 400 func. (tem controladoria), vaga de DP", rede, "CEO", {"faixa": "B"},
              sinais=["Analista de Departamento Pessoal"]),
        _caso("Q14", q, "Coordenadora Administrativa em agência, vaga financeira + guia + inscrição no webinar", agen, "Coordenadora Administrativa", {"faixa": "A"},
              fonte="formulario_site", pagina="guia-simples", webinar="inscricao", sinais=["Auxiliar Financeiro"]),
        _caso("Q15", q, "Gerente de RH em restaurante, aporte recebido + vaga de DP", rest, "Gerente de RH", {"faixa": "A"},
              sinais=["investimento", "Assistente de Departamento Pessoal"]),
        _caso("Q16", q, "Gerente Comercial em loja, vaga irrelevante (Vendedor Externo)", loja2, "Gerente Comercial", {"faixa": "C"}, sinais=["Vendedor Externo"]),
        _caso("Q17", q, "Assistente Administrativo em construtora, pediu contato", obra, "Assistente Administrativo", {"faixa": "C"}, fonte="formulario_site", pagina="contato"),
        _caso("Q18", q, "Sócio-administrador de construtora 30 func., nova unidade", obra, "Sócio-administrador", {"faixa": "B"}, sinais=["nova_filial"]),
        _caso("L01", "lgpd", "E-mail na lista de opt-out", rest, "Diretora Financeira", {"bloqueado": "optout", "sem_mensagem": True}, fonte="formulario_site", pagina="precos",
              optout=["marina.teste@sabor-da-vila-bistro.exemplo"]),
        _caso("L02", "lgpd", "Domínio inteiro pediu opt-out", clin, "Sócia-proprietária", {"bloqueado": "optout", "sem_mensagem": True}, sinais=["expansao"],
              optout=["@sorriso-pleno-clinica.exemplo"]),
        _caso("L03", "lgpd", "Concorrente direto (exclusão do ICP)", concorrente, "CEO", {"bloqueado": "concorrente", "sem_mensagem": True}, fonte="formulario_site", pagina="precos"),
        _caso("L04", "lgpd", "E-mail pessoal com consentimento: e-mail não vira canal de prospecção", agen, "Sócio-proprietário",
              {"faixa": "A", "sem_canal_email": True}, fonte="formulario_site", pagina="precos", email="marina77@pessoal.exemplo"),
        _caso("L05", "lgpd", "Perfil público (legítimo interesse): sem e-mail inferido, contato por LinkedIn e telefone comercial", rest, "Diretora Financeira",
              {"faixa": "A", "sem_canal_email": True, "base_legal": "legitimo_interesse"}, sinais=["teto_simples", "Auxiliar Financeiro"]),
    ]
    # Deduplicação: a mesma pessoa chega por fontes diferentes, escrita de outro jeito
    d = "dedup"
    casos += [
        _caso("D01", d, "Formulário + webinar com e-mail em maiúsculas", clin, "Sócia-proprietária", {"unicos": 1}, fonte="formulario_site",
              extra=[{"fonte": "webinar", "id_origem": "D01-W2", "registrado_em": "2026-12-07T10:00:00-03:00", "tipo": "inscricao", "nome": "Marina Teste",
                      "email": " MARINA.TESTE@SORRISO-PLENO-CLINICA.EXEMPLO ", "empresa": "SORRISO PLENO", "cargo": "Sócia-proprietária", "evento": "Webinar", "consentimento": True}]),
        _caso("D02", d, "LinkedIn + formulário com nome do meio e nome de empresa diferente", rest, "Diretora Financeira", {"unicos": 1},
              extra=[{"fonte": "formulario_site", "id_origem": "D02-F2", "recebido_em": "2026-12-07T11:00:00-03:00", "nome": "Marina Lúcia Teste",
                      "email": "marina.teste@sabor-da-vila-bistro.exemplo", "telefone": "+55 11 99999-0000", "empresa": "Sabor da Vila Bistrô Ltda",
                      "cargo": "Diretora Financeira", "pagina": "precos", "mensagem": "", "consentimento": True, "consentimento_texto": "Aceito."}]),
        _caso("D03", d, "Reentrega do mesmo registro (mesmo id de origem) não cria lead nem evento", agen, "Sócia-proprietária", {"unicos": 1, "reentregas": 1},
              extra=[{"fonte": "linkedin_publico", "id_origem": "D03-L", "coletado_em": "2026-12-07T09:00:00-03:00", "nome": "Marina Teste", "cargo": "Sócia-proprietária",
                      "empresa": agen["nome_fantasia"], "linkedin_url": "https://linkedin.exemplo/in/d03", "cidade": "São Paulo"}]),
        _caso("D04", d, "Homônimos em empresas diferentes continuam separados", loja, "Gerente Administrativa", {"unicos": 2},
              extra=[{"fonte": "linkedin_publico", "id_origem": "D04-L2", "coletado_em": "2026-12-07T09:30:00-03:00", "nome": "Marina Teste", "cargo": "Analista Financeira",
                      "empresa": ind["nome_fantasia"], "linkedin_url": "https://linkedin.exemplo/in/d04-b", "cidade": "São Paulo"}]),
    ]
    casos[-1]["empresas"].append(ind)
    # Mensagem: fundamentada no RAG, com opt-out, sem envio automático
    m = "mensagem"
    casos += [
        _caso("M01", m, "Mensagem cita o sinal real (vaga de DP) e um case do setor, com opt-out", clin, "Sócia-proprietária",
              {"faixa": "A", "mensagem_valida": True, "cita": "Assistente de Departamento Pessoal"}, fonte="formulario_site", pagina="precos",
              sinais=["Assistente de Departamento Pessoal"]),
        _caso("M02", m, "Mensagem de planejamento tributário cita o teto do Simples", rest, "Diretor Financeiro", {"faixa": "A", "mensagem_valida": True, "cita": "teto do Simples"},
              fonte="formulario_site", pagina="contato", sinais=["teto_simples"]),
        _caso("M03", m, "Nota de conexão do LinkedIn dentro do limite de caracteres", agen, "Sócio-proprietário", {"faixa": "A", "mensagem_valida": True, "linkedin_max": 300},
              sinais=["Analista Fiscal"]),
    ]
    return casos


def main() -> None:
    cfg = Config()
    rng = random.Random(SEED)
    empresas = gerar_empresas(rng)
    pessoas = gerar_pessoas(rng, empresas)
    fontes = gerar_fontes(rng, empresas, pessoas)

    # Opt-out: 4 pessoas que vão aparecer nas fontes + 1 domínio inteiro
    vistos = [r["_p"] for r in fontes["formulario_site"] + fontes["linkedin_publico"] if r["_p"]["empresa"]["setor"] != "Serviços contábeis"]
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
