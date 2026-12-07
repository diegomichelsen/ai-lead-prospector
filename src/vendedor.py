"""
Vendedor simulado da demonstração: em dia útil, de manhã, trabalha a fila acumulada até o dia anterior.

As ações passam pelas mesmas travas do motor (aprovar → registrar contato → status), então o
funil da demo é preenchido pelo fluxo real. As probabilidades são fixas e o sorteio usa o id do
lead como semente: a mesma execução sempre gera o mesmo funil. Sábado e domingo ninguém trabalha a
fila, e na segunda-feira (o "hoje" da demo) o vendedor ainda não começou: a fila "contatar hoje"
tem o que chegou desde sexta de manhã.
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta

VENDEDOR = "Lia Torres (vendedora simulada)"
P_APROVAR = {"A": 0.95, "B": 0.6}
P_RESPOSTA = {"A": 0.45, "B": 0.2}
P_REUNIAO = 0.5
ANOTACOES_REUNIAO = ["Pediu proposta de piloto de 4 semanas na conciliação bancária.", "Reunião com o diretor e o time de operações na próxima terça.",
                     "Quer ver o case do setor antes de envolver o financeiro.", "Pediu orçamento e prazo para integrar com o ERP atual."]
ANOTACOES_RESPOSTA = ["Respondeu pedindo material por e-mail.", "Disse que o tema entra no planejamento do próximo trimestre.",
                      "Encaminhou para o gerente de operações."]


def _rng(lead_id: str, dia: str) -> random.Random:
    return random.Random(int(hashlib.sha1(f"{lead_id}{dia}".encode()).hexdigest()[:8], 16))


def trabalhar_fila(motor, dia: str) -> dict:
    """Ações do vendedor na manhã seguinte a `dia` (AAAA-MM-DD), só sobre leads que chegaram até `dia`."""
    manha = datetime.fromisoformat(dia + "T09:00:00-03:00") + timedelta(days=1)
    feitos = {"aprovados": 0, "contatados": 0, "responderam": 0, "reunioes": 0}
    if manha.weekday() >= 5:  # sábado ou domingo
        return feitos
    fila = [lead for lead in motor.banco.leads(status="aguardando_aprovacao") if lead["dia"] <= dia]
    for i, lead in enumerate(sorted(fila, key=lambda x: -x["nota"])):
        r = _rng(lead["id"], dia)
        if r.random() > P_APROVAR.get(lead["faixa"], 0):
            continue
        t = manha + timedelta(minutes=7 * i)
        motor.aprovar(lead["id"], VENDEDOR, t.isoformat(timespec="seconds"))
        motor.registrar_contato(lead["id"], VENDEDOR, (t + timedelta(minutes=3)).isoformat(timespec="seconds"))
        feitos["aprovados"] += 1
        feitos["contatados"] += 1
        if r.random() < P_RESPOSTA.get(lead["faixa"], 0):
            t2 = t + timedelta(hours=r.randint(2, 7))
            motor.mudar_status(lead["id"], "respondeu", "lead", t2.isoformat(timespec="seconds"), "respondeu à mensagem")
            feitos["responderam"] += 1
            if r.random() < P_REUNIAO:
                motor.mudar_status(lead["id"], "reuniao", VENDEDOR, (t2 + timedelta(minutes=40)).isoformat(timespec="seconds"), "reunião agendada")
                motor.anotar(lead["id"], r.choice(ANOTACOES_REUNIAO), VENDEDOR, (t2 + timedelta(minutes=41)).isoformat(timespec="seconds"))
                feitos["reunioes"] += 1
            else:
                motor.anotar(lead["id"], r.choice(ANOTACOES_RESPOSTA), VENDEDOR, (t2 + timedelta(minutes=5)).isoformat(timespec="seconds"))
    if feitos["aprovados"]:
        motor.ex.evento(f"Vendedor (simulado) trabalhou a fila de {dia[8:10]}/{dia[5:7]}: {feitos['aprovados']} aprovados e contatados, "
                        f"{feitos['responderam']} responderam, {feitos['reunioes']} reuniões")
    return feitos
