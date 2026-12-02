## 1. Objectif

MIRO AI est un assistant privé qui aide les utilisateurs métier à consulter les données auxquelles ils ont accès. Les réponses doivent être vérifiables.

Il distingue deux modes :
- **Selon le système Odoo** : investiguer les données runtime de l'instance.
- **D'après les documents** : chercher dans les documents internes et répondre à partir des passages retrouvés.

L'utilisateur peut choisir le mode dans l'interface. il n'a qu'un seul choix

## 2. Périmètre fonctionnel

### 2.1 Données ERP

Les questions portant sur des valeurs actuelles — statut, nombre, liste ou agrégation — doivent utiliser les outils ORM existants en lecture seule. Les opérations de création, modification et suppression sont hors périmètre du PoC.

La lecture d'une donnée métier s'effectue sous l'identité authentifiée du demandeur. L'identité et les permissions ne proviennent jamais du LLM. 

### 2.2 Documentation interne

La branche documentaire utilise drive . Une réponse doit être fondée sur les passages récupérés.


## Prerequisites

| Dependency | Version | Notes |
|---|---|---|
| **Python** | 3.11+ | Tested on Python 3.11.2 and 3.13.5 (Linux) |
| **PostgreSQL** | 14+ | Database server for Odoo |
| **Odoo 17 Community** | 17.0 | Source install at `~/odoo-17.0` |
| **Git** | any | Version control |
| **OS** | Linux | Debian/Ubuntu recommended |

### LLM and Embedding Providers

Inference uses OpenAI-compatible endpoints, by default private ones (Ollama or vLLM on the AWS instance or reachable from it). There is no automatic fallback to a cloud provider.

An administrator can point the answers at any OpenAI-compatible endpoint (vLLM, a hosted provider) in *MIRO AI > Settings*: *Answer model endpoint* (base URL with its path, for example `https://api.example.com/v1`) and *Answer model*. Its API key is the masked *Answer model API key* field (stored in the database, so it is in the backups: use a key limited to this usage), else the `LLM_API_KEY` variable of the Odoo server. Embeddings always stay on the *Inference server* (changing the embedding model requires re-indexing). With a hosted provider, the questions and the data read by the assistant leave the instance. The prompts and the tool calling are tuned on `gemma4:26b`: another model must be checked with the benchmarks before use.


## Complete Setup Guide (New Machine)

### Step 0 : Install system dependencies

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-dev \
    postgresql postgresql-client libpq-dev \
    git build-essential libxml2-dev libxslt1-dev \
    libjpeg-dev libfreetype6-dev zlib1g-dev \
    libsasl2-dev libldap2-dev libssl-dev \
    node-less npm
```

### Step 1 : Clone this repository

```bash
cd ~
git clone https://github.com/katsuki2000/odoo-ia-prototype.git
cd odoo-ia-prototype
```

### Step 2 : Install Odoo 17 (if not already present)

```bash
cd ~
git clone https://github.com/odoo/odoo.git --branch 17.0 --depth 1 odoo-17.0
```

### Step 3 : Configure the `.env` file

Copy the example configuration or create your `.env`:

```bash
cp .env.example .env
```

The `.env` holds **secrets, service addresses, and paths that vary by machine or deployment** (for example, the Odoo installation and addon locations). Application behavior, model choices, thresholds, and limits remain constants in `engine/config/settings.py`.

**Inference server (Ollama / vLLM)**: there is no implicit server. In Odoo, set its address in *MIRO AI > Settings > Inference server* (an empty address makes the assistant refuse to start the LLM client). Scripts and benchmarks run outside Odoo read it from `.env`:
```dotenv
OLLAMA_HOST=http://<aws-instance-address>:11434
```

### Step 4 : Install the Python dependencies

Odoo and the addon share one virtual environment. Where both pin the same package, the addon's version wins, so those seven pins are removed from Odoo's list:

```bash
cd ~/odoo-17.0
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
grep -viE '^(idna|jinja2|markupsafe|pillow|python-dateutil|requests|urllib3)\b' requirements.txt > /tmp/odoo_requirements.txt
pip install -r /tmp/odoo_requirements.txt -r ~/odoo-ia-prototype/odoo_addons/miro_ai/requirements.txt
pip check
```

The addon also needs the `tesseract` and `pdftoppm` programs (OCR of scanned PDFs). Odoo refuses to install the module when a dependency is missing:

```bash
sudo apt install -y tesseract-ocr tesseract-ocr-fra poppler-utils
```

### Step 5 : Configure PostgreSQL for Odoo

```bash
# Create the PostgreSQL user
sudo -u postgres createuser -s odoo
sudo -u postgres psql -c "ALTER USER odoo WITH PASSWORD 'odoo';"

