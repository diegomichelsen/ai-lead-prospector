"""
Relatórios automáticos: diário (dia de referência) e semanal (7 dias), em HTML, PDF e e-mail.

- HTML autocontido (abre no navegador e no Pages: docs/relatorios/diario.html e semanal.html).
- PDF gerado em Python (fpdf2, fonte padrão, sem dependência de sistema).
- E-mail HTML para EMAIL_RELATORIO: com SMTP_HOST configurado é enviado; sem ele o e-mail é
  gravado em output/email_<tipo>.eml e a entrega fica registrada como "simulado".
- Funil calculado a partir do histórico (cada status que o lead já atingiu), não do status atual.
"""

from __future__ import annotations

import html
import logging
import smtplib
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from src.fontes import FONTES

log = logging.getLogger("prospeccao")

ETAPAS_FUNIL = [("captados", "Registros captados"), ("unicos", "Leads únicos"), ("qualificados", "Qualificados"), ("ab", "Potencial A/B"),
                ("sugeridos", "Mensagem sugerida"), ("aprovados", "Aprovados"), ("contatados", "Contatados"), ("responderam", "Responderam"),
                ("reunioes", "Reuniões")]
DIA_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def status_atingidos(historico: list[dict]) -> dict[str, set]:
    por_lead: dict[str, set] = {}
    for h in historico:
        por_lead.setdefault(h["lead_id"], set()).add(h["para"])
    return por_lead


def funil(leads: list[dict], historico: list[dict], registros: int) -> list[dict]:
    atingiu = status_atingidos(historico)
    ids = {lead["id"] for lead in leads}

    def conta(*status):
        return sum(1 for i in ids if atingiu.get(i, set()) & set(status))

    valores = {"captados": registros, "unicos": len(leads), "qualificados": sum(1 for lead in leads if lead.get("nota") is not None),
               "ab": sum(1 for lead in leads if lead.get("faixa") in ("A", "B") and lead.get("status") != "descartado"),
               "sugeridos": conta("aguardando_aprovacao", "revisao"), "aprovados": conta("aprovado"), "contatados": conta("contatado"),
               "responderam": conta("respondeu"), "reunioes": conta("reuniao")}
    return [{"etapa": k, "rotulo": r, "n": valores[k]} for k, r in ETAPAS_FUNIL]


def _no_periodo(quando: str, ini: date, fim: date) -> bool:
    return ini.isoformat() <= quando[:10] <= fim.isoformat()


def montar(tipo: str, leads: list[dict], historico: list[dict], ciclos: list[dict], alertas: list[dict], hoje: date) -> dict:
    ini = hoje if tipo == "diario" else hoje - timedelta(days=6)
    periodo = [ini + timedelta(days=i) for i in range((hoje - ini).days + 1)]
    novos = [lead for lead in leads if _no_periodo(lead["criado_em"], ini, hoje)]
    hist = [h for h in historico if _no_periodo(h["quando"], ini, hoje)]
    cic = [c for c in ciclos if _no_periodo(c["inicio"], ini, hoje)]
    registros = sum(c["captados"] for c in cic)
    acoes = Counter(h["para"] for h in hist if h["por"] != "motor")
    por_dia = []
    for d in periodo:
        ds = [lead for lead in novos if lead["criado_em"][:10] == d.isoformat()]
        hd = [h for h in hist if h["quando"][:10] == d.isoformat()]
        por_dia.append({"dia": d.isoformat(), "rotulo": f"{DIA_SEMANA[d.weekday()]} {d:%d/%m}", "novos": len(ds),
                        "a": sum(lead.get("faixa") == "A" for lead in ds), "b": sum(lead.get("faixa") == "B" for lead in ds),
                        "contatados": sum(h["para"] == "contatado" for h in hd), "reunioes": sum(h["para"] == "reuniao" for h in hd)})
    por_fonte: dict[str, dict] = {}
    for lead in novos:
        for f in lead.get("fontes_nomes", []):
            x = por_fonte.setdefault(f, {"fonte": FONTES[f]["nome"], "leads": 0, "ab": 0})
            x["leads"] += 1
            x["ab"] += lead.get("faixa") in ("A", "B")
    por_setor: dict[str, dict] = {}
    for lead in novos:
        x = por_setor.setdefault(lead.get("setor") or "Não identificado", {"setor": lead.get("setor") or "Não identificado", "leads": 0, "ab": 0})
        x["leads"] += 1
        x["ab"] += lead.get("faixa") in ("A", "B")
    fila = sorted([lead for lead in leads if lead["status"] in ("aguardando_aprovacao", "revisao")], key=lambda x: -(x["nota"] or 0))
    top = sorted([lead for lead in novos if lead.get("faixa") in ("A", "B")], key=lambda x: -x["nota"])[:10]
    contatados = acoes.get("contatado", 0)
    return {
        "tipo": tipo, "titulo": "Relatório diário de prospecção" if tipo == "diario" else "Relatório semanal de prospecção",
        "periodo": f"{ini:%d/%m/%Y}" if tipo == "diario" else f"{ini:%d/%m/%Y} a {hoje:%d/%m/%Y}",
        "kpis": {"registros": registros, "novos": len(novos), "a": sum(lead.get("faixa") == "A" for lead in novos), "b": sum(lead.get("faixa") == "B" for lead in novos),
                 "bloqueados": sum(lead["status"] == "bloqueado" for lead in novos), "fila": len(fila), "contatados": contatados,
                 "responderam": acoes.get("respondeu", 0), "reunioes": acoes.get("reuniao", 0),
                 "taxa_resposta": round(acoes.get("respondeu", 0) / contatados, 3) if contatados else None,
                 "ciclos": len(cic), "falhas_fonte": sum(len(c["falhas"]) for c in cic), "reentregas": sum(c["reentregas"] for c in cic)},
        "funil": funil(novos, [h for h in historico if h["lead_id"] in {lead["id"] for lead in novos}], registros),
        "por_dia": por_dia, "por_fonte": sorted(por_fonte.values(), key=lambda x: -x["leads"]), "por_setor": sorted(por_setor.values(), key=lambda x: -x["leads"]),
        "top": [{"id": lead["id"], "nome": lead["nome"], "cargo": lead.get("cargo"), "empresa": lead.get("empresa"), "nota": lead["nota"], "faixa": lead["faixa"],
                 "motivo": lead.get("motivo"), "status": lead["status"]} for lead in top],
        "fila": [{"id": lead["id"], "nome": lead["nome"], "empresa": lead.get("empresa"), "nota": lead["nota"], "faixa": lead["faixa"],
                  "canal": (lead.get("mensagem") or {}).get("canal_principal")} for lead in fila[:12]],
        "alertas": [a for a in alertas if any(c["n"] == a["ciclo"] for c in cic)],
    }


