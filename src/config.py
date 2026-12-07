"""Configuração 12-factor: tudo vem de variável de ambiente, com padrão seguro para a demo."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

VERSAO = "1.0.0"
RAIZ = Path(__file__).resolve().parent.parent


def _float(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, padrao))
    except ValueError:
        return padrao


def _int(nome: str, padrao: int) -> int:
    return int(_float(nome, padrao))


@dataclass(frozen=True)
class Config:
    """Parâmetros da prospecção. Caminhos relativos partem da raiz do repositório."""

    pasta_dados: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DADOS", RAIZ / "data")))
    pasta_saida: Path = field(default_factory=lambda: Path(os.getenv("PASTA_SAIDA", RAIZ / "output")))
    pasta_docs: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DOCS", RAIZ / "docs")))
    banco: str = field(default_factory=lambda: os.getenv("BANCO_SQLITE", ""))  # vazio = output/prospeccao.db
    # Janela de captação: o agendador roda a cada N horas; a sobreposição evita perder registro atrasado
    intervalo_horas: int = field(default_factory=lambda: _int("INTERVALO_HORAS", 6))
    sobreposicao_min: int = field(default_factory=lambda: _int("SOBREPOSICAO_MIN", 60))
    tentativas_fonte: int = field(default_factory=lambda: _int("TENTATIVAS_FONTE", 3))
    espera_retry_ms: int = field(default_factory=lambda: _int("ESPERA_RETRY_MS", 0))  # backoff base (0 na demo)
    # Faixas de potencial (nota 0-100)
    faixa_a: int = field(default_factory=lambda: _int("FAIXA_A", 75))   # contatar hoje
    faixa_b: int = field(default_factory=lambda: _int("FAIXA_B", 55))   # contatar na semana
    faixa_c: int = field(default_factory=lambda: _int("FAIXA_C", 35))   # nutrição (abaixo: descarta)
    sinal_validade_dias: int = field(default_factory=lambda: _int("SINAL_VALIDADE_DIAS", 30))
    retencao_dias: int = field(default_factory=lambda: _int("RETENCAO_DIAS", 180))
    limite_linkedin: int = field(default_factory=lambda: _int("LIMITE_LINKEDIN", 300))  # nota de conexão
    # RAG
    limiar_rag: float = field(default_factory=lambda: _float("LIMIAR_RAG", 1.0))
    # Gate da avaliação automática (CI falha abaixo disso)
    min_acerto_faixa: float = field(default_factory=lambda: _float("MIN_ACERTO_FAIXA", 0.85))
    min_precisao_quentes: float = field(default_factory=lambda: _float("MIN_PRECISAO_QUENTES", 0.90))
    # Integrações (sem valor: simuladas, sem quebrar o job)
    ambiente: str = field(default_factory=lambda: os.getenv("AMBIENTE", "local"))
    n8n_webhook_base: str = field(default_factory=lambda: os.getenv("N8N_WEBHOOK_BASE", "http://localhost:5678/webhook"))
    slack_webhook_url: str = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL", ""))
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_porta: int = field(default_factory=lambda: _int("SMTP_PORTA", 587))
    smtp_usuario: str = field(default_factory=lambda: os.getenv("SMTP_USUARIO", ""))
    smtp_senha: str = field(default_factory=lambda: os.getenv("SMTP_SENHA", ""))
    email_relatorio: str = field(default_factory=lambda: os.getenv("EMAIL_RELATORIO", "comercial@prisma.exemplo"))
    atraso_demo_ms: int = field(default_factory=lambda: _int("DEMO_ATRASO_MS", 0))

    @property
    def pasta_fontes(self) -> Path:
        return self.pasta_dados / "fontes"

    @property
    def pasta_base(self) -> Path:
        return self.pasta_dados / "base_conhecimento"

    @property
    def caminho_banco(self) -> str:
        return self.banco or str(self.pasta_saida / "prospeccao.db")
