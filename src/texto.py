"""Normalização de texto, e-mail, telefone e nomes (base da deduplicação e do enriquecimento)."""

from __future__ import annotations

import re
import unicodedata

SUFIXOS_EMPRESA = {"ltda", "sa", "s", "a", "me", "eireli", "epp", "grupo", "cia", "e"}


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def palavras(texto: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalizar(texto))


def email_canonico(email: str | None) -> str:
    return (email or "").strip().lower()


def dominio_email(email: str | None) -> str:
    e = email_canonico(email)
    return e.split("@", 1)[1] if "@" in e else ""


def telefone_e164(fone: str | None) -> str:
    """'(11) 98765-4321', '+55 11 98765-4321' e '11987654321' viram '+5511987654321'."""
    d = re.sub(r"\D", "", fone or "")
    if not d:
        return ""
    if not d.startswith("55") or len(d) <= 11:
        d = "55" + d
    return "+" + d


def chave_nome(nome: str) -> str:
    """Primeiro + último nome, sem acento: 'Ana Paula Souza' e 'Ana Souza' casam."""
    p = palavras(nome)
    return f"{p[0]} {p[-1]}" if len(p) >= 2 else (p[0] if p else "")


def primeiro_nome(nome: str) -> str:
    p = str(nome or "").split()
    return p[0].capitalize() if p else ""


def nucleo_empresa(nome: str) -> str:
    """'Grupo VALIX Contábil Ltda' → 'valix contabil' (sem sufixos societários)."""
    return " ".join(p for p in palavras(nome) if p not in SUFIXOS_EMPRESA)