# Create the database
sudo -u postgres createdb -O odoo odoo-dev
```

### Step 6 : Configure Odoo (`odoo.conf`)

Create or update `~/odoo-17.0/odoo.conf`. Ensure the `odoo_addons` folder from this repository is included in your `addons_path`:

```ini
[options]
db_host = localhost
db_port = 5432
db_user = odoo
db_password = odoo
addons_path = addons,<path-to-this-repository>/odoo_addons
workers = 0
limit_time_real_cron = 3600
```

*(Replace `<path-to-this-repository>` with the absolute path where you cloned this repository.)*

- The questions are answered by the scheduled action *MIRO AI: answer the questions*, in a cron worker, never in the HTTP workers: each question is recorded, wakes that action, and the browser polls the answer from the database. Keep `max_cron_threads` at 1 or more (default 2). One copy of the action answers one question at a time; to answer several at once, duplicate the action and raise `max_cron_threads` by as many, so the other scheduled actions (Drive synchronization, mail queue) keep a thread.
- A question is marked running before it is answered: if its cron worker is stopped, that question is reported as too slow to its user and never answered twice.
- With `workers = 0` the vector index can be a local folder. With `workers > 0`, set the *Vector store server* in *MIRO AI > Settings*: the cron workers and the HTTP workers are separate processes that must read the same index.
- `limit_time_real_cron` bounds one pass of a scheduled action: the Drive synchronization and the answer to one question. Without it, Odoo applies `limit_time_real` (120 s), which can stop a long first indexing or a slow answer; keep it above the *Maximum response time* of the settings.
- Use one database per instance: the vector index and the conversations are not separated by database.

### Step 7 : Verify the custom Odoo modules

The custom module `miro_ai` is bundled inside this repository in `odoo_addons/`. Because you added that folder to `addons_path` in Step 6, Odoo detects it automatically.

### Step 8 : Initialize Odoo and install modules

```bash
cd ~/odoo-17.0

# Initialize database with base module
python3 odoo-bin -c odoo.conf -d odoo-dev -i base --stop-after-init

# Install miro_ai module
python3 odoo-bin -c odoo.conf -d odoo-dev -i miro_ai --stop-after-init

