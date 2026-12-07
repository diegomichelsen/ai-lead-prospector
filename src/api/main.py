"""
API da prospecção: as etapas do ciclo expostas para o n8n, as ações do vendedor e o simulador ao vivo.

    uvicorn src.api.main:app --port 8000
        http://localhost:8000/painel/   painel do vendedor (▶ Executar dispara os ciclos pelos webhooks do n8n)
        http://localhost:8000/docs      Swagger

Fluxo ao vivo: o simulador chama /simulador/disparar → para cada janela de 6 h ele chama o webhook do
n8n (/webhook/prospeccao) → o workflow chama /ciclo/abrir, /ciclo/{n}/captar … /ciclo/{n}/fechar e,
se houver lead quente ou fonte com falha, /alertas/enviar. No fim, o webhook /relatorios gera e envia
os relatórios. O painel acompanha lendo /estado. Sem n8n no ar, o mesmo fluxo roda direto na API.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.avaliacao import avaliar
from src.config import VERSAO, Config
from src.motor import ETAPAS, ErroFluxo, Motor
from src.observabilidade import Execucao
from src.prospeccao import fim_do_dia, montar_motor, montar_payload
from src.relatorios import gerar_relatorios
from src.vendedor import trabalhar_fila

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("prospeccao")

CFG = Config()
app = FastAPI(title="Prospecção inteligente de leads B2B", version=VERSAO,
              description="Etapas do ciclo de prospecção expostas para o n8n, fila do vendedor e simulador. Dados 100% fictícios.")
_estado: dict[str, Any] = {"motor": None, "ex": None, "relatorios": {}, "entregas": [], "avaliacao": None,
                           "execucao": {"rodando": False, "modo": None, "inicio": None, "fim": None, "ciclo": None}}
_lock = threading.Lock()


def motor() -> Motor:
    with _lock:
        if _estado["motor"] is None:
            _estado["ex"] = Execucao()
            _estado["motor"] = montar_motor(CFG, _estado["ex"], reiniciar=False)
        return _estado["motor"]


def agora_simulado(m: Motor) -> str:
    """Hora 'de negócio' da demo: o fim da última janela processada (ações humanas entram nessa linha do tempo)."""
    ciclos = m.banco.ciclos()
    fim = datetime.fromisoformat(ciclos[-1]["fim"]) if ciclos else m.inicio
    return (fim - timedelta(minutes=30)).isoformat(timespec="seconds")


# ---------------------------------------------------------------- modelos
class Abrir(BaseModel):
    ciclo: int | None = Field(None, description="janela a processar; vazio = próxima pendente (uso do agendador)")


class Aprovar(BaseModel):
    por: str = "Vendedor"
    assunto: str | None = None
    corpo: str | None = None
    linkedin: str | None = None


class Contato(BaseModel):
    por: str = "Vendedor"
    canal: str | None = None


class Status(BaseModel):
    status: str
    por: str = "Vendedor"
    detalhe: str = ""


class Anotacao(BaseModel):
    texto: str = Field(min_length=1, max_length=1000)
    por: str = "Vendedor"


class AlertaRef(BaseModel):
    ciclo: int


class Disparo(BaseModel):
    reiniciar: bool = True
    atraso_ms: int | None = None
    via_n8n: bool = True


@app.get("/health")
def health() -> dict:
    m = motor()
    return {"status": "ok", "versao": VERSAO, "redator": m.redator.nome if m.redator else "modelo determinístico", "banco": m.banco.caminho}


# ---------------------------------------------------------------- etapas chamadas pelo n8n
def _etapa(fn, *args):
    try:
        return fn(*args)
    except ErroFluxo as e:
        raise HTTPException(409, str(e)) from e


@app.post("/ciclo/abrir", tags=["n8n"])
def abrir(corpo: Abrir | None = None) -> dict:
    r = motor().abrir((corpo or Abrir()).ciclo)
    _estado["execucao"]["ciclo"] = r.get("ciclo")
    return r


@app.post("/ciclo/{n}/{etapa}", tags=["n8n"])
def etapa(n: int, etapa: str) -> dict:
    if etapa not in ETAPAS:
        raise HTTPException(404, f"Etapa desconhecida: {etapa}. Use {', '.join(ETAPAS)}")
    m = motor()
    if etapa == "fechar":
        r = _etapa(m.fechar, n, False)
        r["tem_alerta"] = bool(r["alertas"])
        return r
    return _etapa(getattr(m, etapa), n)


@app.post("/alertas/enviar", tags=["n8n"])
def alertas_enviar(ref: AlertaRef) -> dict:
    m = motor()
    enviados = [m.enviar_alerta(a, " via n8n") for a in m.alertas if a["ciclo"] == ref.ciclo and a["modo"] == "pendente"]
    return {"enviados": len(enviados), "alertas": enviados}


@app.post("/alertas/falha-fluxo", tags=["n8n"])
def falha_fluxo(corpo: dict[str, Any]) -> dict:
    """Chamado pelo workflow de erro do n8n (Error Trigger) quando qualquer nó do ciclo falha de vez."""
    m = motor()
    wf = (corpo.get("workflow") or {}).get("name", "workflow")
    erro = ((corpo.get("execution") or {}).get("error") or {}).get("message", "erro sem mensagem")
    a = {"ciclo": _estado["execucao"].get("ciclo"), "tipo": "falha_fluxo", "mensagem": f"n8n: {wf} falhou ({erro})", "modo": "pendente"}
    m.alertas.append(a)
    return m.enviar_alerta(a, " via n8n")


@app.post("/relatorios/{tipo}", tags=["n8n"])
def relatorio(tipo: str, enviar: bool = True) -> dict:
    if tipo not in ("diario", "semanal"):
        raise HTTPException(404, "Use diario ou semanal")
    m = motor()
    ciclos = m.banco.ciclos()
    if not ciclos:
        raise HTTPException(409, "Nenhum ciclo processado ainda")
    hoje = datetime.fromisoformat(ciclos[-1]["inicio"]).date()
    # ao vivo, os relatórios vão para output/relatorios (o docs/ guarda a última execução publicada)
    rel, entregas = gerar_relatorios(m.banco.leads(), m.banco.historico(), ciclos, m.alertas, hoje, replace(CFG, pasta_docs=CFG.pasta_saida), enviar)
    _estado["relatorios"][tipo] = {**rel[tipo], "html": f"/output/relatorios/{tipo}.html", "pdf": f"/output/relatorios/{tipo}.pdf"}
    nova = [e for e in entregas if tipo in e["arquivo"]]
    _estado["entregas"] = [e for e in _estado["entregas"] if tipo not in e.get("arquivo", "")] + nova
    m.ex.evento(f"Relatório {'diário' if tipo == 'diario' else 'semanal'} gerado via n8n (HTML + PDF) · e-mail: {nova[0]['modo'] if nova else 'não enviado'}")
    return {"tipo": tipo, "periodo": rel[tipo]["periodo"], "kpis": rel[tipo]["kpis"], "html": _estado["relatorios"][tipo]["html"],
            "pdf": _estado["relatorios"][tipo]["pdf"], "email": nova[0]["modo"] if nova else None}


# ---------------------------------------------------------------- fila e ações do vendedor
@app.get("/leads", tags=["vendedor"])
def listar(faixa: str | None = None, status: str | None = None) -> list[dict]:
    return motor().banco.leads(faixa=faixa, status=status)


@app.get("/fila/hoje", tags=["vendedor"])
def fila() -> list[dict]:
    return [lead for lead in motor().banco.leads() if lead["status"] in ("aguardando_aprovacao", "revisao")]


@app.get("/leads/{lid}", tags=["vendedor"])
def lead(lid: str) -> dict:
    x = motor().banco.lead(lid)
    if not x:
        raise HTTPException(404, "Lead não encontrado")
    return {**x, "historico": motor().banco.historico(lid)}


def _acao(fn, lid, *args):
    try:
        return fn(lid, *args)
    except KeyError as e:
        raise HTTPException(404, "Lead não encontrado") from e
    except ErroFluxo as e:
        raise HTTPException(409, str(e)) from e


@app.post("/leads/{lid}/aprovar", tags=["vendedor"])
def aprovar(lid: str, a: Aprovar) -> dict:
    m = motor()
    editada = None
    if a.corpo or a.linkedin:
        atual = (m.banco.lead(lid) or {}).get("mensagem") or {}
        editada = {"linkedin": a.linkedin or atual.get("linkedin")}
        if atual.get("email"):
            editada["email"] = {"assunto": a.assunto or atual["email"]["assunto"], "corpo": a.corpo or atual["email"]["corpo"]}
    return _acao(m.aprovar, lid, a.por, agora_simulado(m), editada)


@app.post("/leads/{lid}/contato", tags=["vendedor"])
def contato(lid: str, c: Contato) -> dict:
    """Registra que a pessoa enviou a mensagem aprovada. Sem aprovação: 409 (o sistema nunca envia sozinho)."""
    m = motor()
    return _acao(m.registrar_contato, lid, c.por, agora_simulado(m), c.canal)


@app.post("/leads/{lid}/status", tags=["vendedor"])
def status(lid: str, s: Status) -> dict:
    m = motor()
    return _acao(m.mudar_status, lid, s.status, s.por, agora_simulado(m), s.detalhe)


@app.post("/leads/{lid}/anotacoes", tags=["vendedor"])
def anotar(lid: str, a: Anotacao) -> dict:
    m = motor()
    return _acao(m.anotar, lid, a.texto, a.por, agora_simulado(m))


# ---------------------------------------------------------------- simulador
def _n8n_disponivel() -> bool:
    try:
        return httpx.get(CFG.n8n_webhook_base.replace("/webhook", "/healthz"), timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _rodar(d: Disparo, via_n8n: bool) -> None:
    m, ex = motor(), _estado["ex"]
    atraso = (CFG.atraso_demo_ms if d.atraso_ms is None else d.atraso_ms) / 1000
    cliente = httpx.Client(timeout=120)
    try:
        ex.evento(f"Simulação ao vivo: {len(m.janelas)} janelas de {CFG.intervalo_horas} h " + ("pelo webhook do n8n" if via_n8n else "direto na API (n8n fora do ar)"))
        for n in m.janelas:
            _estado["execucao"]["ciclo"] = n
            if via_n8n:
                cliente.post(f"{CFG.n8n_webhook_base}/prospeccao", json={"ciclo": n}).raise_for_status()
            else:
                m.rodar_ciclo(n)
            dia = fim_do_dia(m, n)
            if dia and n != max(m.janelas):
                trabalhar_fila(m, dia)
            time.sleep(atraso)
        for tipo in ("diario", "semanal"):
            if via_n8n:
                cliente.post(f"{CFG.n8n_webhook_base}/relatorios", json={"tipo": tipo}).raise_for_status()
            else:
                relatorio(tipo)
    except Exception:  # noqa: BLE001
        log.exception("Falha na simulação")
        ex.evento("Simulação interrompida por erro (veja o log da API)", "ERROR")
    finally:
        cliente.close()
        _estado["execucao"].update(rodando=False, fim=time.time())


@app.post("/simulador/disparar", tags=["simulador"])
def disparar(d: Disparo | None = None) -> dict:
    d = d or Disparo()
    if _estado["execucao"]["rodando"]:
        raise HTTPException(409, "Simulação já em andamento")
    m = motor()
    if d.reiniciar:
        _estado["ex"] = Execucao()
        m.ex = _estado["ex"]
        m.reiniciar()
        _estado["relatorios"], _estado["entregas"] = {}, []
    via_n8n = d.via_n8n and _n8n_disponivel()
    _estado["execucao"].update(rodando=True, modo="n8n" if via_n8n else "api", inicio=time.time(), fim=None, ciclo=None)
    threading.Thread(target=_rodar, args=(d, via_n8n), daemon=True).start()
    return {"iniciado": True, "via_n8n": via_n8n, "ciclos": len(m.janelas)}


@app.get("/estado", tags=["simulador"])
def estado() -> dict:
    m = motor()
    if _estado["avaliacao"] is None:
        _estado["avaliacao"] = avaliar(CFG)
    p = montar_payload(m, _estado["ex"], _estado["relatorios"], _estado["avaliacao"], _estado["entregas"], parcial=_estado["execucao"]["rodando"])
    p["execucao"] = dict(_estado["execucao"])
    return p


CFG.pasta_saida.mkdir(parents=True, exist_ok=True)
app.mount("/output", StaticFiles(directory=str(CFG.pasta_saida)), name="output")
app.mount("/painel", StaticFiles(directory=str(CFG.pasta_docs), html=True), name="painel")


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/painel/")
