# 🎯 Radar · prospecção inteligente 24 h para um escritório de contabilidade

[![Prospecção de leads](https://github.com/diegomichelsen/ai-lead-prospector/actions/workflows/prospeccao.yml/badge.svg)](https://github.com/diegomichelsen/ai-lead-prospector/actions/workflows/prospeccao.yml)
[![Testes](https://github.com/diegomichelsen/ai-lead-prospector/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/ai-lead-prospector/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-39%20passando-brightgreen)
![MCP](https://img.shields.io/badge/MCP-server%20stdio-6E56CF)
![Avaliação](https://img.shields.io/badge/avaliação-30%2F30%20casos-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)

**EN** · Round-the-clock lead prospecting for an accounting firm that sells to small and mid-sized businesses (clinics, retail, restaurants, digital agencies). Every 6 hours n8n opens a capture window: five source connectors (site form, webinar, public professional profiles, job posts, news) are read from a cursor with overlap, retry and backoff; records are deduplicated idempotently (canonical e-mail, profile URL, name + domain) and enriched (company from open CNPJ data, sector, headcount, seniority, legal basis). Each lead gets an explainable 0-100 score whose every component cites the ICP through RAG, a potential band (A today, B this week, C nurture, D discard), and, for A/B, a suggested personalized message (e-mail, LinkedIn note, call script) built from the right plan (Simples Nacional bookkeeping, tax planning, payroll, switching accountants) and a case retrieved by RAG and checked by guardrails. **Nothing is sent automatically**: the seller approves, sends and logs the contact in the panel. Opt-out, personal e-mails and competing accounting firms are blocked before any message (LGPD). Daily and weekly reports go out as HTML, PDF and e-mail. Demo data is fictional. An **MCP server** (`python -m src.mcp_radar`) exposes the queue, the explained score and the suggested messages as read-only tools, and the **`qualificar-lead` skill** teaches an agent (Claude Code, Claude Desktop) to answer "which leads should I contact today, and why?".

**PT-BR** · Prospecção 24 h de clientes para um escritório de contabilidade que atende pequenas e médias empresas (clínicas, comércio, restaurantes, agências). A cada 6 horas o n8n abre uma janela de captação: cinco conectores (formulário do site, webinar, perfis profissionais públicos, vagas, notícias) são lidos a partir de um cursor com sobreposição, retry e backoff; os registros são deduplicados com idempotência (e-mail canônico, URL do perfil, nome + domínio) e enriquecidos (empresa pelos dados abertos do CNPJ, setor, número de funcionários, senioridade, base legal). Cada lead recebe uma nota 0-100 explicável em que cada componente cita o ICP via RAG, uma faixa de potencial (A contatar hoje, B na semana, C nutrição, D descartar) e, para A/B, uma mensagem personalizada sugerida (e-mail, nota do LinkedIn, roteiro de ligação) com o plano certo (contabilidade do Simples, planejamento tributário, folha, troca de contador) e um case recuperados por RAG e checada por guardrails. **Nada é enviado sozinho**: a vendedora aprova, envia e registra o contato no painel. Opt-out, e-mail pessoal e outros escritórios de contabilidade são barrados antes de qualquer mensagem (LGPD). Relatórios diário e semanal saem em HTML, PDF e e-mail. Um **MCP server** (`python -m src.mcp_radar`) expõe a fila, a nota explicada e as mensagens sugeridas como tools só leitura, e a **skill `qualificar-lead`** ensina um agente (Claude Code, Claude Desktop) a responder "quais leads contatar hoje e por quê?".

![Demonstração: 28 janelas de 6 h pelo webhook do n8n, fila Contatar hoje com nota explicada e plano sugerido, aprovação humana, execução no n8n com alerta, funil, relatórios e avaliação](docs/demo.gif)

### 👉 [Abrir o painel ao vivo](https://diegomichelsen.github.io/ai-lead-prospector/)

> **Dados 100% fictícios.** Empresas, pessoas, e-mails (`*.exemplo`), telefones, perfis (`linkedin.exemplo`), vagas, notícias, planos, preços e cases foram inventados por `src/gerar_dados.py` e pela base em `data/base_conhecimento/` (seed fixa). A "Contábil Prisma" não existe. As ações da vendedora na semana (aprovar, contatar, respostas e reuniões) vêm de uma vendedora simulada (Lia Torres) com seed fixa; captação, deduplicação, enriquecimento, nota, mensagens e guardrails são o código real. Veja [Do demo à produção](#do-demo-à-produção).

## Sumário
- [O problema](#o-problema)
- [Resultados da demonstração](#resultados-da-demonstração)
- [Arquitetura](#arquitetura)
- [Regras de negócio](#regras-de-negócio)
- [LGPD](#lgpd)
- [Avaliação automática](#avaliação-automática)
- [Qualidade e confiabilidade](#qualidade-e-confiabilidade)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Rodando na sua máquina](#rodando-na-sua-máquina) · [ver o processo no n8n](#ver-o-processo-inteiro-no-n8n) · [regravar o GIF](#regravar-o-gif)
- [Usando o Claude](#usando-o-claude)
- [MCP server e skill](#mcp-server-e-skill)
- [Configuração](#configuração)
- [Publicação](#publicação)
- [Do demo à produção](#do-demo-à-produção)
- [Roadmap](#roadmap)

## O problema

Um escritório de contabilidade que atende pequenas e médias empresas recebe contatos pelo site e pelo webinar e ainda procura clientes à mão em perfis públicos e notícias. Na prática:

- o mesmo dono de clínica aparece no formulário, no webinar e no LinkedIn e recebe três abordagens;
- a vendedora começa a semana sem saber quem ligar primeiro, e a empresa que usou o simulador de impostos ontem esfria;
- ninguém percebe a tempo que um cliente em potencial está perto do teto do Simples Nacional, justamente quando ele mais precisa de planejamento tributário;
- a nota de qualificação, quando existe, é uma caixa-preta;
- mensagens genéricas, ou com números inventados, queimam a marca, e ninguém confere opt-out e base legal antes do contato.

O Radar resolve isso com um ciclo contínuo e auditável: capta, unifica, explica a nota com o ICP, sugere o plano e a abordagem e deixa a decisão de contato com a vendedora.

## Resultados da demonstração

Semana fictícia de 01/12 a 07/12/2026 (terça a segunda), 28 janelas de 6 h, execução de `python -m src.prospeccao` (a mesma que o CI roda todo dia):

| Indicador | Valor |
|---|---|
| Registros captados (5 fontes) | **237** (form 38 · webinar 36 · perfis 93 · vagas 33 · notícias 11) |
| Leads únicos depois da deduplicação | **110** (57 registros mesclados na mesma pessoa, 26 reentregas barradas pela idempotência) |
| Sinais de compra por empresa | **44** (vagas e notícias que requalificam os leads da empresa) |
| Faixas | **A 19 · B 46 · C 31 · D 8** |
| Barrados pela LGPD / ICP | **6** opt-out · **2** escritórios concorrentes |
| Mensagens sugeridas / válidas no guardrail | **65 / 65** |
| Fila "Contatar hoje" (segunda 07/12) | **25** leads, **5** quentes, 17 chegaram hoje |
| Requalificados (subiram de faixa com sinal novo) | **21** |
| Ciclos com fonte fora do ar / retries | **1** (perfil público, 3 tentativas, recuperado no ciclo seguinte sem perda) / **3** |
| Vendedora simulada | 40 aprovados e contatados · 9 responderam (22,5%) · 6 reuniões |
| Avaliação automática | **30/30** casos · faixa, precisão dos quentes, LGPD, dedup e mensagens em 100% |
| Tempo | ~75 ms por ciclo · semana completa com relatórios e avaliação em ~3 s |

Saídas: painel (`docs/index.html`), `docs/resultado.json`, relatórios diário e semanal em `docs/relatorios/` (HTML + PDF), e-mail dos relatórios (`.eml` simulado ou SMTP), `output/leads.xlsx` (todos os leads + fila de hoje), alertas no Slack (simulados sem webhook) e trilha de auditoria `output/auditoria.jsonl` (cada nota com componentes e citações).

## Arquitetura

```mermaid
flowchart LR
    subgraph n8n["n8n · a cada 6 h (ou webhook /prospeccao)"]
        A0[0. Abrir janela] --> A1[1. Captar<br/>retry + cursor] --> A2[2. Deduplicar] --> A3[3. Enriquecer] --> A4[4. Qualificar] --> A5[5. Mensagem] --> A6[6. Fechar] --> AL{Lead quente ou<br/>fonte com falha?}
        AL -- sim --> SL[7. Alerta Slack]
        R[Relatórios 07:00 diário<br/>07:30 seg semanal]
        E[Error Trigger] --> EA[alerta de falha]
    end
    subgraph api["FastAPI + SQLite"]
        F[(5 conectores<br/>simulados)] --> M[Motor]
        M --> B[(leads · capturas<br/>sinais · histórico)]
        RAG[RAG BM25<br/>ICP · planos · cases · objeções] --> M
        M --> P[Painel do vendedor]
    end
    A1 & A2 & A3 & A4 & A5 & A6 --> M
    R --> REL[HTML · PDF · e-mail]
    P -->|aprova · registra contato · status · notas| B
```

| Camada | O que faz | Onde |
|---|---|---|
| Fontes | 5 conectores com falha simulada por ciclo (`data/fontes/incidentes.json`), cursor por fonte e sobreposição de 60 min | `src/fontes.py` |
| Deduplicação | idempotência por `(fonte, id_origem)`; casamento por e-mail canônico, URL do perfil e nome + domínio; mesclagem de canais e fontes | `src/motor.py`, `src/texto.py` |
| Enriquecimento | empresa pelos dados abertos do CNPJ, setor, porte, senioridade e área do cargo, e-mail corporativo × pessoal, base legal e canais permitidos | `src/enriquecimento.py` |
| Qualificação | nota = setor (25) + porte (20) + decisor (20) + sinais (35), cortes do ICP, cada componente com motivo e citação | `src/qualificacao.py`, `src/rag.py` |
| Mensagem | abertura pelo sinal real, plano e case por RAG, objeção provável, e-mail/LinkedIn/ligação conforme o canal permitido, guardrails | `src/mensagens.py`, `src/llm.py` |
| Humano | aprovar, registrar contato (409 sem aprovação), status, anotações, histórico | `src/motor.py`, `src/api/main.py` |
| Relatórios | diário e semanal: KPIs, funil, por dia, fontes, alertas; HTML, PDF (fpdf2) e e-mail | `src/relatorios.py` |
| Orquestração | 3 workflows n8n gerados por código, importados e publicados pelo compose | `scripts/gerar_workflows.py`, `n8n/workflows/` |
| Observabilidade | eventos com ms por etapa e por ciclo, log em arquivo, auditoria JSONL, alertas | `src/observabilidade.py` |

## Regras de negócio

Todas no código e auditáveis; o ICP em `data/base_conhecimento/icp.md` é a fonte citada.

| Regra | Valor |
|---|---|
| Setor | prioritário 25 (clínicas e consultórios, comércio varejista, restaurantes, agências e serviços digitais) · secundário 15 (indústria pequena, construção, transporte, cursos, academias) · fora do ICP 0 (associações, cooperativas) |
| Porte | 5–49 func. = 20 · 2–4 ou 50–149 = 10 · 150+ = 6 (muitas têm controladoria) · só o dono = 0 |
| Decisor | sócio, proprietário, CEO e diretores 20 · gerentes (administrativo, financeiro, RH) e coordenadores 14 · analista 7 · estagiário/assistente 0; marketing/comercial valem metade |
| Sinais (teto 35) | página de planos ou simulador de impostos 15 · perto do teto do Simples 12 · vaga de financeiro, fiscal, DP ou administrativo 12 · presença no webinar 10 (inscrição 5) · expansão/nova unidade/aporte 8 · pedido de contato 8 · guia do Simples 5; validade 30 dias |
| Cortes | apoio sem sinal → D · fora do ICP e não inbound → D · fora do ICP inbound no máximo C · escritório de contabilidade concorrente → D sem mensagem |
| Faixas | A ≥ 75 contatar hoje · B ≥ 55 contatar na semana · C ≥ 35 nutrição · D descartar |
| Plano sugerido (RAG, pelo sinal mais forte) | teto do Simples, simulador, webinar, guia ou crescimento → planejamento tributário · vaga de DP → folha · vaga financeira → BPO financeiro · nova unidade → abertura e regularização · pedido de contato → troca de contador · página de planos ou sem sinal → contabilidade do Simples (a partir de R$ 389/mês, fictício) |
| Requalificação | vaga ou notícia nova da empresa recalcula todos os leads do domínio; subida de faixa vira evento e alerta |
| Fila de hoje | A/B aguardando aprovação ou revisão, por nota; alerta no Slack quando entra lead A |
| Fontes | 3 tentativas com backoff exponencial; falha esgotada mantém o cursor e alerta |

**Guardrails da mensagem** (`validar`): número (preço, prazo, resultado) só se vier do plano ou case citado ou do sinal; e-mail com opt-out ("responda SAIR"); e-mail só com consentimento e endereço corporativo; nota do LinkedIn ≤ 300 caracteres; cita a empresa; frases da base sem alteração; sem promessa proibida ("garantido", "grátis", "sem risco", "zero imposto"…); sem marcador de template. Reprovada vai para "Revisar mensagem" e só pode ser aprovada editada.

## LGPD

- **Fontes públicas ou com consentimento**: formulário e webinar com consentimento registrado (texto e data); perfil público e sinais de empresa por legítimo interesse B2B, só dado profissional.
- **Base legal por lead** e **canais derivados dela**: sem consentimento não há e-mail; e-mail pessoal (gmail etc.) nunca entra na régua; perfil público sem e-mail inferido.
- **Opt-out antes de tudo**: por e-mail, domínio inteiro ou nome + domínio (pega o mesmo titular vindo do perfil público). O lead fica bloqueado, sem canal e sem mensagem, mantido só para supressão.
- **Toda mensagem oferece saída** e nada é enviado sem a aprovação de uma pessoa.
- **Minimização e rastreabilidade**: só campos profissionais; trilha de auditoria por lead (nota, componentes, base legal). O expurgo automático por prazo (`RETENCAO_DIAS`) está no roadmap.

## Avaliação automática

`data/avaliacao.json` tem 30 casos rotulados pelo critério do ICP; cada um roda num banco novo (`python -m src.avaliacao --gate`, no CI a cada push):

| Métrica | Casos | Mínimo | Resultado |
|---|---|---|---|
| Acerto de faixa | 23 com faixa rotulada | 85% | 100% |
| Precisão dos quentes (A) | 10 marcados A | 90% | 100% |
| LGPD (opt-out, concorrente, e-mail pessoal, perfil público) | 5 | 100% | 100% |
| Deduplicação (fontes cruzadas, reentrega, homônimos) | 4 | 100% | 100% |
| Mensagens (guardrail, cita o sinal real, limite do LinkedIn) | 3 | 100% | 100% |

## Qualidade e confiabilidade

- **39 testes** (`pytest`), um por regra: 28 ciclos, nenhum lead duplicado, reentrega idempotente, fonte fora do ar sem perda, retry com backoff, opt-out sem canal nem mensagem, concorrente em D, guardrails (número inventado, sem opt-out, LinkedIn longo), contato bloqueado sem aprovação, nota com citação do ICP, relatórios HTML/PDF, painel embutido sem quebrar o `<script>`, o gate da avaliação e o MCP server (tools só leitura, sem dado pessoal nas respostas, opt-out e concorrente sem mensagem, conversa real por stdio e skill citando só tools que existem).
- **CI antes de tudo**: lint (ruff), testes, avaliação e checagem de que dados e workflows do n8n batem com os geradores, a cada push e PR. O job diário só publica se o gate passar.
- **Reprodutível**: seed fixa, modelo de mensagem determinístico, PDF com data de criação fixa.
- **Sem credenciais no código**: tudo por variável de ambiente; segredos só via `secrets.*` no Actions.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` as mensagens saem do modelo determinístico; se o Claude falhar ou reprovar no guardrail, o determinístico assume. Sem Slack/SMTP as entregas são simuladas e registradas; sem n8n o simulador roda direto na API; erro em qualquer nó do n8n cai no workflow de alerta.

## Estrutura do repositório

```
├── src/
│   ├── gerar_dados.py      # PMEs, pessoas, 5 fontes, incidentes, opt-out e 30 casos de avaliação (seed 42)
│   ├── prospeccao.py       # semana completa: 28 ciclos → relatórios → avaliação → Excel → painel
│   ├── motor.py            # ciclo: abrir, captar, deduplicar, enriquecer, qualificar, mensagens, fechar + ações humanas
│   ├── fontes.py           # conectores simulados, retry com backoff
│   ├── enriquecimento.py   # empresa (CNPJ), setor, porte, senioridade, e-mail pessoal
│   ├── qualificacao.py     # nota 0-100 explicada, cortes do ICP, faixas
│   ├── mensagens.py        # plano e mensagem sugeridos com RAG + guardrails
│   ├── llm.py              # redator opcional com Claude (saída estruturada)
│   ├── rag.py              # BM25 sobre ICP, planos, cases e objeções, com citação
│   ├── banco.py            # SQLite: leads, capturas, sinais, histórico, cursores, ciclos
│   ├── vendedor.py         # vendedora simulada (seed fixa) para a semana de demo
│   ├── relatorios.py       # diário e semanal: HTML, PDF e e-mail
│   ├── avaliacao.py        # avaliação automática (gate do CI)
│   ├── observabilidade.py  # Execucao (ms por etapa), log, auditoria, alerta Slack
│   ├── config.py           # Config 12-factor
│   ├── api/main.py         # FastAPI: etapas para o n8n, fila do vendedor, simulador e painel
│   └── mcp_radar/          # MCP server (stdio): consultas.py (regras das tools) · __main__.py (server)
├── skills/qualificar-lead/ # SKILL.md: como o agente usa as tools (também em .claude/skills/)
├── .mcp.json               # registra o server "radar" no Claude Code ao abrir o repo
├── tests/                  # test_prospeccao.py · test_mcp_radar.py
├── data/                   # fontes/*.json, empresas.csv, optout.csv, base_conhecimento/*.md, avaliacao.json
├── n8n/workflows/          # ciclo-prospeccao, relatorios, alerta-falha (gerados por scripts/gerar_workflows.py)
├── docs/                   # GitHub Pages: index.html (painel) · resultado.json · relatorios/ · demo.gif
├── scripts/                # gerar_workflows.py · gravar_gif.py · gravar_gif.sh · demo_mcp.py
├── output/                 # gerado em runtime: leads.xlsx, prospeccao.db, auditoria.jsonl, execucao.log, e-mails
├── docker-compose.yml      # API + n8n (importa e publica os workflows sozinho)
└── .github/workflows/      # testes.yml (push/PR) · prospeccao.yml (diário)
```

## Rodando na sua máquina

```bash
git clone https://github.com/diegomichelsen/ai-lead-prospector.git
cd ai-lead-prospector
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m src.gerar_dados          # opcional: os dados já estão em data/
python -m src.prospeccao           # semana completa + relatórios + avaliação + painel
python -m src.avaliacao --gate     # só a avaliação
pytest                             # testes
```

Abra `docs/index.html` com duplo clique: o painel funciona offline com o JSON embutido; o ▶ Executar reproduz os 28 ciclos e as ações (aprovar, registrar envio, status, anotações) ficam salvas no navegador.

### Ver o processo inteiro no n8n

```bash
docker compose up --build
```

- Painel ao vivo: http://localhost:8000 · ▶ Executar manda as 28 janelas de 6 h para o webhook do n8n e o painel acompanha ciclo a ciclo; aprovar e registrar contato gravam no SQLite pela API.
- n8n: http://localhost:5678 · os 3 workflows já sobem importados e publicados. Cada janela vira uma execução em *Executions*; o agendamento de 6 h e os relatórios das 07:00 rodam sozinhos.
- Swagger: http://localhost:8000/docs

### Regravar o GIF

```bash
bash scripts/gravar_gif.sh     # sobe a stack, espera ficar pronta e grava docs/demo.gif (requer Docker e ffmpeg)
```

## Usando o Claude

Com `ANTHROPIC_API_KEY` no `.env` (ou `ant auth login`), o Claude (`claude-opus-5-5`, saída estruturada em JSON) reescreve a mensagem sugerida a partir do rascunho, do plano e do case citados. Ele não decide nota, faixa, canal nem envio: a mensagem dele passa pelos mesmos guardrails e ainda precisa estar fundamentada nos trechos citados; se reprovar, falhar ou recusar, fica a versão determinística. `MODO_IA=simulado` força o modelo determinístico (é o que o CI usa).

## MCP server e skill

O Radar também fala [MCP (Model Context Protocol)](https://modelcontextprotocol.io): um agente consulta a prospecção com tools, sem tocar no banco nem no painel. O server usa o SDK oficial (`mcp`, `MCPServer`) e roda por stdio.

| Tool | O que devolve |
|---|---|
| `fila_de_hoje` | Leads A/B para contatar hoje, na ordem do painel, com nota, motivo, *por que agora* e canal sugerido |
| `buscar_leads` | Filtro por texto (sem acento), faixa (`A,B`), setor, UF, status e nota mínima |
| `explicar_nota` | Pontos por critério com o trecho do ICP que justifica cada um (RAG), sinais e evolução da nota |
| `sugerir_mensagem` | Rascunho já validado pelos guardrails (e-mail, LinkedIn, roteiro), com plano e case citados |
| `consultar_base` | Busca no ICP, oferta, cases e respostas a objeções |
| `verificar_optout` | Se um e-mail ou telefone pediu para não ser contatado |
| `resumo_semana` | KPIs, funil e resultado da avaliação |

**Regras do server**

- **Só leitura.** Todas as tools são marcadas `readOnlyHint`; nenhuma aprova, envia ou altera lead. A resposta de `fila_de_hoje` e de `sugerir_mensagem` lembra que a vendedora aprova e envia pelo painel.
- **LGPD.** Nenhuma resposta traz e-mail, telefone ou URL de perfil, só os canais disponíveis (minimização). Lead com opt-out aparece só como bloqueado, sem nome, e não é encontrado por busca de nome.
- **Mesmas regras do motor.** Concorrente e faixas C/D não recebem mensagem; a nota não é recalculada pelo agente.
- **Erros de uso viram resposta de erro** com orientação (ex.: id inexistente → "use `buscar_leads`"), sem derrubar o server.

A skill [`skills/qualificar-lead/SKILL.md`](skills/qualificar-lead/SKILL.md) ensina o agente a usar as tools: fluxos para "quem contato hoje", "por que essa nota", "me dá a mensagem" e objeções, sempre citando a fonte e fechando com "Rascunho para sua aprovação. Nada foi enviado."

**Usar no Claude Code:** abra o repositório. O `.mcp.json` registra o server `radar` e a skill está em `.claude/skills/`. Pergunte: *"quais leads contatar hoje e por quê?"*.

**Usar no Claude Desktop** (`claude_desktop_config.json`):

```json
{ "mcpServers": { "radar": { "command": "python", "args": ["-m", "src.mcp_radar"], "cwd": "/caminho/ai-lead-prospector" } } }
```

**Demo sem agente:** `python scripts/demo_mcp.py` sobe o server, conecta um cliente MCP real por stdio e faz a pergunta do dia. Saída com os dados de 07/12/2026:

```text
tools: fila_de_hoje, buscar_leads, explicar_nota, sugerir_mensagem, consultar_base, verificar_optout, resumo_semana 

Fila de 2026-12-07: 25 leads, 5 quentes. Top 3:

▸ André Souza · CEO · Selvia Digital — nota 88 (A)
  por que agora: visitou a página de planos; Selvia Digital recebe aporte para abrir novas unidades
  Setor              25/25  Agências e serviços digitais · setor prioritário  [icp.md › Setores prioritários]
  Porte              20/20  5 funcionários  [icp.md › Porte ideal]
  Decisor            20/20  CEO · C-level/diretoria  [icp.md › Decisores]
  Sinais de compra   23/35  visitou a página de planos (+15); Selvia Digital recebe aporte para abrir novas unidades (+8)  [icp.md › Sinais de compra]
  canal: linkedin · fontes: oferta.md › Contabilidade para o Simples Nacional, cases.md › Case agências e serviços digitais

▸ Carla Vieira · Gerente Administrativa · Selveo Digital — nota 86 (A)
  por que agora: usou o simulador de impostos; vaga aberta: Analista Fiscal
  Setor              25/25  Agências e serviços digitais · setor prioritário  [icp.md › Setores prioritários]
  Porte              20/20  21 funcionários  [icp.md › Porte ideal]
  Decisor            14/20  Gerente Administrativa · gestão  [icp.md › Decisores]
  Sinais de compra   27/35  usou o simulador de impostos (+15); vaga aberta: Analista Fiscal (+12)  [icp.md › Sinais de compra]
  canal: email · fontes: oferta.md › Planejamento tributário, cases.md › Case agências e serviços digitais

▸ Rodrigo Batista · Proprietário · Ondarane Digital — nota 80 (A)
  por que agora: usou o simulador de impostos
  Setor              25/25  Agências e serviços digitais · setor prioritário  [icp.md › Setores prioritários]
  Porte              20/20  32 funcionários  [icp.md › Porte ideal]
  Decisor            20/20  Proprietário · C-level/diretoria  [icp.md › Decisores]
  Sinais de compra   15/35  usou o simulador de impostos (+15)  [icp.md › Sinais de compra]
  canal: email · fontes: oferta.md › Planejamento tributário, cases.md › Case agências e serviços digitais

Rascunho para aprovação humana. O Radar não envia nada: a vendedora revisa, aprova e envia pelo painel.
```

O CI roda essa demo a cada push e PR; os testes em `tests/test_mcp_radar.py` conversam com o server pelo protocolo (listar tools, chamar, receber erro).

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `ANTHROPIC_API_KEY` | ativa o redator com Claude | vazio (determinístico) |
| `MODO_IA` | `auto`, `simulado` ou `claude` | `auto` |
| `MODELO_IA` / `ESFORCO_IA` | modelo e esforço do Claude | `claude-opus-5-5` / `low` |
| `INTERVALO_HORAS` / `SOBREPOSICAO_MIN` | janela de captação e releitura | `6` / `60` |
| `TENTATIVAS_FONTE` / `ESPERA_RETRY_MS` | retry por fonte e backoff base | `3` / `0` |
| `FAIXA_A` / `FAIXA_B` / `FAIXA_C` | cortes de potencial | `75` / `55` / `35` |
| `SINAL_VALIDADE_DIAS` | validade de um sinal de compra | `30` |
| `LIMITE_LINKEDIN` | caracteres da nota de conexão | `300` |
| `MIN_ACERTO_FAIXA` / `MIN_PRECISAO_QUENTES` | gate da avaliação | `0.85` / `0.90` |
| `SLACK_WEBHOOK_URL` | alertas de lead quente e falha de fonte | vazio (simulado) |
| `SMTP_HOST` / `SMTP_PORTA` / `SMTP_USUARIO` / `SMTP_SENHA` / `EMAIL_RELATORIO` | e-mail dos relatórios | vazio (`.eml` simulado) · `comercial@prisma.exemplo` |
| `VENDEDOR_NOME` | assinatura das mensagens | `Lia Torres` |
| `N8N_WEBHOOK_BASE` | onde o simulador entrega as janelas | `http://localhost:5678/webhook` |
| `BANCO_SQLITE` | arquivo do banco | `output/prospeccao.db` |
| `DEMO_ATRASO_MS` | pausa entre janelas no simulador ao vivo | `0` (compose: `600`) |
| `RADAR_RESULTADO` / `RADAR_OPTOUT` | o que o MCP server lê | `docs/resultado.json` / `data/optout.csv` |

## Publicação

1. **Settings → Pages**: Source *Deploy from a branch*, branch `main`, pasta `/docs`.
2. **Settings → Actions → General**: *Workflow permissions* em **Read and write**.
3. **Actions → Prospecção de leads → Run workflow** (depois roda todo dia às 07:00 de Brasília).
4. Opcional: segredos `SLACK_WEBHOOK_URL` e `ANTHROPIC_API_KEY` (e `MODO_IA: auto` no workflow).

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| Fontes em JSON com falhas simuladas | formulário do site (webhook do CRM/RD Station), plataforma de webinar, provedor de dados de empresas licenciado, APIs de vagas e de notícias |
| Base de empresas fictícia | API de dados abertos do CNPJ (Receita) com cache, incluindo regime tributário e data de abertura |
| Vendedora simulada | o comercial do escritório no painel ou no CRM (HubSpot, Pipedrive, RD Station CRM) via API |
| Envio registrado manualmente | envio pelo e-mail da vendedora ou ferramenta de engajamento, sempre após aprovação |
| SQLite | Postgres com retenção conforme LGPD e registro das bases legais |
| RAG BM25 sobre Markdown | base comercial versionada, embeddings + reranker |
| Alertas e e-mail simulados | Slack/Teams e SMTP reais (já suportados por variável de ambiente) |

## Roadmap

- [x] Captação 24 h com cursor, sobreposição, retry e idempotência
- [x] Nota 0-100 explicada com citação do ICP e requalificação por sinal
- [x] Plano e mensagem sugeridos com RAG, guardrails e aprovação humana
- [x] LGPD: base legal, canais, opt-out por e-mail, domínio e titular
- [x] Relatórios diário e semanal (HTML, PDF, e-mail) e n8n com workflows que sobem sozinhos
- [x] MCP server só leitura + skill `qualificar-lead` para agentes
- [ ] Expurgo automático por prazo de retenção (LGPD)
- [ ] Integração com CRM (criar negócio ao marcar reunião)
- [ ] Regime tributário e data de abertura do CNPJ como sinais (empresa nova, Simples perto do teto)
- [ ] Aprendizado dos pesos da nota com o resultado das reuniões
- [ ] Avaliação também contra o Claude, com relatório comparativo
- [ ] Sequência de follow-up (D+3, D+7) com aprovação em lote

## Autor

**Diego Michelsen** · [github.com/diegomichelsen](https://github.com/diegomichelsen)