# ----------------------------------------------------------------------------- HTML
CSS = """body{margin:0;background:#F4F6F8;font-family:'Segoe UI',system-ui,-apple-system,sans-serif;color:#0B1B2B;font-size:14px}
.w{max-width:880px;margin:0 auto;padding:28px 20px}.hd{background:#0B2A3C;color:#fff;border-radius:16px;padding:22px 24px}
.hd small{color:#8FD9C4;letter-spacing:.12em;text-transform:uppercase;font-weight:700;font-size:11px}.hd h1{margin:4px 0 2px;font-size:24px}
.hd p{margin:0;color:#B8CAD6}.g{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:14px 0}
.k{background:#fff;border:1px solid #DDE4EA;border-radius:12px;padding:12px}.k b{display:block;font-size:24px;color:#0E7C66}.k span{font-size:11px;color:#5B6B7A;text-transform:uppercase;letter-spacing:.06em;font-weight:700}
.c{background:#fff;border:1px solid #DDE4EA;border-radius:14px;padding:16px;margin-top:12px}.c h2{margin:0 0 10px;font-size:13px;letter-spacing:.1em;text-transform:uppercase;color:#5B6B7A}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:#5B6B7A;font-size:11px;text-transform:uppercase;padding:6px;border-bottom:1px solid #DDE4EA}
td{padding:7px 6px;border-bottom:1px solid #EEF2F5;vertical-align:top}.f{display:grid;grid-template-columns:170px 1fr 50px;gap:8px;align-items:center;margin:5px 0;font-size:13px}
.f i{display:block;height:12px;border-radius:6px;background:linear-gradient(90deg,#0E7C66,#2BB39A)}.p{display:inline-block;padding:1px 8px;border-radius:99px;font-weight:700;font-size:11px;color:#fff}
.A{background:#0E7C66}.B{background:#2563EB}.C{background:#B7791F}.D{background:#7A8794}.n{color:#5B6B7A;font-size:12px;margin-top:16px}"""


def _e(v) -> str:
    return html.escape(str(v if v is not None else "—"))