# Install the native maintenance module (used by the benchmark questions)
python3 odoo-bin -c odoo.conf -d odoo-dev -i maintenance --stop-after-init
```


### Step 9 : Synchronize the documents into the vector store (ChromaDB)

The documents live in the approved Google Drive folders (subfolders included; PDF, markdown, text and docx files, Google Docs are exported to docx). The scheduled action *MIRO AI: synchronize the Google Drive documents* synchronizes them every 5 minutes: new and changed files are added, and the chunks of files that left the approved folders are removed. In *MIRO AI > Settings*, enter the folder IDs and check *Readable by all assistant users*; also enter the absolute path of the read-only credentials file (it stays on the server; its content is never stored in the database). Without them the documentation mode has no source. See [Google Drive Corpus](#google-drive-corpus).

---

## Production Environment

A copied addon no longer finds the `.env` of this repository: what varies per deployment is entered in *MIRO AI > Settings* (inference server address, Drive folder IDs and approval, path of the Google credentials file, reasoning trace).

Keep the Google credentials file outside the repository and the addon. Only root and the Odoo user should read it.

The reasoning trace is off by default: when an administrator turns it on, it writes question previews, tool arguments and excerpts of the data read, one file per day in `reasoning_trace/`, and the daily cleanup deletes the files older than the *Log retention*, like the history.

The addon never writes inside its own folder. The ChromaDB index, the ingestion log and the reasoning trace go to `$XDG_DATA_HOME/miro_ai` (`~/.local/share/miro_ai`), which the Odoo user must be able to write. To move the ChromaDB index, give the Odoo service `CHROMA_PATH`, for instance with systemd:

```ini
# in the [Service] section of the Odoo unit
Environment=CHROMA_PATH=/var/lib/miro_ai/chroma_db
```

---

## Running the Project

```bash
cd ~/odoo-17.0
source .venv/bin/activate
python odoo-bin -c odoo.conf
```

Odoo is available at **http://localhost:8069**. There is no other service to start.

### Using the Odoo Interface

1. Open **http://localhost:8069** in your browser.
2. Click the **MIRO AI** button (purple badge) in the top-right navbar (Systray).
3. The AI assistant drawer opens, automatically contextualized to the current model and record.
4. Ask your questions in natural language.
5. In both modes, the paperclip attaches a PDF, DOCX, TXT or MD file (or a PNG, JPG or WEBP image; 5 MB at most, 3 per conversation, first 12 000 characters read; the first 5 pages of a scanned PDF are read by OCR and images are sent as they are to the vision model) to the current conversation only: it leaves with the next message (shown above it) and stays available for the follow-up questions; it is not indexed and disappears when Odoo restarts. The user's files are shown to the model apart from the knowledge base and the Odoo data, and are never presented as company rules.

---

## Running Tests

The tests run in the same virtual environment as Odoo:

```bash
source ~/odoo-17.0/.venv/bin/activate
cd ~/odoo-ia-prototype
pip install -r requirements-test.txt
pytest tests -m "not integration"
```

`pytest` runs the engine and the addon with a stubbed Odoo. The tests of the addon inside a real Odoo (access rules, answer cron, ORM connector, HTTP routes) run on a disposable database:

```bash
cd ~/odoo-17.0
python odoo-bin -c odoo.conf -d miro_ai_test -i miro_ai --test-enable --test-tags /miro_ai --stop-after-init --http-port 8099
```

---

## Repository Structure

```text
odoo-ia-prototype/
├── evaluation/                     # Model comparison and benchmarking
│   ├── settings.py                 #   Settings read by benchmarks and scripts only
│   └── data/                       #   Question banks (JSON)
├── odoo_addons/miro_ai/            # Odoo 17 module
│   ├── __manifest__.py             #   Module manifest (v17.0.1.0.4)
│   ├── requirements.txt            #   Python dependencies of the engine (checked against the manifest by a test)
│   ├── engine/                     #   AI engine, relative imports only (importable as `engine` outside Odoo)
│   │   ├── config/                         # Deployment settings and constants
│   │   │   ├── settings.py                 #   Central configuration
│   │   │   └── google_drive.py             #   Drive corpus settings
│   │   ├── core/
│   │   │   ├── graph/                      #   Main LangGraph pipeline, routing, verification
│   │   │   │   ├── graph.py                #     Graph definition and entry point
│   │   │   │   ├── answer.py               #     One question of one user (memory, attachments, graph)
│   │   │   │   ├── graph_nodes.py          #     Node implementations
│   │   │   │   └── verify_node.py          #     Answer verification node
│   │   │   ├── verification/               #   Claim extraction, checking, sentence analysis
│   │   │   │   ├── extractors.py           #     Number, XML ID, method call extractors
│   │   │   │   ├── checkers.py             #     Claim verifiers
│   │   │   │   ├── verifier.py             #     Verification orchestrator
│   │   │   │   ├── base_methods.py         #     Known ORM method registry
│   │   │   │   ├── context.py              #     Verification context
│   │   │   │   └── sentence_bounds.py      #     Sentence boundary detection
│   │   │   ├── session/                    #   Reasoning traces
│   │   │   ├── evidence.py                 #   Observation evidence collection
│   │   │   ├── llm.py                      #   LLM client factory
│   │   │   ├── schemas.py                  #   Core data schemas
│   │   │   └── state.py                    #   Graph state definition
│   │   ├── document_rag/                   # Documentary RAG pipeline
│   │   │   ├── attachments/                #   Files attached to a conversation (upload, reading, ephemeral store)
│   │   │   ├── ingestion/                  #   Document loading and chunking
│   │   │   │   ├── pdf_loader.py           #     PDF loading with OCR fallback
│   │   │   │   ├── document_loader.py      #     Multi-format loader dispatcher
│   │   │   │   ├── docx_reader.py          #     DOCX to markdown
│   │   │   │   ├── wiki_loader.py          #     Wiki/markdown loading
│   │   │   │   ├── file_formats.py         #     Format detection
│   │   │   │   ├── scan_root.py            #     Source path computation
│   │   │   │   ├── google_drive.py         #     Drive API client
│   │   │   │   ├── google_drive_sync.py    #     Full Drive sync logic
│   │   │   │   ├── google_drive_job.py     #     One pass of the scheduled synchronization
│   │   │   │   └── logging_utils.py        #     Ingestion logging
│   │   │   ├── vectorstore/                #   Vector store management
│   │   │   │   ├── chroma_manager.py       #     ChromaDB collection management
│   │   │   │   ├── chroma_helpers.py       #     Chroma utility functions
│   │   │   │   └── embedding_functions.py  #     Ollama embedding wrapper
│   │   │   ├── retrieval/                  #   Search and ranking
│   │   │   │   ├── search.py               #     Main search orchestration
│   │   │   │   ├── search_hybrid.py        #     Hybrid vector + BM25 search
│   │   │   │   ├── search_contiguous.py    #     Contiguous chunk expansion
│   │   │   │   ├── search_ranking.py       #     Result ranking (RRF)
│   │   │   │   ├── bm25_index.py           #     BM25 lexical index
│   │   │   │   └── drive_guard.py          #     Drive availability guard
│   │   │   └── generation/                 #   LLM answer generation
│   │   │       ├── generate_node.py        #     LangGraph documentary node
│   │   │       ├── generate_helpers.py     #     Source aliasing, confidence, verification
│   │   │       └── prompts.py              #     RAG system prompts
│   │   └── erp_data/                       # Odoo ERP data querying
│   │       ├── connector/                  #   Odoo connection layer
│   │       │   ├── odoo_connector.py       #     In-process Odoo ORM connector
│   │       │   └── odoo_context.py         #     User identity and company context
│   │       ├── runtime/                    #   Security boundary & execution sandbox
│   │       │   ├── discovery.py            #     Model/field schema discovery
│   │       │   ├── identity.py             #     User identity enforcement
│   │       │   ├── validation.py           #     Input validation
│   │       │   ├── errors.py               #     Runtime error types
│   │       │   └── types.py                #     Type definitions
│   │       ├── tools/                      #   Typed read-only ORM tools
│   │       │   ├── read_tools.py           #     ORM read operations
│   │       │   └── langchain_tools.py      #     LangChain tool wrappers
│   │       └── agent/                      #   ERP agent
│   │           ├── orm_agent_node.py       #     LangGraph ORM agent node
│   │           ├── orm_agent_helpers.py    #     Agent utilities (plan, synthesis)
│   │           └── prompts.py              #     ERP system prompts
│   ├── controllers/                #   HTTP controllers of the assistant
│   ├── models/                     #   Odoo models (log, settings, Drive synchronization)
│   ├── data/                       #   Scheduled action
│   ├── migrations/                 #   Upgrade scripts
│   ├── views/                      #   XML views and menus
│   ├── security/                   #   Access rules (CSV + record rules)
│   ├── static/src/                 #   Frontend (JS, CSS, XML templates)
│   └── i18n/                       #   Translations (fr.po)
├── scripts/                        # Evaluation and utility scripts
├── tests/                          # Unit, integration and evaluation tests
│   ├── core/                       #   Graph, verification, LLM, sessions
│   ├── config/                     #   Settings
│   ├── document_rag/               #   Documentary RAG
│   ├── erp_data/                   #   ERP agent, connector, runtime
│   ├── evaluation/                 #   Benchmark and evaluation tooling
│   ├── miro_ai/                    #   Odoo addon
│   └── architecture/               #   Import layer rules
├── todo/                           # Project documentation
│   ├── architecture.md             #   Target architecture
│   ├── rules.md                    #   Development rules
│   └── contexte.txt                #   Work log
├── .github/workflows/ci.yml        # CI pipeline
├── .env.example                    # Template for deployment-specific values
└── requirements-test.txt           # Dev, test and evaluation dependencies
```

The system mode runs one agent loop over the typed, read-only ORM tools (`fields_get`, `search`, `read`, `search_read`, `search_count`, `read_group`, `name_search`); reads run under the requester's identity, so an instruction injected in a question cannot widen access, and out-of-scope questions get the fixed refusal from the prompt. The documentary path remains a separate RAG route.

---

## Configuration Reference

### Settings (`engine/config/settings.py`)

`engine/config/` reads from the environment (`.env` or the shell) only what varies per machine or deployment: secrets, addresses of the LLM server and the Odoo instance, and locations of the Odoo installation (each with a portable default), listed below. Application behavior, model choices, thresholds, limits, and other stable settings are constants in `engine/config/settings.py` or `engine/config/google_drive.py`; paths to external installations may be configured per machine.

| Variable | Required | Default | Description |
|---|---|---|---|
| `OLLAMA_HOST` | Outside Odoo only | none | Ollama server address for scripts and benchmarks; inside Odoo the address comes from *MIRO AI > Settings* |
| `LLM_API_KEY` | No | `ollama` | Fallback of the *Answer model API key* setting, and the key of scripts run outside Odoo; Ollama ignores it |
| `ODOO_SOURCE_PATH` | No | the installed `odoo` package | Odoo source checkout (set only outside Odoo); the answer verifier reads the native ORM method names from `odoo/models.py` |
| `ODOO_URL` | Benchmarks and manual checks only | `http://localhost:8069` | Address of the instance they target |
| `ODOO_DB` | Benchmarks and scripts only | none | Database they target; a user request always uses its own database |
| `ODOO_BENCH_PASSWORD` | Benchmarks and manual checks only | none | Password of the Odoo user the model benchmark and `scripts/manual_check_odoo_assistant.py` sign in as |
| `CHROMA_PATH` | No | `$XDG_DATA_HOME/miro_ai/chroma_db` (`~/.local/share/miro_ai/chroma_db`) | ChromaDB index folder, outside the repository; rebuilt by the Drive synchronization |
| `GOOGLE_APPLICATION_CREDENTIALS` | No | none | Fallback of the *Google credentials file* setting: read by the Google client library when that setting is empty |

