"""
Persistência em SQLite (arquivo único, sem servidor): leads, capturas, sinais, histórico, cursores e ciclos.

- `capturas (fonte, id_origem)` é a chave de idempotência: reentrega do mesmo registro não cria nada.
- `sinais (fonte, id_origem)` idem para vagas e notícias.
- `leads` guarda colunas de busca (e-mail, LinkedIn, nome + domínio) e o registro completo em JSON.
- `historico` é a trilha de auditoria do funil (quem mudou o quê, quando e por quê).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY, email TEXT, linkedin TEXT, chave_nome TEXT, dominio TEXT,
    status TEXT, faixa TEXT, nota INTEGER, dia TEXT, dados TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS ix_leads_linkedin ON leads(linkedin);
CREATE INDEX IF NOT EXISTS ix_leads_nome ON leads(chave_nome, dominio);
CREATE INDEX IF NOT EXISTS ix_leads_dominio ON leads(dominio);
CREATE TABLE IF NOT EXISTS capturas (fonte TEXT, id_origem TEXT, ciclo INTEGER, lead_id TEXT, PRIMARY KEY (fonte, id_origem));
CREATE TABLE IF NOT EXISTS sinais (fonte TEXT, id_origem TEXT, dominio TEXT, tipo TEXT, titulo TEXT, data TEXT, ciclo INTEGER,
    PRIMARY KEY (fonte, id_origem));
CREATE INDEX IF NOT EXISTS ix_sinais_dominio ON sinais(dominio);
CREATE TABLE IF NOT EXISTS historico (id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, quando TEXT, ciclo INTEGER,
    de TEXT, para TEXT, por TEXT, detalhe TEXT);
CREATE INDEX IF NOT EXISTS ix_hist_lead ON historico(lead_id);
CREATE TABLE IF NOT EXISTS cursores (fonte TEXT PRIMARY KEY, ate TEXT);
CREATE TABLE IF NOT EXISTS ciclos (n INTEGER PRIMARY KEY, inicio TEXT, fim TEXT, resumo TEXT);
"""


class Banco:
    def __init__(self, caminho: str = ":memory:"):
        if caminho != ":memory:":
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self.caminho = caminho
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.con.executescript(ESQUEMA)

    def reiniciar(self) -> None:
        with self.lock:
            for t in ("leads", "capturas", "sinais", "historico", "cursores", "ciclos"):
                self.con.execute(f"DELETE FROM {t}")  # noqa: S608 (nomes fixos)
            self.con.commit()

    # ------------------------------------------------------------------ idempotência
    def registrar_captura(self, fonte: str, id_origem: str, ciclo: int, lead_id: str | None = None) -> bool:
        """True se o registro é novo; False se já foi processado (reentrega)."""
        with self.lock:
            cur = self.con.execute("INSERT OR IGNORE INTO capturas VALUES (?,?,?,?)", (fonte, id_origem, ciclo, lead_id))
            self.con.commit()
            return cur.rowcount == 1

    def vincular_captura(self, fonte: str, id_origem: str, lead_id: str) -> None:
        with self.lock:
            self.con.execute("UPDATE capturas SET lead_id=? WHERE fonte=? AND id_origem=?", (lead_id, fonte, id_origem))
            self.con.commit()

    def inserir_sinal(self, s: dict, ciclo: int) -> bool:
        with self.lock:
            cur = self.con.execute("INSERT OR IGNORE INTO sinais VALUES (?,?,?,?,?,?,?)",
                                   (s["fonte"], s["id_origem"], s["dominio"], s["tipo"], s["titulo"], s["data"], ciclo))
            self.con.commit()
            return cur.rowcount == 1

    def sinais_de(self, dominio: str) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute("SELECT * FROM sinais WHERE dominio=? ORDER BY data", (dominio,))]

    def total(self, tabela: str) -> int:
        with self.lock:
            return self.con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]  # noqa: S608

    # ------------------------------------------------------------------ leads
    def salvar(self, lead: dict) -> None:
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO leads VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (lead["id"], lead.get("email"), lead.get("linkedin"), lead.get("chave_nome"), lead.get("dominio"),
                              lead.get("status"), lead.get("faixa"), lead.get("nota"), lead.get("dia"), json.dumps(lead, ensure_ascii=False, default=str)))
            self.con.commit()

    def lead(self, lead_id: str) -> dict | None:
        with self.lock:
            r = self.con.execute("SELECT dados FROM leads WHERE id=?", (lead_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def achar(self, email: str = "", linkedin: str = "", chave_nome: str = "", dominio: str = "") -> str | None:
        """Procura o mesmo contato por e-mail, depois LinkedIn, depois nome + domínio da empresa."""
        with self.lock:
            for campo, valor in (("email", email), ("linkedin", linkedin)):
                if valor:
                    r = self.con.execute(f"SELECT id FROM leads WHERE {campo}=?", (valor,)).fetchone()  # noqa: S608
                    if r:
                        return r[0]
            if chave_nome and dominio:
                r = self.con.execute("SELECT id FROM leads WHERE chave_nome=? AND dominio=?", (chave_nome, dominio)).fetchone()
                if r:
                    return r[0]
        return None

    def leads(self, **filtros) -> list[dict]:
        sql, args = "SELECT dados FROM leads", []
        conds = [f"{k}=?" for k, v in filtros.items() if v not in (None, "")]
        args = [v for v in filtros.values() if v not in (None, "")]
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        with self.lock:
            return [json.loads(r[0]) for r in self.con.execute(sql + " ORDER BY nota DESC, id", args)]

    def ids_do_dominio(self, dominio: str) -> list[str]:
        with self.lock:
            return [r[0] for r in self.con.execute("SELECT id FROM leads WHERE dominio=?", (dominio,))]

    # ------------------------------------------------------------------ histórico, cursores, ciclos
    def historico_add(self, lead_id: str, quando: str, ciclo: int | None, de: str | None, para: str, por: str, detalhe: str = "") -> None:
        with self.lock:
            self.con.execute("INSERT INTO historico (lead_id, quando, ciclo, de, para, por, detalhe) VALUES (?,?,?,?,?,?,?)",
                             (lead_id, quando, ciclo, de, para, por, detalhe))
            self.con.commit()

    def historico(self, lead_id: str | None = None) -> list[dict]:
        with self.lock:
            if lead_id:
                return [dict(r) for r in self.con.execute("SELECT * FROM historico WHERE lead_id=? ORDER BY id", (lead_id,))]
            return [dict(r) for r in self.con.execute("SELECT * FROM historico ORDER BY id")]

    def cursor(self, fonte: str) -> str | None:
        with self.lock:
            r = self.con.execute("SELECT ate FROM cursores WHERE fonte=?", (fonte,)).fetchone()
        return r[0] if r else None

    def avancar_cursor(self, fonte: str, ate: str) -> None:
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO cursores VALUES (?,?)", (fonte, ate))
            self.con.commit()

    def salvar_ciclo(self, n: int, inicio: str, fim: str, resumo: dict) -> None:
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO ciclos VALUES (?,?,?,?)", (n, inicio, fim, json.dumps(resumo, ensure_ascii=False, default=str)))
            self.con.commit()

    def ciclos(self) -> list[dict]:
        with self.lock:
            return [{"n": r["n"], "inicio": r["inicio"], "fim": r["fim"], **json.loads(r["resumo"])} for r in self.con.execute("SELECT * FROM ciclos ORDER BY n")]
