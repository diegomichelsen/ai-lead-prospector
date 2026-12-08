"""
Demo do MCP server: um cliente MCP real sobe `python -m src.mcp_radar` por stdio e pergunta
"quais leads contatar hoje e por quê". Rodar: `python scripts/demo_mcp.py`.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

RAIZ = Path(__file__).resolve().parents[1]


def dados(resultado) -> dict:
    return json.loads(resultado.content[0].text)


async def main(n: int = 3) -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "src.mcp_radar"], cwd=str(RAIZ))
    async with Client(params) as cliente:
        tools = await cliente.list_tools()
        print("tools:", ", ".join(t.name for t in tools.tools), "\n")
        fila = dados(await cliente.call_tool("fila_de_hoje", {"limite": n}))
        print(f"Fila de {fila['hoje']}: {fila['total_na_fila']} leads, {fila['quentes']} quentes. Top {n}:\n")
        for lead in fila["leads"]:
            nota = dados(await cliente.call_tool("explicar_nota", {"lead_id": lead["id"]}))
            msg = dados(await cliente.call_tool("sugerir_mensagem", {"lead_id": lead["id"]}))
            print(f"▸ {lead['nome']} · {lead['cargo']} · {lead['empresa']} — nota {lead['nota']} ({lead['faixa']})")
            print(f"  por que agora: {lead['por_que_agora']}")
            for c in nota["componentes"]:
                print(f"  {c['criterio']:<17} {c['pontos']:>3}/{c['max']:<3} {c['motivo']}  [{c['fonte']}]")
            print(f"  canal: {msg['canal_principal']} · fontes: {', '.join(msg['fontes'])}\n")
        print(fila["aviso"])


if __name__ == "__main__":
    asyncio.run(main())