---

## Troubleshooting

| Problem | Cause | Solution |
|---|---|---|
| The assistant is temporarily unavailable | The inference server is not running or reachable | Start it or check the address in *MIRO AI > Settings*; the Odoo log has the cause |
| The module cannot be installed (missing dependency) | A Python package, `tesseract` or `pdftoppm` is missing | Follow Step 4 |
| `InvalidDimensionException` in ChromaDB | Switched embedding model without re-indexing | Stop Odoo, run `rm -rf "${CHROMA_PATH:-$HOME/.local/share/miro_ai/chroma_db}"`, restart: the synchronization rebuilds the index |
| MIRO AI button not visible in Odoo | Module not loaded or browser cache | Run `python odoo-bin -c odoo.conf -d odoo-dev -u miro_ai --stop-after-init` and refresh with Ctrl+F5 |
| A document added to Google Drive is not found | The next synchronization has not run yet or the Drive settings or credentials are missing | Wait, or run the scheduled action manually, and check the Odoo log |
| Odoo restarts during the first indexing | A cron pass exceeded the time limit | Raise `limit_time_real_cron` (Step 6) |
| Every question ends as too slow | No cron worker answers them (`max_cron_threads = 0`, the action is archived) or the queue is long | Check *MIRO AI: answer the questions* in the scheduled actions and `max_cron_threads` (Step 6) |