def html_relatorio(r: dict) -> str:
    k = r["kpis"]
    mx = max([f["n"] for f in r["funil"]] + [1])
    tr = f"{k['taxa_resposta'] * 100:.0f}%".replace(".", ",") if k["taxa_resposta"] is not None else "—"
    kpis = [("Registros captados", k["registros"]), ("Leads novos", k["novos"]), ("Quentes (A)", k["a"]), ("Mornos (B)", k["b"]),
            ("Fila para aprovar", k["fila"]), ("Contatos no período", k["contatados"]), ("Taxa de resposta", tr), ("Reuniões", k["reunioes"])]
    partes = [f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
              f"<title>{_e(r['titulo'])} · {_e(r['periodo'])}</title><style>{CSS}</style></head><body><div class='w'>",
              f"<div class='hd'><small>Vértice Automação · prospecção 24 h · dados fictícios</small><h1>{_e(r['titulo'])}</h1><p>{_e(r['periodo'])} · "
              f"{k['ciclos']} ciclos de captação · {k['falhas_fonte']} fonte(s) fora do ar, recuperada(s) no ciclo seguinte · {k['reentregas']} reentregas barradas</p></div>",
              "<div class='g'>" + "".join(f"<div class='k'><span>{_e(a)}</span><b>{_e(b)}</b></div>" for a, b in kpis) + "</div>",
              "<div class='c'><h2>Funil dos leads que chegaram no período</h2>" + "".join(f"<div class='f'><span>{_e(f['rotulo'])}</span><i style='width:{max(2, f['n'] / mx * 100):.0f}%'></i><b>{f['n']}</b></div>"
                                                     for f in r["funil"]) + "</div>"]
    if r["tipo"] == "semanal":
        partes.append("<div class='c'><h2>Por dia</h2><table><tr><th>Dia</th><th>Novos</th><th>A</th><th>B</th><th>Contatados</th><th>Reuniões</th></tr>" +
                      "".join(f"<tr><td>{_e(d['rotulo'])}</td><td>{d['novos']}</td><td>{d['a']}</td><td>{d['b']}</td><td>{d['contatados']}</td><td>{d['reunioes']}</td></tr>"
                              for d in r["por_dia"]) + "</table></div>")
    partes.append("<div class='c'><h2>Melhores leads do período</h2><table><tr><th>Nota</th><th>Lead</th><th>Por quê</th><th>Status</th></tr>" +
                  "".join(f"<tr><td><span class='p {t['faixa']}'>{t['nota']} · {t['faixa']}</span></td><td><b>{_e(t['nome'])}</b><br>{_e(t['cargo'])} · {_e(t['empresa'])}</td>"
                          f"<td>{_e(t['motivo'])}</td><td>{_e(t['status'].replace('_', ' '))}</td></tr>" for t in r["top"]) + "</table></div>")
    partes.append("<div class='c'><h2>Qualidade por fonte</h2><table><tr><th>Fonte</th><th>Leads</th><th>A/B</th><th>% A/B</th></tr>" +
                  "".join(f"<tr><td>{_e(f['fonte'])}</td><td>{f['leads']}</td><td>{f['ab']}</td><td>{f['ab'] / f['leads'] * 100:.0f}%</td></tr>" for f in r["por_fonte"]) +
                  "</table></div>")
    partes.append("<div class='c'><h2>Por setor</h2><table><tr><th>Setor</th><th>Leads</th><th>A/B</th></tr>" +
                  "".join(f"<tr><td>{_e(s['setor'])}</td><td>{s['leads']}</td><td>{s['ab']}</td></tr>" for s in r["por_setor"]) + "</table></div>")
    if r["alertas"]:
        partes.append("<div class='c'><h2>Alertas</h2><table>" + "".join(f"<tr><td>ciclo {a['ciclo']}</td><td>{_e(a['mensagem'])}</td><td>{_e(a['modo'])}</td></tr>"
                                                                       for a in r["alertas"]) + "</table></div>")
    partes.append("<p class='n'>Gerado automaticamente pelo ai-lead-prospector. Dados 100% fictícios. Nenhuma mensagem é enviada sem aprovação do vendedor.</p></div></body></html>")
    return "\n".join(partes)


# ----------------------------------------------------------------------------- PDF
def _latin(s) -> str:
    s = str(s if s is not None else "-").replace("·", "-").replace("–", "-").replace("›", ">").replace("→", "->")
    return s.encode("latin-1", "replace").decode("latin-1")


