"""
Enriquecimento: empresa (dados abertos de CNPJ), cargo (senioridade e área) e canais de contato.

- A empresa é achada pelo domínio do e-mail corporativo ou pelo nome escrito pela pessoa
  ("Grupo VALIX Contábil Ltda" → "Valix Contábil"), comparando o núcleo do nome sem sufixos.
- Senioridade e área saem do texto do cargo (sem lista fechada: "Head de Ops & Finance" funciona).
- Canais respeitam a base legal: consentimento libera e-mail e celular informados; legítimo
  interesse libera só LinkedIn e telefone comercial da empresa (nunca inferimos e-mail pessoal).
"""

from __future__ import annotations

from src.texto import dominio_email, nucleo_empresa, palavras

SETORES_PRIORITARIOS = {"Contabilidade e BPO financeiro", "Logística e transporte", "Facilities e terceirização", "Consultoria empresarial"}
SETORES_SECUNDARIOS = {"Tecnologia e software house", "Agência de marketing B2B", "Engenharia e projetos", "Saúde ocupacional", "Jurídico empresarial"}
SETORES_CONCORRENTES = {"Automação de processos"}
DOMINIOS_PESSOAIS = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "icloud.com", "uol.com.br", "bol.com.br", "pessoal.exemplo"}

C_LEVEL = {"ceo", "cfo", "coo", "cto", "cio", "socio", "socia", "diretor", "diretora", "presidente", "fundador", "fundadora", "founder", "owner", "vp"}
GESTAO = {"gerente", "head", "coordenador", "coordenadora", "supervisor", "supervisora", "lider", "manager"}
APOIO = {"estagiario", "estagiaria", "assistente", "auxiliar", "aprendiz", "trainee", "estudante"}
ANALISTA = {"analista", "especialista", "consultor", "consultora", "engenheiro", "engenheira", "desenvolvedor", "desenvolvedora"}
AREA_PERIFERICA = {"marketing", "rh", "recursos", "humanos", "comercial", "vendas", "pessoas", "comunicacao"}
AREAS = [("financeiro", {"financeiro", "financeira", "cfo", "controladoria", "contabil", "fiscal", "tesouraria", "finance"}),
         ("tecnologia", {"ti", "tecnologia", "dados", "bi", "cto", "cio", "sistemas", "data"}),
         ("operações", {"operacoes", "operacao", "coo", "processos", "logistica", "ops", "facilities", "contratos"})]


def grupo_setor(setor: str | None) -> str:
    if not setor:
        return "desconhecido"
    if setor in SETORES_PRIORITARIOS:
        return "prioritario"
    if setor in SETORES_SECUNDARIOS:
        return "secundario"
    if setor in SETORES_CONCORRENTES:
        return "concorrente"
    return "fora"


def porte(funcionarios: int | None) -> str:
    if not funcionarios:
        return "desconhecido"
    if funcionarios < 20:
        return "micro (<20)"
    if funcionarios < 50:
        return "pequena (20-49)"
    if funcionarios <= 500:
        return "média (50-500)"
    if funcionarios <= 1000:
        return "média-grande (501-1.000)"
    return "grande (>1.000)"


def classificar_cargo(cargo: str | None) -> dict:
    p = set(palavras(cargo))
    if p & APOIO:
        senioridade = "apoio"
    elif p & C_LEVEL:
        senioridade = "c_level"
    elif p & GESTAO:
        senioridade = "gestao"
    elif p & ANALISTA:
        senioridade = "analista"
    else:
        senioridade = "desconhecida"
    if p & AREA_PERIFERICA:
        area = "periférica"
    else:
        area = next((nome for nome, chaves in AREAS if p & chaves), "geral")
    return {"senioridade": senioridade, "area": area}


class BaseEmpresas:
    """Índice dos dados abertos de CNPJ por domínio e por núcleo do nome."""

    def __init__(self, empresas: list[dict]):
        self.empresas = empresas
        self.por_dom = {e["dominio"]: e for e in empresas}
        self.por_nucleo: dict[str, list[dict]] = {}
        for e in empresas:
            self.por_nucleo.setdefault(nucleo_empresa(e["nome_fantasia"]).split(" ")[0], []).append(e)

    def achar(self, email: str | None = None, nome: str | None = None) -> dict | None:
        d = dominio_email(email)
        if d in self.por_dom:
            return self.por_dom[d]
        nucleo = nucleo_empresa(nome or "")
        if not nucleo:
            return None
        candidatos = self.por_nucleo.get(nucleo.split(" ")[0], [])
        if len(candidatos) == 1:
            return candidatos[0]
        # mais de uma empresa com o mesmo primeiro nome: exige todas as palavras do núcleo cadastrado
        exatos = [e for e in candidatos if set(nucleo_empresa(e["nome_fantasia"]).split()) <= set(nucleo.split())]
        return exatos[0] if len(exatos) == 1 else None


def email_pessoal(email: str | None) -> bool:
    return dominio_email(email) in DOMINIOS_PESSOAIS
