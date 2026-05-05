# IST Bolseiros — Engenharia Eletrotécnica e de Computadores

Ferramenta que monitoriza automaticamente os editais de bolsas publicados em [drh.tecnico.ulisboa.pt/bolseiros/recrutamento](https://drh.tecnico.ulisboa.pt/bolseiros/recrutamento/) e envia uma notificação no Discord quando aparecem novos editais para o Departamento de Engenharia Eletrotécnica e de Computadores (DEEC).

## Como funciona

1. Vai buscar a tabela de editais em aberto no site do IST.
2. Para cada edital, verifica primeiro os campos da tabela (Área / Projeto, Tipo de bolsa, Responsável).
3. Se não encontrar correspondência nos campos da tabela, descarrega o PDF do edital e analisa o seu conteúdo — útil quando a área listada é apenas o nome de um projeto sem mencionar o departamento.
4. Os resultados dos PDFs ficam guardados em cache para evitar transferências repetidas.
5. Os editais já notificados ficam registados localmente para que só sejas avisado de entradas novas.

## Requisitos

- Python 3.11+
- Webhook de Discord (instruções abaixo)

## Instalação

```bash
git clone https://github.com/antoniolox1721/ist-eec-bolseiros.git
cd ist-eec-bolseiros
pip install -r requirements.txt
```

## Utilização

**Executar uma vez (sem notificação, apenas para ver o que está disponível):**
```bash
python scraper.py --list-all --dry-run
```

**Executar com webhook do Discord:**
```bash
python scraper.py --webhook "https://discord.com/api/webhooks/SEU_ID/SEU_TOKEN"
```

**Verificar periodicamente (a cada 2 horas):**
```bash
python scraper.py --webhook "https://discord.com/api/webhooks/..." --check-interval 7200
```

**Forçar notificação mesmo para editais já vistos (útil para testar o webhook):**
```bash
python scraper.py --webhook "https://discord.com/api/webhooks/..." --force
```

### Opções disponíveis

| Opção | Descrição |
|---|---|
| `--webhook URL` | URL do webhook do Discord |
| `--dry-run` | Executa sem enviar notificações |
| `--list-all` | Mostra todos os editais encontrados com o estado de correspondência |
| `--force` | Notifica mesmo para editais já vistos |
| `--check-interval N` | Corre em ciclo, verificando a cada N segundos |

## Como criar um webhook no Discord

1. Abre as definições do canal de Discord onde queres receber as notificações.
2. Vai a **Integrações → Webhooks → Novo Webhook**.
3. Dá um nome (por exemplo, `IST EEC Bolseiros`) e copia o URL.
4. Usa esse URL como argumento `--webhook`.

## Agendar com o Agendador de Tarefas do Windows

1. Abre o **Agendador de Tarefas** (`taskschd.msc`).
2. Cria uma nova tarefa básica.
3. Define o gatilho para **Diariamente**, com repetição a cada **2 horas**.
4. Em **Ação**, define:
   - Programa: `python`
   - Argumentos: `C:\caminho\para\scraper.py --webhook "https://discord.com/api/webhooks/..."`

## Agendar com cron (Linux/macOS)

```bash
# Verificar a cada 2 horas
0 */2 * * * cd /caminho/para/ist-eec-bolseiros && python scraper.py --webhook "https://discord.com/api/webhooks/..."
```

## Ficheiros gerados

| Ficheiro | Descrição |
|---|---|
| `.seen_editais.json` | Editais já notificados (evita notificações duplicadas) |
| `.pdf_cache.json` | Cache dos resultados de análise dos PDFs |

Estes ficheiros são ignorados pelo Git (`.gitignore`) e gerados automaticamente na primeira execução.
