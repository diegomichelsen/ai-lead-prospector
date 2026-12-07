"""
Motor do ciclo de prospecção (o mesmo código roda direto em Python ou chamado etapa a etapa pelo n8n).

Um ciclo cobre uma janela de INTERVALO_HORAS (6 h → 4 ciclos por dia, 28 na semana da demo):

    abrir → captar → deduplicar → enriquecer → qualificar → mensagens → fechar

- captar: cada conector lê a janela desde o cursor da fonte (com sobreposição), com retry e backoff;
  falha esgotada gera alerta e o cursor fica parado, então o próximo ciclo recupera sem perda.
- deduplicar: idempotência por (fonte, id de origem) + casamento por e-mail, LinkedIn ou nome + domínio.
  Sinal novo de uma empresa (vaga, notícia) requalifica os leads dela que já existiam.
- enriquecer: empresa (CNPJ aberto), cargo (senioridade/área), base legal e canais permitidos.
- qualificar: opt-out e concorrente primeiro; depois nota 0-100 com motivo e citação do ICP.
- mensagens: A e B recebem mensagem sugerida, validada, que espera a aprovação do vendedor.
- fechar: resumo do ciclo, alerta de leads quentes e de fonte com falha (Slack ou simulado).

Ações humanas (aprovar, registrar contato, mudar status, anotar) também passam por aqui, com as
mesmas travas: nada é marcado como enviado sem aprovação de uma pessoa.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from src.banco import Banco
from src.enriquecimento import BaseEmpresas, classificar_cargo, email_pessoal, grupo_setor, porte
from src.fontes import FONTES, Conector, Dados, buscar_com_retry
from src.mensagens import analise, gerar
from src.observabilidade import Execucao, LogEstruturado, enviar_alerta
from src.qualificacao import FAIXAS, ROTULO_SINAL, descrever_sinal, qualificar
from src.texto import chave_nome, dominio_email, email_canonico, primeiro_nome, telefone_e164

BRT = timezone(timedelta(hours=-3))
INICIO = datetime(2026, 12, 1, tzinfo=BRT)
DIAS = 7
STATUS_VENDEDOR = {"aprovado", "contatado", "respondeu", "reuniao", "perdido"}
ETAPAS = ["captar", "deduplicar", "enriquecer", "qualificar", "mensagens", "fechar"]
ROTULO_STATUS = {"aguardando_aprovacao": "Aguardando aprovação", "revisao": "Revisar mensagem", "nutricao": "Nutrição", "descartado": "Descartado",
                 "bloqueado": "Bloqueado (LGPD)", "aprovado": "Aprovado", "contatado": "Contatado", "respondeu": "Respondeu", "reuniao": "Reunião marcada",
                 "perdido": "Perdido", "qualificado": "Qualificado"}


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def rotulo_janela(ini: datetime, fim: datetime) -> str:
    return f"{ini:%d/%m} · {ini:%H}h–{fim.hour or 24:02d}h"


class ErroFluxo(Exception):
    """Ação humana fora do fluxo permitido (ex.: registrar envio sem aprovação)."""


class Motor:
    def __init__(self, cfg, dados: Dados, banco: Banco, base, ex: Execucao | None = None, auditoria: LogEstruturado | None = None,
                 redator=None, inicio: datetime = INICIO, dias: int = DIAS):
        self.cfg, self.dados, self.banco, self.base = cfg, dados, banco, base
        self.ex = ex or Execucao()
        self.auditoria = auditoria or LogEstruturado(None)
        self.redator = redator
        self.empresas = BaseEmpresas(dados.empresas)
        self.inicio = inicio
        passo = timedelta(hours=cfg.intervalo_horas)
        n = int(timedelta(days=dias) / passo)
        self.janelas = {i + 1: (inicio + passo * i, inicio + passo * (i + 1)) for i in range(n)}
        self.lotes: dict[int, dict] = {}
        self.alertas: list[dict] = []
        self.reiniciar_conectores()
        self.optout_emails = {email_canonico(o["contato"]) for o in dados.optout if not o["contato"].startswith("@")}
        self.optout_dominios = {o["contato"].lstrip("@").lower() for o in dados.optout if o["contato"].startswith("@")}
        # perfil público não tem e-mail: o opt-out também casa por nome + domínio do e-mail que pediu a remoção
        self.optout_nomes = {(chave_nome(e.split("@")[0].replace(".", " ")), e.split("@")[1]) for e in self.optout_emails if "@" in e}

    def reiniciar_conectores(self) -> None:
        self.conectores = {n: Conector(n, self.dados.registros.get(n, []), self.dados.incidentes) for n in FONTES}

    def reiniciar(self) -> None:
        self.banco.reiniciar()
        self.lotes, self.alertas = {}, []
        self.reiniciar_conectores()

    # ------------------------------------------------------------------ utilidades
    def _ev(self, msg: str, nivel: str = "INFO", **extra) -> None:
        self.ex.evento(msg, nivel, **extra)

    def proximo_pendente(self) -> int | None:
        feitos = {c["n"] for c in self.banco.ciclos()}
        return next((n for n in self.janelas if n not in feitos), None)

    def lote(self, n: int) -> dict:
        if n not in self.lotes:
            raise ErroFluxo(f"Ciclo {n} não foi aberto")
        return self.lotes[n]

    # ------------------------------------------------------------------ 0. abrir
    def abrir(self, n: int | None = None) -> dict:
        n = n or self.proximo_pendente()
        if n is None or n not in self.janelas:
            return {"ciclo": None, "mensagem": "Nenhuma janela pendente"}
        ini, fim = self.janelas[n]
        self.ex.ciclo = n
        self.lotes[n] = {"brutos": [], "sinais": [], "tocados": [], "fontes": {}, "falhas": [], "promovidos": [], "quentes": [],
                         "resumo": {"captados": 0, "reentregas": 0, "novos": 0, "mesclados": 0, "sinais_novos": 0, "requalificados": 0,
                                    "bloqueados": 0, "descartados": 0, "mensagens": 0, "mensagens_reprovadas": 0}}
        self._ev(f"Ciclo {n}/{len(self.janelas)} aberto · janela {rotulo_janela(ini, fim)}")
        return {"ciclo": n, "inicio": iso(ini), "fim": iso(fim), "rotulo": rotulo_janela(ini, fim), "total": len(self.janelas)}

    # ------------------------------------------------------------------ 1. captar
    def captar(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        with self.ex.etapa("captar"):
            for nome, conector in self.conectores.items():
                cursor = self.banco.cursor(nome)
                desde = datetime.fromisoformat(cursor) - timedelta(minutes=self.cfg.sobreposicao_min) if cursor else self.inicio
                regs, tentativas, erro = buscar_com_retry(conector, desde, fim, n, self.cfg.tentativas_fonte, self.cfg.espera_retry_ms, self._ev)
                if regs is None:
                    lote["fontes"][nome] = {"ok": False, "tentativas": tentativas, "erro": erro, "registros": 0}
                    lote["falhas"].append({"fonte": nome, "nome": FONTES[nome]["nome"], "erro": erro, "tentativas": tentativas})
                    parado = f"{datetime.fromisoformat(cursor):%d/%m %Hh}" if cursor else "o início"
                    self._ev(f"{FONTES[nome]['nome']}: {tentativas} tentativas sem sucesso · cursor mantido em {parado} para recuperar no próximo ciclo", "ERROR")
                    continue
                self.banco.avancar_cursor(nome, iso(fim))
                lote["fontes"][nome] = {"ok": True, "tentativas": tentativas, "registros": len(regs)}
                if tentativas > 1:
                    self._ev(f"{FONTES[nome]['nome']}: recuperada na tentativa {tentativas} (retry com backoff)", "WARNING")
                destino = lote["sinais"] if FONTES[nome]["tipo"] == "sinal" else lote["brutos"]
                destino.extend(regs)
            lote["resumo"]["captados"] = len(lote["brutos"]) + len(lote["sinais"])
            partes = [f"{FONTES[k]['nome'].split(' ')[0].lower()} {v['registros']}" for k, v in lote["fontes"].items() if v["ok"]]
            self._ev(f"Captação: {lote['resumo']['captados']} registros ({', '.join(partes)})")
        return {"ciclo": n, "captados": lote["resumo"]["captados"], "fontes": lote["fontes"], "falhas": lote["falhas"]}

    # ------------------------------------------------------------------ 2. deduplicar
    def _novo_lead(self, r: dict, chave: str, dominio: str, email: str, em: str, n: int) -> dict:
        base_id = f"{chave}|{dominio or email or r.get('linkedin_url', '')}"
        return {"id": "LD-" + hashlib.sha1(base_id.encode()).hexdigest()[:8].upper(), "nome": r["nome"], "primeiro_nome": primeiro_nome(r["nome"]),
                "chave_nome": chave, "dominio": dominio, "email": None, "telefone": None, "linkedin": None, "fontes": [], "fontes_nomes": [],
                "sinais_proprios": [], "consentimento": None, "criado_em": em, "dia": em[:10], "criado_ciclo": n, "status": "novo",
                "nota": None, "faixa": None, "historico_nota": [], "anotacoes": []}

    def _mesclar(self, lead: dict, r: dict, em: str) -> None:
        fonte = r["fonte"]
        lead["fontes"].append({"fonte": fonte, "id_origem": r["id_origem"], "em": em, "base_legal": FONTES[fonte]["base_legal"]})
        lead["fontes_nomes"] = sorted({f["fonte"] for f in lead["fontes"]})
        if len(r.get("nome", "").split()) > len(lead["nome"].split()):
            lead["nome"] = r["nome"]  # guarda a forma mais completa do nome
        email = email_canonico(r.get("email"))
        if email and (not lead.get("email") or (email_pessoal(lead["email"]) and not email_pessoal(email))):
            lead["email"] = email
        if r.get("telefone") and not lead.get("telefone"):
            lead["telefone"] = telefone_e164(r["telefone"])
        if r.get("linkedin_url"):
            lead["linkedin"] = r["linkedin_url"]
        if r.get("cargo"):
            lead["cargo"] = r["cargo"]
        lead["empresa_informada"] = lead.get("empresa_informada") or r.get("empresa")
        if r.get("consentimento") and FONTES[fonte]["base_legal"] == "consentimento":
            lead["consentimento"] = {"fonte": fonte, "em": em, "texto": r.get("consentimento_texto") or f"inscrição: {r.get('evento', '')}".strip()}
        if fonte == "formulario_site" and r.get("pagina"):
            lead["sinais_proprios"].append({"tipo": r["pagina"], "titulo": ROTULO_SINAL.get(r["pagina"], r["pagina"]), "data": em, "fonte": fonte})
        if fonte == "webinar":
            tipo = "webinar_presenca" if r.get("tipo") == "presenca" else "webinar_inscricao"
            lead["sinais_proprios"].append({"tipo": tipo, "titulo": f"{ROTULO_SINAL[tipo]} ({r.get('evento', 'webinar')})", "data": em, "fonte": fonte})

    def deduplicar(self, n: int) -> dict:
        lote = self.lote(n)
        res = lote["resumo"]
        tocados = dict.fromkeys(lote["tocados"])
        with self.ex.etapa("deduplicar"):
            for s in lote["sinais"]:
                sinal = {"fonte": s["fonte"], "id_origem": s["id_origem"], "dominio": s["dominio"], "tipo": s.get("tipo", "vaga"),
                         "titulo": s["titulo"], "data": s[FONTES[s["fonte"]]["campo_data"]]}
                if not self.banco.inserir_sinal(sinal, n):
                    res["reentregas"] += 1
                    continue
                res["sinais_novos"] += 1
                for lid in self.banco.ids_do_dominio(s["dominio"]):
                    if lid not in tocados:
                        res["requalificados"] += 1
                    tocados[lid] = None
            for r in sorted(lote["brutos"], key=lambda r: r[FONTES[r["fonte"]]["campo_data"]]):
                if not self.banco.registrar_captura(r["fonte"], r["id_origem"], n):
                    res["reentregas"] += 1  # mesma (fonte, id de origem): já processado, não faz nada
                    continue
                em = r[FONTES[r["fonte"]]["campo_data"]]
                email = email_canonico(r.get("email"))
                corp = email if email and not email_pessoal(email) else ""
                empresa = self.empresas.achar(corp, r.get("empresa"))
                dominio = empresa["dominio"] if empresa else dominio_email(corp)
                chave = chave_nome(r["nome"])
                lid = self.banco.achar(email=email, linkedin=r.get("linkedin_url", ""), chave_nome=chave, dominio=dominio)
                if lid:
                    lead = self.banco.lead(lid)
                    res["mesclados"] += 1
                    self.banco.historico_add(lid, em, n, lead["status"], lead["status"], "motor", f"mesclado: mesma pessoa veio de {FONTES[r['fonte']]['nome']}")
                else:
                    lead = self._novo_lead(r, chave, dominio, email, em, n)
                    res["novos"] += 1
                    self.banco.historico_add(lead["id"], em, n, None, "novo", "motor", f"captado em {FONTES[r['fonte']]['nome']}")
                self._mesclar(lead, r, em)
                self.banco.salvar(lead)
                self.banco.vincular_captura(r["fonte"], r["id_origem"], lead["id"])
                tocados[lead["id"]] = None
            lote["tocados"] = list(tocados)
            self._ev(f"Deduplicação: {res['novos']} leads novos, {res['mesclados']} mesclados (mesma pessoa em outra fonte), "
                     f"{res['reentregas']} reentregas ignoradas · {res['sinais_novos']} sinais novos" +
                     (f", {res['requalificados']} leads existentes para requalificar" if res["requalificados"] else ""))
        return {"ciclo": n, **{k: res[k] for k in ("novos", "mesclados", "reentregas", "sinais_novos", "requalificados")}, "tocados": len(tocados)}

    # ------------------------------------------------------------------ 3. enriquecer
    def enriquecer(self, n: int) -> dict:
        lote = self.lote(n)
        sem_empresa = 0
        with self.ex.etapa("enriquecer"):
            for lid in lote["tocados"]:
                lead = self.banco.lead(lid)
                corp = lead["email"] if lead.get("email") and not email_pessoal(lead["email"]) else ""
                e = self.empresas.achar(corp, lead.get("empresa_informada"))
                if e:
                    lead.update({"empresa": e["nome_fantasia"], "dominio": e["dominio"], "cnpj": e["cnpj"], "setor": e["setor"], "cnae": e["cnae"],
                                 "funcionarios": e["funcionarios"], "cidade": e["cidade"], "uf": e["uf"], "telefone_comercial": e["telefone_comercial"]})
                else:
                    sem_empresa += 1
                    lead.setdefault("empresa", lead.get("empresa_informada"))
                lead["setor_grupo"] = grupo_setor(lead.get("setor"))
                lead["porte"] = porte(lead.get("funcionarios"))
                lead.update(classificar_cargo(lead.get("cargo")))
                consentiu = bool(lead.get("consentimento"))
                lead["email_tipo"] = None if not lead.get("email") else ("pessoal" if email_pessoal(lead["email"]) else "corporativo")
                lead["base_legal"] = "consentimento" if consentiu else "legitimo_interesse"
                canais = []
                if consentiu and lead["email_tipo"] == "corporativo":
                    canais.append("email")
                if consentiu and lead.get("telefone"):
                    canais.append("telefone")
                if lead.get("linkedin"):
                    canais.append("linkedin")
                if lead.get("telefone_comercial"):
                    canais.append("telefone_comercial")
                lead["canais"] = canais
                self.banco.salvar(lead)
            self._ev(f"Enriquecimento: {len(lote['tocados'])} leads (CNPJ, setor, porte, senioridade, canais pela base legal)" +
                     (f" · {sem_empresa} sem empresa nos dados abertos" if sem_empresa else ""))
        return {"ciclo": n, "enriquecidos": len(lote["tocados"]), "sem_empresa": sem_empresa}

    # ------------------------------------------------------------------ 4. qualificar
    def _optout(self, lead: dict) -> bool:
        email = lead.get("email") or ""
        return (email in self.optout_emails or (lead.get("dominio") or "") in self.optout_dominios or dominio_email(email) in self.optout_dominios
                or (lead.get("chave_nome"), lead.get("dominio")) in self.optout_nomes)

    def qualificar(self, n: int) -> dict:
        lote, (_, fim) = self.lote(n), self.janelas[n]
        res = lote["resumo"]
        por_faixa = {"A": 0, "B": 0, "C": 0, "D": 0}
        with self.ex.etapa("qualificar"):
            for lid in lote["tocados"]:
                lead = self.banco.lead(lid)
                antes = lead["status"]
                quando = iso(min(fim, max(fim - timedelta(minutes=1), datetime.fromisoformat(lead["criado_em"]))))
                if self._optout(lead):
                    if antes != "bloqueado":
                        res["bloqueados"] += 1
                        lead.update({"status": "bloqueado", "bloqueio": "optout", "canais": [], "mensagem": None, "nota": None, "faixa": None,
                                     "motivo": "Pediu para não ser contatado (lista de opt-out): mantido só para supressão."})
                        self.banco.historico_add(lid, quando, n, antes, "bloqueado", "motor", "opt-out (LGPD)")
                        self._ev(f"LGPD: {lead['nome']} ({lead.get('empresa')}) está na lista de opt-out · bloqueado, nenhuma mensagem gerada", "WARNING")
                    lead["canais"] = []  # o enriquecimento recalcula canais a cada nova captura: bloqueado fica sempre sem canal
                    self.banco.salvar(lead)
                    continue
                q = qualificar(lead, self.banco.sinais_de(lead.get("dominio") or ""), self.cfg, fim)
                nota_antes, faixa_antes, sinais_antes = lead.get("nota"), lead.get("faixa"), lead.get("sinais") or []
                lead.update({"nota": q["nota"], "faixa": q["faixa"], "componentes": q["componentes"], "sinais": q["sinais"], "motivo": q["motivo"],
                             "bloqueio": q["bloqueio"], "potencial": FAIXAS[q["faixa"]]})
                if nota_antes != q["nota"]:
                    lead["historico_nota"].append({"ciclo": n, "em": iso(fim), "nota": q["nota"], "faixa": q["faixa"]})
                    if nota_antes is not None:
                        subiu = q["faixa"] < (faixa_antes or "Z") and q["faixa"] in ("A", "B")
                        lead["nota_mudou_ciclo"] = n
                        if subiu:
                            lote["promovidos"].append(lid)
                            vistos = {s["titulo"] for s in sinais_antes}
                            novo = [descrever_sinal(s) for s in q["sinais"] if s["titulo"] not in vistos]
                            self._ev(f"Requalificação: {lead['nome']} ({lead['empresa']}) subiu de {nota_antes} ({faixa_antes}) para {q['nota']} ({q['faixa']})"
                                     + (f" · sinal novo: {', '.join(novo)}" if novo else ""), "INFO", lead=lid)
                por_faixa[q["faixa"]] += 1
                if q["bloqueio"] == "concorrente":
                    novo_status = "descartado"
                    if antes != "descartado":
                        res["descartados"] += 1
                        self._ev(f"Exclusão do ICP: {lead['empresa']} é concorrente direto · descartado sem mensagem", "WARNING")
                elif antes in STATUS_VENDEDOR:
                    novo_status = antes  # o vendedor já está cuidando: só atualiza a nota
                elif q["faixa"] in ("A", "B"):
                    novo_status = "qualificado" if antes not in ("aguardando_aprovacao", "revisao") or lead.get("nota_mudou_ciclo") == n else antes
                else:
                    novo_status = "nutricao" if q["faixa"] == "C" else "descartado"
                if q["faixa"] == "A" and faixa_antes != "A" and novo_status not in STATUS_VENDEDOR and novo_status != "descartado":
                    lote["quentes"].append(lid)
                if q["faixa"] in ("A", "B", "C") and not q["bloqueio"]:
                    lead["analise"] = analise(lead, self.base)
                if novo_status != antes:
                    self.banco.historico_add(lid, quando, n, antes, novo_status, "motor", f"nota {q['nota']} · faixa {q['faixa']}")
                lead["status"] = novo_status
                self.banco.salvar(lead)
                self.auditoria({"ciclo": n, "lead": lid, "nota": q["nota"], "faixa": q["faixa"], "status": novo_status, "base_legal": lead.get("base_legal"),
                                "componentes": [(c["criterio"], c["pontos"]) for c in q["componentes"]], "fontes_icp": sorted({c["fonte"] for c in q["componentes"]})})
            if lote["tocados"]:
                self._ev(f"Qualificação: A {por_faixa['A']} · B {por_faixa['B']} · C {por_faixa['C']} · D {por_faixa['D']} (nota 0-100 com motivo e citação do ICP)")
        return {"ciclo": n, "por_faixa": por_faixa, "bloqueados": res["bloqueados"], "promovidos": len(lote["promovidos"]), "quentes": len(lote["quentes"])}

    # ------------------------------------------------------------------ 5. mensagens
    def mensagens(self, n: int) -> dict:
        lote = self.lote(n)
        res = lote["resumo"]
        with self.ex.etapa("mensagens"):
            for lid in lote["tocados"]:
                lead = self.banco.lead(lid)
                if lead["status"] != "qualificado":
                    continue
                msg = gerar(lead, self.base, self.cfg, self.redator)
                if msg.get("aviso"):
                    self._ev(f"{lead['nome']}: {msg['aviso']}", "WARNING")
                lead["mensagem"] = {**msg, "ciclo": n, "status": "aguardando_aprovacao" if msg["valida"] else "revisao"}
                novo = "aguardando_aprovacao" if msg["valida"] else "revisao"
                self.banco.historico_add(lid, lead["criado_em"] if lead["criado_ciclo"] == n else iso(self.janelas[n][1]), n, "qualificado", novo, "motor",
                                         f"mensagem sugerida ({msg['canal_principal']})" if msg["valida"] else "mensagem reprovada: " + "; ".join(msg["problemas"]))
                lead["status"] = novo
                res["mensagens"] += 1
                if not msg["valida"]:
                    res["mensagens_reprovadas"] += 1
                self.banco.salvar(lead)
            if res["mensagens"]:
                self._ev(f"Mensagens: {res['mensagens']} sugeridas (oferta e case via RAG, opt-out, sem número inventado) · aguardando aprovação do vendedor"
                         + (f" · {res['mensagens_reprovadas']} reprovadas no guardrail" if res["mensagens_reprovadas"] else ""))
        return {"ciclo": n, "mensagens": res["mensagens"], "reprovadas": res["mensagens_reprovadas"]}

    # ------------------------------------------------------------------ 6. fechar
    def fechar(self, n: int, enviar_alertas: bool = True) -> dict:
        """Fecha o ciclo. Pelo n8n (enviar_alertas=False) o envio dos alertas é um nó separado do workflow."""
        lote, (ini, fim) = self.lote(n), self.janelas[n]
        with self.ex.etapa("fechar"):
            alertas = []
            quentes = [self.banco.lead(i) for i in dict.fromkeys(lote["quentes"])]
            if quentes:
                texto = f"{len(quentes)} lead(s) quente(s) para contatar: " + ", ".join(f"{q['nome']} · {q['empresa']} ({q['nota']})" for q in quentes[:4])
                alertas.append({"ciclo": n, "tipo": "leads_quentes", "mensagem": texto, "modo": "pendente"})
            for f in lote["falhas"]:
                texto = f"Fonte {f['nome']} falhou {f['tentativas']}x ({f['erro']}); cursor mantido, recupera no próximo ciclo"
                alertas.append({"ciclo": n, "tipo": "falha_fonte", "mensagem": texto, "modo": "pendente"})
            if enviar_alertas:
                for a in alertas:
                    self.enviar_alerta(a)
            self.alertas.extend(alertas)
            resumo = {**lote["resumo"], "rotulo": rotulo_janela(ini, fim), "fontes": lote["fontes"], "falhas": lote["falhas"],
                      "quentes": [q["id"] for q in quentes], "promovidos": list(dict.fromkeys(lote["promovidos"])), "alertas": alertas,
                      "ms": round(sum(e["ms"] for e in self.ex.etapas if e["ciclo"] == n), 1)}
            self.banco.salvar_ciclo(n, iso(ini), iso(fim), resumo)
            self._ev(f"Ciclo {n} fechado · {resumo['novos']} novos, {len(resumo['quentes'])} quentes, {resumo['ms']} ms")
        self.lotes.pop(n, None)
        return {"ciclo": n, "novos": resumo["novos"], "quentes": len(resumo["quentes"]), "alertas": alertas, "falhas": len(lote["falhas"])}

    def enviar_alerta(self, a: dict, via: str = "") -> dict:
        a["modo"] = enviar_alerta(a["mensagem"], self.cfg.slack_webhook_url)
        self._ev(f"Alerta{via} ({a['modo']}): {a['mensagem']}", "WARNING" if a["tipo"] == "falha_fonte" else "INFO")
        return a

    def rodar_ciclo(self, n: int | None = None) -> dict:
        aberto = self.abrir(n)
        if aberto["ciclo"] is None:
            return aberto
        n = aberto["ciclo"]
        for etapa in ETAPAS:
            getattr(self, etapa)(n)
        return self.banco.ciclos()[-1]

    # ------------------------------------------------------------------ ações humanas (com travas)
    def aprovar(self, lid: str, por: str, quando: str, mensagem_editada: dict | None = None) -> dict:
        lead = self._lead(lid)
        if lead["status"] not in ("aguardando_aprovacao", "revisao"):
            raise ErroFluxo(f"Só dá para aprovar lead aguardando aprovação (status atual: {ROTULO_STATUS.get(lead['status'], lead['status'])})")
        if mensagem_editada:
            lead["mensagem"] = {**lead["mensagem"], **mensagem_editada, "editada_por": por}
        elif lead["status"] == "revisao":
            raise ErroFluxo("Mensagem reprovada no guardrail: edite antes de aprovar")
        lead["mensagem"]["status"] = "aprovada"
        lead["mensagem"]["aprovada_por"], lead["mensagem"]["aprovada_em"] = por, quando
        return self._mudar(lead, "aprovado", por, quando, "mensagem aprovada")

    def registrar_contato(self, lid: str, por: str, quando: str, canal: str | None = None) -> dict:
        lead = self._lead(lid)
        if lead["status"] != "aprovado":
            raise ErroFluxo("Envio bloqueado: a mensagem precisa ser aprovada por uma pessoa antes do contato")
        canal = canal or lead["mensagem"]["canal_principal"]
        if canal not in lead.get("canais", []):
            raise ErroFluxo(f"Canal {canal} não permitido pela base legal deste lead")
        lead["mensagem"]["status"] = "enviada"
        return self._mudar(lead, "contatado", por, quando, f"contato registrado por {canal}")

    def mudar_status(self, lid: str, status: str, por: str, quando: str, detalhe: str = "") -> dict:
        lead = self._lead(lid)
        if status not in {"respondeu", "reuniao", "perdido", "nutricao"}:
            raise ErroFluxo("Status manual permitido: respondeu, reuniao, perdido, nutricao")
        if status in ("respondeu", "reuniao") and lead["status"] not in ("contatado", "respondeu"):
            raise ErroFluxo("Só lead contatado pode responder ou marcar reunião")
        return self._mudar(lead, status, por, quando, detalhe or ROTULO_STATUS[status])

    def anotar(self, lid: str, texto: str, por: str, quando: str) -> dict:
        lead = self._lead(lid)
        lead["anotacoes"].append({"texto": texto.strip()[:1000], "por": por, "em": quando})
        self.banco.salvar(lead)
        return lead

    def _lead(self, lid: str) -> dict:
        lead = self.banco.lead(lid)
        if not lead:
            raise KeyError(lid)
        return lead

    def _mudar(self, lead: dict, status: str, por: str, quando: str, detalhe: str) -> dict:
        self.banco.historico_add(lead["id"], quando, None, lead["status"], status, por, detalhe)
        lead["status"] = status
        self.banco.salvar(lead)
        return lead
