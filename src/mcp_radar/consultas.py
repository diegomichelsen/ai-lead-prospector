"""
Consultas do MCP server do Radar: funções puras sobre o resultado da última execução.

Lê `docs/resultado.json` (gerado por `python -m src.prospeccao`) e `data/optout.csv`. Tudo é só
leitura: nenhuma função aprova, envia ou altera um lead. Por minimização (LGPD), nenhuma resposta
traz e-mail, telefone ou URL de perfil, só os canais disponíveis. Lead com opt-out aparece apenas
como bloqueado, sem dados pessoais.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from src.texto import palavras

RAIZ = Path(__file__).resolve().parents[2]
FAIXAS = ("A", "B", "C", "D")
AVISO_ENVIO = "Rascunho para aprovação humana. O Radar não envia nada: a vendedora revisa, aprova e envia pelo painel."
MOTIVO_OPTOUT = "Pediu para não ser contatado (opt-out). Dados pessoais omitidos e nenhuma mensagem é sugerida (icp.md › Base legal e LGPD)."
MOTIVO_CONCORRENTE = "Concorrente direto: descartado sem mensagem (icp.md › Concorrentes e exclusões)."


class LeadNaoEncontrado(LookupError):
    pass


def _norm(texto: str) -> str:
    return " ".join(palavras(texto or ""))


@dataclass
class Radar:
    resultado: Path = field(default_factory=lambda: Path(os.getenv("RADAR_RESULTADO", RAIZ / "docs" / "resultado.json")))
    optout: Path = field(default_factory=lambda: Path(os.getenv("RADAR_OPTOUT", RAIZ / "data" / "optout.csv")))

    @cached_property
    def payload(self) -> dict:
        return json.loads(self.resultado.read_text(encoding="utf-8"))

    @cached_property
    def leads(self) -> dict[str, dict]:
        return {lead["id"]: lead for lead in self.payload["leads"]}

    @cached_property
    def lista_optout(self) -> set[str]:
        with self.optout.open(encoding="utf-8") as f:
            return {linha["contato"].strip().lower() for linha in csv.DictReader(f)}

    # ── apoio ──────────────────────────────────────────────────────────────
    def _lead(self, lead_id: str) -> dict:
        lead = self.leads.get((lead_id or "").strip().upper())
        if not lead:
            raise LeadNaoEncontrado(f"Lead {lead_id!r} não existe. Use buscar_leads ou fila_de_hoje para achar o id.")
        return lead

    @staticmethod
    def _bloqueado(lead: dict) -> dict | None:
        if lead.get("bloqueio") == "optout":
            return {"id": lead["id"], "status": "bloqueado", "bloqueio": "optout", "motivo": MOTIVO_OPTOUT}
        return None

    def _resumo(self, lead: dict) -> dict:
        if bloq := self._bloqueado(lead):
            return bloq
        msg = lead.get("mensagem") or {}
        return {"id": lead["id"], "nome": lead["nome"], "cargo": lead.get("cargo"), "empresa": lead.get("empresa"),
                "setor": lead.get("setor"), "funcionarios": lead.get("funcionarios"), "cidade": lead.get("cidade"), "uf": lead.get("uf"),
                "nota": lead.get("nota"), "faixa": lead.get("faixa"), "potencial": lead.get("potencial"), "status": lead.get("status"),
                "motivo": lead.get("motivo"), "por_que_agora": (lead.get("analise") or {}).get("por_que_agora"),
                "canal_sugerido": msg.get("canal_principal"), "canais": lead.get("canais", []), "bloqueio": lead.get("bloqueio")}

    # ── tools ──────────────────────────────────────────────────────────────
    def fila_de_hoje(self, limite: int = 10) -> dict:
        """Leads A/B com mensagem aguardando aprovação, na ordem do painel (quentes primeiro, nota decrescente)."""
        ids = self.payload["fila_hoje"]
        itens = [self._resumo(self.leads[i]) for i in ids[: max(1, limite)]]
        return {"hoje": self.payload["meta"]["hoje"], "total_na_fila": len(ids), "quentes": sum(self.leads[i].get("faixa") == "A" for i in ids),
                "mostrando": len(itens), "leads": itens, "aviso": AVISO_ENVIO}

    def buscar_leads(self, texto: str = "", faixa: str = "", setor: str = "", uf: str = "", status: str = "",
                     nota_minima: int = 0, limite: int = 20) -> dict:
        """Filtra leads; texto procura em nome, cargo, empresa, setor e motivo (sem acento, sem caixa)."""
        faixas = {f.strip().upper() for f in faixa.split(",") if f.strip()}
        if faixas - set(FAIXAS):
            raise ValueError(f"Faixa inválida: {faixa!r}. Use A, B, C ou D (ou várias separadas por vírgula).")
        termos = _norm(texto).split()
        achados = []
        for lead in self.leads.values():
            if faixas and lead.get("faixa") not in faixas:
                continue
            if setor and _norm(setor) not in _norm(lead.get("setor") or ""):
                continue
            if uf and (lead.get("uf") or "").upper() != uf.strip().upper():
                continue
            if status and lead.get("status") != status.strip():
                continue
            if nota_minima and (lead.get("nota") or 0) < nota_minima:
                continue
            if termos:
                if lead.get("bloqueio") == "optout":  # não deixa achar quem saiu da lista pelo nome
                    continue
                alvo = _norm(" ".join(str(lead.get(k) or "") for k in ("nome", "cargo", "empresa", "setor", "motivo")))
                if not all(t in alvo for t in termos):
                    continue
            achados.append(lead)
        achados.sort(key=lambda lead: (-(lead.get("nota") or -1), lead["id"]))
        limite = max(1, limite)
        return {"total": len(achados), "mostrando": min(len(achados), limite), "leads": [self._resumo(lead) for lead in achados[:limite]]}

    def explicar_nota(self, lead_id: str) -> dict:
        """Nota componente a componente, com o trecho do ICP que justifica cada linha (RAG) e a evolução da nota."""
        lead = self._lead(lead_id)
        if bloq := self._bloqueado(lead):
            return bloq
        base, par = self.payload.get("base", {}), self.payload["meta"]["parametros"]
        comps = [{**c, "trecho_icp": base.get(c["fonte"], "")} for c in lead.get("componentes", [])]
        return {"id": lead["id"], "nome": lead["nome"], "empresa": lead.get("empresa"), "nota": lead.get("nota"), "faixa": lead.get("faixa"),
                "potencial": lead.get("potencial"), "formula": "setor (0-25) + porte (0-20) + decisor (0-20) + sinais de compra (0-35)",
                "cortes_faixa": {"A": par["faixa_a"], "B": par["faixa_b"], "C": par["faixa_c"]},
                "componentes": comps, "sinais": lead.get("sinais", []), "historico_nota": lead.get("historico_nota", []),
                "motivo": lead.get("motivo"), "bloqueio": lead.get("bloqueio")}

    def sugerir_mensagem(self, lead_id: str) -> dict:
        """Mensagem já sugerida pelo motor (e-mail, nota do LinkedIn, roteiro), com as fontes da base. Nunca envia."""
        lead = self._lead(lead_id)
        if bloq := self._bloqueado(lead):
            return {**bloq, "mensagem": None}
        if lead.get("bloqueio") == "concorrente":
            return {"id": lead["id"], "mensagem": None, "motivo": MOTIVO_CONCORRENTE}
        msg = lead.get("mensagem")
        if not msg:
            return {"id": lead["id"], "faixa": lead.get("faixa"), "mensagem": None,
                    "motivo": f"Faixa {lead.get('faixa')} ({lead.get('potencial')}): o Radar só sugere mensagem para A e B."}
        return {"id": lead["id"], "nome": lead["nome"], "empresa": lead.get("empresa"), "faixa": lead.get("faixa"), "status": lead.get("status"),
                "canal_principal": msg.get("canal_principal"), "email": msg.get("email"), "linkedin": msg.get("linkedin"),
                "roteiro_ligacao": msg.get("roteiro_ligacao"), "fontes": msg.get("fontes", []), "abordagem": lead.get("analise"),
                "guardrails": {"valida": msg.get("valida"), "problemas": msg.get("problemas", [])}, "gerada_por": msg.get("gerada_por"),
                "aviso": AVISO_ENVIO}

    def consultar_base(self, busca: str = "") -> dict:
        """Procura na base de conhecimento (ICP, oferta, cases, objeções) por título ou conteúdo da seção."""
        base = self.payload.get("base", {})
        termos = _norm(busca).split()
        if not termos:
            return {"secoes": sorted(base)}
        pontuadas = []
        for secao, texto in base.items():
            titulo, corpo = _norm(secao), _norm(texto)
            pts = sum(3 * (t in titulo) + (t in corpo) for t in termos)
            if pts:
                pontuadas.append((pts, secao, texto))
        pontuadas.sort(key=lambda x: (-x[0], x[1]))
        return {"busca": busca, "resultados": [{"secao": s, "texto": t} for _, s, t in pontuadas[:5]]}

    def verificar_optout(self, contato: str) -> dict:
        """Diz se um e-mail ou telefone está na lista de opt-out (não contatar)."""
        bloqueado = (contato or "").strip().lower() in self.lista_optout
        return {"contato": contato, "optout": bloqueado,
                "orientacao": "Não contatar: pediu para sair da lista." if bloqueado else "Fora da lista de opt-out. Ainda assim, respeite a base legal do lead."}

    def resumo_semana(self) -> dict:
        """KPIs da semana simulada, funil e avaliação automática."""
        p = self.payload
        return {"semana": p["meta"]["semana"], "hoje": p["meta"]["hoje"], "kpis": p["kpis"],
                "funil": [{"etapa": f["rotulo"], "n": f["n"]} for f in p["funil"]],
                "avaliacao": {"aprovado": p["avaliacao"]["aprovado"], "casos": p["avaliacao"]["metricas"]["casos"]}}
