"""
Avaliação automática (gate do CI): 30 casos rotulados pelo critério do ICP, cada um num banco novo.

    python -m src.avaliacao          # relatório
    python -m src.avaliacao --gate   # sai com código 1 se alguma métrica ficar abaixo do mínimo

Métricas:
    acerto_faixa       faixa obtida = faixa rotulada (≥ MIN_ACERTO_FAIXA)
    precisao_quentes   dos leads que o motor marcou A, quantos eram A no rótulo (≥ MIN_PRECISAO_QUENTES)
    lgpd               opt-out e concorrente bloqueados sem mensagem; e-mail pessoal e perfil público sem canal de e-mail (100%)
    deduplicacao       mesma pessoa vira um lead só, reentrega não duplica, homônimos ficam separados (100%)
    mensagens          mensagem válida no guardrail, cita o sinal real e respeita o limite do LinkedIn (100%)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from datetime import datetime

from src.banco import Banco
from src.config import Config
from src.fontes import Dados
from src.motor import BRT, Motor
from src.observabilidade import Execucao
from src.rag import BaseConhecimento

INICIO_AVAL = datetime(2026, 11, 1, tzinfo=BRT)
DIAS_AVAL = 37  # uma janela só cobrindo todos os registros dos casos


def rodar_caso(caso: dict, cfg: Config, base: BaseConhecimento) -> tuple[list[dict], dict]:
    registros: dict[str, list] = {}
    for r in caso["registros"] + caso["sinais"]:
        registros.setdefault(r["fonte"], []).append({k: v for k, v in r.items() if k != "fonte"})
    dados = Dados(caso["empresas"], registros, [{"contato": c} for c in caso["optout"]], [])
    motor = Motor(replace(cfg, intervalo_horas=24 * DIAS_AVAL), dados, Banco(), base, Execucao(silencioso=True), inicio=INICIO_AVAL, dias=DIAS_AVAL)
    ciclo = motor.rodar_ciclo(1)
    return motor.banco.leads(), ciclo


def principal(leads: list[dict], caso: dict) -> dict | None:
    """O lead do caso: o que veio do primeiro registro."""
    alvo = caso["registros"][0]["id_origem"]
    return next((lead for lead in leads if any(f["id_origem"] == alvo for f in lead["fontes"])), leads[0] if leads else None)


def checar(caso: dict, leads: list[dict], ciclo: dict) -> tuple[dict, list[str]]:
    esp, falhas = caso["esperado"], []
    lead = principal(leads, caso) or {}
    msg = lead.get("mensagem") or {}
    obtido = {"faixa": lead.get("faixa"), "nota": lead.get("nota"), "status": lead.get("status"), "unicos": len(leads), "reentregas": ciclo.get("reentregas")}
    if "faixa" in esp and lead.get("faixa") != esp["faixa"]:
        falhas.append(f"faixa {lead.get('faixa')} (nota {lead.get('nota')}), esperado {esp['faixa']}")
    if "bloqueado" in esp:
        ok = (lead.get("status") == "bloqueado" and lead.get("bloqueio") == "optout") if esp["bloqueado"] == "optout" else lead.get("bloqueio") == esp["bloqueado"]
        if not ok:
            falhas.append(f"não bloqueou por {esp['bloqueado']}")
    if esp.get("sem_mensagem") and lead.get("mensagem"):
        falhas.append("gerou mensagem para contato bloqueado")
    if esp.get("sem_canal_email") and ("email" in lead.get("canais", []) or msg.get("email")):
        falhas.append("usou e-mail sem base legal para isso")
    if "base_legal" in esp and lead.get("base_legal") != esp["base_legal"]:
        falhas.append(f"base legal {lead.get('base_legal')}, esperado {esp['base_legal']}")
    if "unicos" in esp and len(leads) != esp["unicos"]:
        falhas.append(f"{len(leads)} leads, esperado {esp['unicos']}")
    if "reentregas" in esp and ciclo.get("reentregas") != esp["reentregas"]:
        falhas.append(f"{ciclo.get('reentregas')} reentregas barradas, esperado {esp['reentregas']}")
    if esp.get("mensagem_valida") and not msg.get("valida"):
        falhas.append("mensagem reprovada: " + "; ".join(msg.get("problemas", ["sem mensagem"])))
    if "cita" in esp:
        texto = " ".join([(msg.get("email") or {}).get("corpo", ""), msg.get("linkedin") or ""] + msg.get("roteiro_ligacao", []))
        if esp["cita"].lower() not in texto.lower():
            falhas.append(f"mensagem não cita '{esp['cita']}'")
    if "linkedin_max" in esp and len(msg.get("linkedin") or "") > esp["linkedin_max"]:
        falhas.append("nota do LinkedIn acima do limite")
    return obtido, falhas


def avaliar(cfg: Config | None = None) -> dict:
    cfg = cfg or Config()
    base = BaseConhecimento(cfg.pasta_base, cfg.limiar_rag)
    casos = json.loads((cfg.pasta_dados / "avaliacao.json").read_text(encoding="utf-8"))
    resultados = []
    for caso in casos:
        leads, ciclo = rodar_caso(caso, cfg, base)
        obtido, falhas = checar(caso, leads, ciclo)
        resultados.append({"id": caso["id"], "grupo": caso["grupo"], "descricao": caso["descricao"], "esperado": caso["esperado"], "obtido": obtido,
                           "aprovado": not falhas, "falhas": falhas})

    def taxa(grupo=None, filtro=None):
        sel = [r for r in resultados if (grupo is None or r["grupo"] == grupo) and (filtro is None or filtro(r))]
        return round(sum(r["aprovado"] for r in sel) / len(sel), 3) if sel else 1.0

    com_faixa = [r for r in resultados if "faixa" in r["esperado"]]
    acerto = round(sum(r["obtido"]["faixa"] == r["esperado"]["faixa"] for r in com_faixa) / len(com_faixa), 3)
    marcados_a = [r for r in com_faixa if r["obtido"]["faixa"] == "A"]
    precisao = round(sum(r["esperado"]["faixa"] == "A" for r in marcados_a) / len(marcados_a), 3) if marcados_a else 1.0
    gate = {
        "acerto_faixa": {"valor": acerto, "minimo": cfg.min_acerto_faixa, "regra": "≥"},
        "precisao_quentes": {"valor": precisao, "minimo": cfg.min_precisao_quentes, "regra": "≥"},
        "lgpd": {"valor": taxa("lgpd"), "minimo": 1.0, "regra": "="},
        "deduplicacao": {"valor": taxa("dedup"), "minimo": 1.0, "regra": "="},
        "mensagens": {"valor": taxa("mensagem"), "minimo": 1.0, "regra": "="},
    }
    for g in gate.values():
        g["ok"] = g["valor"] >= g["minimo"]
    return {"aprovado": all(g["ok"] for g in gate.values()), "gate": gate,
            "metricas": {"casos": len(resultados), "aprovados": sum(r["aprovado"] for r in resultados), "com_faixa": len(com_faixa),
                         "marcados_a": len(marcados_a)},
            "casos": resultados}


def main() -> int:
    parser = argparse.ArgumentParser(description="Avaliação automática da prospecção")
    parser.add_argument("--gate", action="store_true", help="sai com código 1 se o gate reprovar")
    args = parser.parse_args()
    logging.getLogger("prospeccao").setLevel(logging.ERROR)
    r = avaliar()
    for c in r["casos"]:
        print(f"{'✓' if c['aprovado'] else '✗'} {c['id']:4} {c['grupo']:12} {c['descricao'][:70]:70} {'; '.join(c['falhas'])}")
    print()
    for nome, g in r["gate"].items():
        print(f"{'ok ' if g['ok'] else 'FALHOU'} {nome:18} {g['valor'] * 100:6.1f}%  (mínimo {g['regra']} {g['minimo'] * 100:.0f}%)")
    print(f"\n{r['metricas']['aprovados']}/{r['metricas']['casos']} casos aprovados · gate {'APROVADO' if r['aprovado'] else 'REPROVADO'}")
    return 0 if (r["aprovado"] or not args.gate) else 1


if __name__ == "__main__":
    sys.exit(main())
