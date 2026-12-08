"""
MCP server do Radar (stdio). Rodar: `python -m src.mcp_radar`.

Expõe a prospecção da Contábil Prisma como tools para um agente (Claude Code, Claude Desktop ou
qualquer cliente MCP). Todas as tools são só leitura: o agente consulta, explica e redige; quem
aprova e envia é a vendedora.
"""

from __future__ import annotations

from functools import wraps

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from src.mcp_radar.consultas import LeadNaoEncontrado, Radar

INSTRUCOES = (
    "Radar: prospecção B2B da Contábil Prisma (dados fictícios). Para 'quem contatar hoje', comece por fila_de_hoje; "
    "para justificar um lead, use explicar_nota e cite as seções do ICP; para o texto, use sugerir_mensagem. "
    "Nada é enviado: tudo volta como rascunho para a vendedora aprovar. Nunca proponha contato com lead bloqueado (opt-out) ou concorrente."
)
LEITURA = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def leitura(titulo: str):
    """Registra a tool como só leitura e devolve erros de uso (id ou filtro inválido) com a mensagem para o agente."""

    def registrar(fn):
        @wraps(fn)
        def tool(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except (LeadNaoEncontrado, ValueError) as e:
                raise ToolError(str(e)) from e

        return servidor.tool(title=titulo, annotations=LEITURA)(tool)

    return registrar


radar = Radar()
servidor = MCPServer(name="radar", title="Radar · prospecção Contábil Prisma", instructions=INSTRUCOES, version="1.0.0")


@leitura("Fila de hoje")
def fila_de_hoje(limite: int = 10) -> dict:
    """Leads para contatar hoje (faixa A primeiro, depois B), cada um com nota, motivo e por que agora."""
    return radar.fila_de_hoje(limite)


@leitura("Buscar leads")
def buscar_leads(texto: str = "", faixa: str = "", setor: str = "", uf: str = "", status: str = "", nota_minima: int = 0, limite: int = 20) -> dict:
    """Filtra leads por texto livre (nome, cargo, empresa, setor, motivo), faixa (A, B, C, D; aceita 'A,B'), setor, UF, status e nota mínima."""
    return radar.buscar_leads(texto, faixa, setor, uf, status, nota_minima, limite)


@leitura("Explicar nota")
def explicar_nota(lead_id: str) -> dict:
    """Explica a nota 0-100 de um lead: pontos por critério, trecho do ICP que justifica cada um, sinais e evolução."""
    return radar.explicar_nota(lead_id)


@leitura("Sugerir mensagem")
def sugerir_mensagem(lead_id: str) -> dict:
    """Rascunho de abordagem (e-mail, nota do LinkedIn, roteiro de ligação) com plano e case citados. Não envia nada."""
    return radar.sugerir_mensagem(lead_id)


@leitura("Consultar base de conhecimento")
def consultar_base(busca: str = "") -> dict:
    """Procura no ICP, na oferta, nos cases e nas respostas a objeções. Sem busca, lista as seções."""
    return radar.consultar_base(busca)


@leitura("Verificar opt-out")
def verificar_optout(contato: str) -> dict:
    """Confere se um e-mail ou telefone pediu para não ser contatado (LGPD)."""
    return radar.verificar_optout(contato)


@leitura("Resumo da semana")
def resumo_semana() -> dict:
    """KPIs da semana, funil de prospecção e resultado da avaliação automática."""
    return radar.resumo_semana()


if __name__ == "__main__":
    servidor.run("stdio")