def pdf_relatorio(r: dict, destino: Path) -> Path:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_creation_date(datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc))  # fixo: PDF idêntico entre execuções
    pdf.set_auto_page_break(True, 14)
    pdf.add_page()
    pdf.set_fill_color(11, 42, 60)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 17)
    pdf.set_xy(12, 9)
    pdf.cell(0, 8, _latin(r["titulo"]))
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(12, 19)
    pdf.cell(0, 6, _latin(f"{r['periodo']} - Vertice Automacao (ficticia) - dados ficticios"))
    pdf.set_text_color(11, 27, 43)
    pdf.set_y(42)
    k = r["kpis"]
    itens = [("Registros", k["registros"]), ("Leads novos", k["novos"]), ("Quentes (A)", k["a"]), ("Mornos (B)", k["b"]),
             ("Fila p/ aprovar", k["fila"]), ("Contatados", k["contatados"]), ("Responderam", k["responderam"]), ("Reunioes", k["reunioes"])]
    for i, (a, b) in enumerate(itens):
        x, y = 12 + (i % 4) * 47, 42 + (i // 4) * 20
        pdf.set_draw_color(221, 228, 234)
        pdf.rect(x, y, 44, 17)
        pdf.set_xy(x + 3, y + 2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(91, 107, 122)
        pdf.cell(38, 4, _latin(a.upper()))
        pdf.set_xy(x + 3, y + 7)
        pdf.set_font("Helvetica", "B", 14)
        pdf.set_text_color(14, 124, 102)
        pdf.cell(38, 8, _latin(b))
    pdf.set_text_color(11, 27, 43)
    pdf.set_y(86)

    def titulo(t):
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 7, _latin(t.upper()), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)

    titulo("Funil dos leads que chegaram no periodo")
    mx = max([f["n"] for f in r["funil"]] + [1])
    for f in r["funil"]:
        pdf.cell(45, 6, _latin(f["rotulo"]))
        pdf.set_fill_color(14, 124, 102)
        pdf.cell(max(1, f["n"] / mx * 120), 4.5, "", fill=True)
        pdf.cell(0, 6, f"  {f['n']}", new_x="LMARGIN", new_y="NEXT")
    if r["tipo"] == "semanal":
        titulo("Por dia")
        for d in r["por_dia"]:
            pdf.cell(0, 5.5, _latin(f"{d['rotulo']}: {d['novos']} novos - A {d['a']} - B {d['b']} - contatados {d['contatados']} - reunioes {d['reunioes']}"),
                     new_x="LMARGIN", new_y="NEXT")
    titulo("Melhores leads do periodo")
    for t in r["top"]:
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 5.5, _latin(f"{t['nota']} ({t['faixa']})  {t['nome']} - {t['cargo']} - {t['empresa']}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4.2, _latin(t["motivo"]), new_x="LMARGIN", new_y="NEXT")
    titulo("Qualidade por fonte")
    for f in r["por_fonte"]:
        pdf.cell(0, 5.5, _latin(f"{f['fonte']}: {f['leads']} leads, {f['ab']} A/B ({f['ab'] / f['leads'] * 100:.0f}%)"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.cell(0, 5, _latin("Gerado automaticamente pelo ai-lead-prospector. Nenhuma mensagem e enviada sem aprovacao do vendedor."))
    destino.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(destino))
    return destino


# ----------------------------------------------------------------------------- e-mail
def enviar_email(r: dict, corpo_html: str, anexo: Path | None, cfg) -> dict:
    msg = EmailMessage()
    msg["Subject"] = f"{r['titulo']} · {r['periodo']}"
    msg["From"] = "prospeccao@vertice.exemplo"
    msg["To"] = cfg.email_relatorio
    msg.set_content(f"{r['titulo']} ({r['periodo']}): {r['kpis']['novos']} leads novos, {r['kpis']['a']} quentes, {r['kpis']['fila']} na fila para aprovar.")
    msg.add_alternative(corpo_html, subtype="html")
    if anexo and anexo.exists():
        msg.add_attachment(anexo.read_bytes(), maintype="application", subtype="pdf", filename=anexo.name)
    modo = "simulado"
    if cfg.smtp_host:
        try:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_porta, timeout=20) as s:
                s.starttls()
                if cfg.smtp_usuario:
                    s.login(cfg.smtp_usuario, cfg.smtp_senha)
                s.send_message(msg)
            modo = "smtp"
        except Exception as erro:  # noqa: BLE001
            log.warning("Falha no SMTP (%s): e-mail gravado como simulado", erro)
    eml = cfg.pasta_saida / f"email_{r['tipo']}.eml"
    eml.parent.mkdir(parents=True, exist_ok=True)
    eml.write_bytes(bytes(msg))
    return {"nome": f"E-mail do relatório {'diário' if r['tipo'] == 'diario' else 'semanal'}", "destino": cfg.email_relatorio, "itens": 1, "modo": modo,
            "arquivo": eml.name}


def gerar_relatorios(leads, historico, ciclos, alertas, hoje: date, cfg, enviar: bool = True) -> tuple[dict, list[dict]]:
    pasta = cfg.pasta_docs / "relatorios"
    pasta.mkdir(parents=True, exist_ok=True)
    saida, entregas = {}, []
    for tipo in ("diario", "semanal"):
        r = montar(tipo, leads, historico, ciclos, alertas, hoje)
        corpo = html_relatorio(r)
        (pasta / f"{tipo}.html").write_text(corpo, encoding="utf-8")
        pdf = pdf_relatorio(r, pasta / f"{tipo}.pdf")
        saida[tipo] = {**r, "html": f"relatorios/{tipo}.html", "pdf": f"relatorios/{tipo}.pdf"}
        if enviar:
            entregas.append(enviar_email(r, corpo, pdf, cfg))
    return saida, entregas