---

## Google Drive Corpus

For initial setup, see [Step 9](#step-9--synchronize-the-documents-into-the-vector-store-chromadb).

### Authentication

Enable the Google Drive API in your Google Cloud project. Use Application Default Credentials (ADC), preferably a dedicated service account with **reader access only** to the approved folders. Share those folders with the service account. On AWS, use supported workload identity federation or a credential file provisioned outside the repository (or in the git-ignored `secrets/` folder at the repository root). Authorized-user ADC is also supported; there is no interactive OAuth setup.

Never commit credential JSON, index it as a document, or paste keys into chat.

### Synchronization behavior

Each cycle uses a **full paginated folder inventory**, not Drive Changes or a persistent cursor. File revisions avoid unnecessary downloads. Inventory limits or incomplete listings abort before removal. Timeouts, generic 403/quota errors and other ambiguous failures do not imply deletion.

After a complete inventory, Drive chunks for files absent from the selected corpus, unsupported files, or files explicitly marked non-downloadable are deactivated before physical deletion. Ingestion of current readable files reuses the original loaders and adds replacement chunks before deleting old ones.

If a configured root folder returns 404, the entire Drive corpus of that collection is deactivated and purged. Generic 403 errors pause synchronization without purging. A download error occurring after inventory does not revoke an existing indexed copy.

The retrieval pipeline checks current chunk IDs and the `drive_active` flag for vector/lexical candidates. Stale BM25 entries for removed/deactivated Drive chunks are excluded. The shared lexical (BM25) index compares its chunk IDs with ChromaDB on each retrieval and rebuilds itself when they differ, so lexical search follows the index.

This is periodic shared-corpus reconciliation, not instantaneous revocation or an end-user permission check. Already generated answers and requests in flight are not erased by chunk removal. Do not use a private/dynamically restricted corpus with this shared-reader model.

### Manual synchronization

In developer mode, open *Settings > Technical > Scheduled Actions*, then *Run Manually* on *MIRO AI: synchronize the Google Drive documents*. A lock in the Chroma directory excludes a second synchronization.

### Supported formats

PDF, TXT, Markdown and DOCX reuse existing loaders. Google Docs export as DOCX. Other Google-native types and shortcuts are skipped. Subfolders and shared-drive listing flags are supported. Downloads are bounded and temporary. Redirects are refused to avoid forwarding bearer tokens. Sources retain stable Drive file URLs.

### Safety notes

- One approved shared Drive corpus per target RAG collection; no mapping between Google accounts and Odoo users is required.
- Keep one Drive corpus per collection; use separate storage/collections for distinct audiences or tenants. Changing the folder set authorizes reconciliation against the new set, including removal of old out-of-scope chunks.
- Request timeout, size limits, file-count limits and sync interval are constants of `engine/config/google_drive.py`.
