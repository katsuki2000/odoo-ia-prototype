## 1. Purpose

MIRO AI is a private assistant that helps business users consult the data they have access to. Its answers must be verifiable.

It has two modes, and the user picks one in the interface:
- **From the Odoo system**: investigate the live data of the instance.
- **From the documents**: search the internal documents and answer from the passages found.

## 2. Functional scope

### 2.1 ERP data

Questions about current values (status, number, list or aggregation) use the read-only ORM tools. Creating, changing and deleting records is out of scope.

Business data is read under the authenticated identity of the requester. Identity and permissions never come from the LLM. The agent finds the model of a concept from its name or label, or from the label of one of its fields (the Drive folder IDs are a field of the MIRO AI settings): `ir.model.miro_ai_search_fields` returns only the fields `fields_get` would show the user, on the models they may read. The system parameters (`ir.config_parameter`, Odoo's store of technical secrets such as the session signing key and the API key) are never read by the agent, even for an administrator.

### 2.2 Internal documents

The documentary mode searches the documents synchronized from the approved Google Drive folders. An answer must rest on the passages found.

### 2.3 Languages

The code, the prompts and the fixed texts are written in English; Odoo translates them (`i18n/*.po`). Every answer is written in the language of the requester's Odoo account, whatever the language of the question or of the documents:
- the prompts tell the model the locale of the user (for example `fr_FR`), never a language guessed from the question;
- Odoo data is read with that language in the context, so names, labels and selection values come back as the user sees them in Odoo;
- dates follow the time zone of the user's account: the datetimes read from Odoo (stored in UTC) are given with their offset, the date of the day is the user's, and date groupings use that time zone;
- the fixed answers of the engine (no source, no data, model unreachable, out of scope...), the sources line and the verification notice are translated by Odoo: `engine/core/messages.py` marks them with `_lt`, so the translation export of Odoo collects them with the rest of the module.

To add a language, translate `i18n/miro_ai.pot` into `i18n/<language>.po`. Prompts tuned on `gemma4:26b` were written in French before this rule: replay the benchmarks after a prompt change.

## Prerequisites

| Dependency | Version | Notes |
|---|---|---|
| **Python** | 3.11+ | Tested on Python 3.11.2 and 3.13.5 (Linux) |
| **PostgreSQL** | 14+ with **pgvector** | Database server for Odoo; the extension `vector` holds the document index (Step 5) |
| **Odoo 17 Community** | 17.0 | Source install at `~/odoo-17.0` |
| **Git** | any | Version control |
| **OS** | Linux | Debian/Ubuntu recommended |

### LLM and Embedding Providers

Inference uses OpenAI-compatible endpoints, by default private ones (Ollama or vLLM on the AWS instance or reachable from it). There is no automatic fallback to a cloud provider.

An administrator can point the answers at any OpenAI-compatible endpoint (vLLM, a hosted provider) in *MIRO AI > Settings*: *Answer model endpoint* (base URL with its path, for example `https://api.example.com/v1`) and *Answer model*. Its API key is entered in the *Answer model API key* field, which is write-only: a new key replaces the saved one, *API key saved* tells whether one exists and *Remove the key* deletes it; the key is never shown again, not even to the assistant. *Send the reasoning level* (ticked by default) is unticked for an endpoint that refuses the setting (error "Thinking budget is not supported", for example Gemma on the Gemini API). It is stored in the system parameters (`miro_ai.llm_api_key`), so it is in the backups: use a key limited to this usage. Without a saved key, the `LLM_API_KEY` variable of the Odoo server is used. Embeddings always stay on the *Inference server* (after a change of embedding model, the next synchronization re-indexes the documents). What a provider attaches to its own tool calls (the thought signatures of Gemini 3, without which the next request is refused) is sent back to it unchanged (`engine/core/llm.py`). With a hosted provider, the questions and the data read by the assistant leave the instance. The prompts and the tool calling are tuned on `gemma4:26b`: another model must be checked with the benchmarks before use.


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

The `.env` is read only outside Odoo, by the tests (`conftest.py`) and the scripts (`scripts/project_env.py`). It holds **secrets, service addresses, and paths that vary by machine or deployment** (for example, the database the scripts read: `ODOO_DB`, with `PGHOST`, `PGUSER` and `PGPASSWORD`). Application behavior, model choices, thresholds, and limits remain constants in `engine/config/settings.py`.

**Inference server (Ollama / vLLM)**: there is no implicit server. In Odoo, set its address in *MIRO AI > Settings > Inference server* (an empty address makes the assistant refuse to start the LLM client). Scripts and benchmarks run outside Odoo read it from `.env`:
```dotenv
OLLAMA_HOST=http://<aws-instance-address>:11434
```

### Step 4 : Install the Python dependencies

Odoo and the addon share one virtual environment. The addon lists only what Odoo does not provide: the packages Odoo already pins (Pillow, requests, urllib3, psycopg2...) keep the versions Odoo is tested with.

```bash
cd ~/odoo-17.0
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt -r ~/odoo-ia-prototype/odoo_addons/miro_ai/requirements.txt
pip check
```

An existing virtual environment that holds the newer versions the addon used to pin goes back to those of Odoo with the same `pip install` command.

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

The document passages and their vectors are stored in the Odoo database with the pgvector extension. Debian 12 and Ubuntu 22.04 do not ship it: install it from the official PostgreSQL repository (the package is `postgresql-<version>-pgvector`, here for PostgreSQL 15), then hold the generic `postgresql` package so that an upgrade does not add a newer PostgreSQL server:

```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
sudo apt install postgresql-15-pgvector
sudo apt-mark manual postgresql-15 postgresql-client-15
sudo apt-mark hold postgresql
```

The module enables the extension when it is installed. If the Odoo database role is not a superuser, a superuser runs `CREATE EXTENSION vector;` in the database first. A hosted PostgreSQL must offer the extension `vector`.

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
limit_time_real_cron = 600
```

*(Replace `<path-to-this-repository>` with the absolute path where you cloned this repository.)*

- The questions are answered by the scheduled action *MIRO AI: answer the questions*, in a cron worker, never in an HTTP worker (an answer takes 30 to 180 s, and an HTTP worker is stopped after `limit_time_real`, 120 s by default, while serving every other user): each question is recorded, wakes that action, and the browser polls the answer from the database. Keep `max_cron_threads` at 1 or more (default 2, never 0: no question would be answered). The action holds one cron thread for the duration of an answer, so with the default of 2 the other scheduled actions keep the second thread; with 1 they wait. One copy of the action answers one question at a time; to answer several at once, duplicate the action and raise `max_cron_threads` by as many, so the other scheduled actions (Drive synchronization, mail queue) keep a thread.
- A question is marked running before it is answered: if its cron worker is stopped, that question is reported as too slow, by the next run of the action or by the poll of its user, and never answered twice.
- The inference server, the answer model endpoint and its API key decide where the questions and the data read for them are sent: only the Odoo administrators (*Settings* group) see and change them; a *MIRO AI Administrator* edits the other settings.
- The document index is in the Odoo database: every worker reads the same one, with `workers = 0` or more.
- Every long step of the addon ends on its own before the time limits of Odoo (see *Time limits* in *Production Environment*): `limit_time_real_cron` is not required. Raising it (300 to 600) only lets a slow answer use the whole *Maximum response time* of the settings.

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


### Step 9 : Synchronize the documents into the document index

The documents live in the approved Google Drive folders (subfolders included; PDF, markdown, text and docx files, Google Docs are exported to docx). The scheduled action *MIRO AI: synchronize the Google Drive documents* synchronizes them every 5 minutes: new and changed files are added, and the chunks of files that left the approved folders are removed. In *MIRO AI > Settings*, enter the folder IDs and check *Readable by all assistant users*; also enter the absolute path of the read-only credentials file (it stays on the server; its content is never stored in the database). Without them the documentation mode has no source. See [Google Drive Corpus](#google-drive-corpus).

### Installing on an existing Odoo instance

Steps 0 to 2 and 5 to 8 are for a new machine. On an instance that already runs Odoo 17, skip `-i base` and the PostgreSQL creation, and:
1. Take a backup of the database (`pg_dump`). The first installation creates tables, the extension `vector`, the groups, the record rules and two scheduled actions.
2. Put the `odoo_addons` folder of this repository in `addons_path` (Step 6), install the Python packages and system programs (Step 4) and pgvector (Step 5).
3. Keep `max_cron_threads` at 1 or more (Step 6); `limit_time_real_cron` is optional. Then restart Odoo.
4. Install the module: `python odoo-bin -c odoo.conf -d <database> -i miro_ai --stop-after-init`, or *Apps > Update Apps List > MIRO AI Assistant > Install*.
5. Fill *MIRO AI > Settings* (inference server, answer model, Drive folders and credentials file) and make sure the Odoo user can write in `$XDG_DATA_HOME/miro_ai`.

The scripts of `migrations/` run only when an already installed version is updated (`-u miro_ai`), never on a first installation. Before such an update, replay it on a copy of the database.

---

## Production Environment

Inside Odoo the addon reads no `.env` file: what varies per deployment is entered in *MIRO AI > Settings* (inference server address, answer model, Drive folder IDs and approval, path of the Google credentials file, reasoning trace); `LLM_API_KEY` and `GOOGLE_APPLICATION_CREDENTIALS` can come from the environment of the Odoo service when the settings leave them empty.

Keep the Google credentials file outside the repository and the addon. Only root and the Odoo user should read it.

The reasoning trace is off by default: when an administrator turns it on, it writes question previews, tool arguments and excerpts of the data read, one file per day in `reasoning_trace/`, and the daily cleanup deletes the files older than the *Log retention*, like the history.

The document passages are in the Odoo database (model `miro.ai.document.chunk`), so they are in its backups. The addon never writes inside its own folder: the ingestion log, the reasoning trace and the pages of a scanned PDF whose OCR spans several passes (`ocr_cache/`, deleted once the file is read, else after the *Log retention*) go to `$XDG_DATA_HOME/miro_ai` (`~/.local/share/miro_ai`), which the Odoo user must be able to write.

### Deployment

An answer takes 30 to 180 s and the Drive synchronization can run for minutes: the AI work never runs in the processes that serve the users.

- **Multiprocess mode in production** (`workers = 2` or more, behind a reverse proxy). In threaded mode (`workers = 0`, the development mode), Odoo restarts the whole server, cutting off every user, as soon as any request or scheduled action exceeds its time limit, whatever module it comes from; in multiprocess mode only the worker at fault is replaced.
- **An Odoo instance for the background work**, on the same database, when the users must never feel it: a second `odoo-bin` without public HTTP access, which runs the scheduled actions (`max_cron_threads` of 1 or more, `limit_time_real_cron` of 600 or more), while the instances that serve the users run with `max_cron_threads = 0` and a short `limit_time_real`.
- `max_cron_threads` bounds the questions answered at once: one copy of *MIRO AI: answer the questions* answers one question at a time (Step 6).
- In development, `workers = 0` is enough: a restart only cuts off the developer. `workers = 2` reproduces production; without a proxy, the real-time features of Odoo (chat, notifications) stop working, MIRO AI does not use them.

### Time limits

Past `limit_time_real` (an HTTP request) or `limit_time_real_cron` (a cron pass, else `limit_time_real`; 120 s by default), Odoo stops the work: whole server restarted in threaded mode, worker killed in multiprocess mode. The addon reads these limits and ends each long step before them, with any configuration (`engine/core/deadline.py`, `time_limit.py`):

| Step | Ends before | When the time is spent |
|---|---|---|
| Answer to a question | The *Maximum response time* of the settings, and 80 % of the limit of the cron pass | Each model call and embedding request waits at most its share of the time left; the question is reported as too slow |
| Drive synchronization | No new document or batch of 32 passages after 50 % of the limit; every call and OCR page ends before 85 % | The passages written are kept, the next pass starts at once and goes on from there |
| OCR of a scanned PDF | One page at a time, 60 s at most per page | The pages read are kept in `ocr_cache/` and the next pass resumes from the next page |
| File attached to a question | 60 % of the limit of the HTTP request | The user is asked to send the useful pages only |

The one step that no deadline bounds is the reading of a document without OCR (native PDF, DOCX): it takes seconds.

---

## Running the Project

```bash
cd ~/odoo-17.0
source .venv/bin/activate
python odoo-bin -c odoo.conf
```

Odoo is available at **http://localhost:8069**. Besides PostgreSQL and the inference server, there is no other service to start.

### Using the Odoo Interface

1. Open **http://localhost:8069** in your browser.
2. Click the **MIRO AI** button (purple badge) in the top-right navbar (Systray).
3. The AI assistant drawer opens; choose the source: the Odoo data or the documents. Questions run in the company active in the web client.
4. Ask your questions in natural language. One question is answered at a time; while it is, you can open another conversation or start a new one: the answer is stored with its own conversation, and the waiting indicator shows again when you come back to it.
5. In both modes, the paperclip attaches a PDF, DOCX, TXT or MD file (or a PNG, JPG or WEBP image; 5 MB at most, 3 per conversation, first 12 000 characters read; the first 5 pages of a scanned PDF are read by OCR and images are sent as they are to the vision model) to the current conversation only: it leaves with the next message (shown above it) and stays available for the follow-up questions; it is not indexed, only its user can read it, and it is deleted with the conversation after the *Log retention*. The user's files are shown to the model apart from the knowledge base and the Odoo data, and are never presented as company rules.

---

## Running Tests

`pytest`, the scripts and the benchmarks run in a virtual environment of their own, at the root of this repository: the evaluation tools (ragas and its dependencies) need newer versions of Pillow, requests, urllib3, idna and Jinja2 than Odoo 17 pins, and they must not replace those of the Odoo environment.

```bash
cd ~/odoo-ia-prototype
python3 -m venv .venv
source .venv/bin/activate
pip install -r odoo_addons/miro_ai/requirements.txt -r requirements-test.txt
pytest tests -m "not integration"
```

`pytest` runs the engine and the addon with a stubbed Odoo. The tests of the addon inside a real Odoo (access rules, answer cron and its languages, ORM connector, passage store on pgvector, HTTP routes) run in the Odoo environment, on a disposable database; `--logfile=` prints the result in the terminal when `odoo.conf` sets a log file:

```bash
cd ~/odoo-17.0
python odoo-bin -c odoo.conf -d miro_ai_test -i miro_ai --test-enable --test-tags /miro_ai --stop-after-init --http-port 8099 --logfile=
```

The ERP benchmark (`scripts/run_erp_benchmark.py --model ...`) reads Odoo in process: it runs with the Python of the Odoo environment (plus `python-dotenv`), from the Odoo folder so that the relative paths of `odoo.conf` resolve. `--validate`, `--oracle-only` and `--report` do not need it.

```bash
cd ~/odoo-17.0
export ODOO_RC="$PWD/odoo.conf" PYTHONPATH="$PWD"
python ~/odoo-ia-prototype/scripts/run_erp_benchmark.py --bank <bank.jsonl> --login <login> --model <model> --output <results.jsonl>
```

### Load test

`scripts/load_test_miro_ai.py` is a [Locust](https://locust.io) scenario: sign in, ask, poll until the answer. The `ANSWER` lines of the report are the end-to-end times and the failures (full queue, expired or failed question). Run it against a pre-production copy, from an environment of its own, with one test account per virtual user. Only an answer with `status: success` counts as answered: `/miro_ai/ask_result` returns `status: error` for a refused, expired or failed question, including when the language model is unreachable. Replace the sample questions with those of your users (`LOAD_TEST_QUESTIONS`).

```bash
pip install locust
export ODOO_DB=<database> LOAD_TEST_ACCOUNTS=<accounts.csv>
locust -f scripts/load_test_miro_ai.py --host <odoo url> --headless -u 3 -r 1 -t 15m --csv captures/load_3_users
```

---

## Repository Structure

```text
odoo-ia-prototype/
├── evaluation/                     # Model comparison and benchmarking
│   ├── settings.py                 #   Settings read by benchmarks and scripts only
│   └── data/                       #   Question banks (JSON)
├── odoo_addons/miro_ai/            # Odoo 17 module
│   ├── __manifest__.py             #   Module manifest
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
│   │   │   ├── deadline.py                 #   Deadline of a job: bounds every model call, embedding and OCR page
│   │   │   ├── evidence.py                 #   Observation evidence collection
│   │   │   ├── llm.py                      #   LLM client factory
│   │   │   ├── messages.py                 #   Fixed texts translated by Odoo, language of the answer
│   │   │   ├── markdown_format.py          #   Text format of the answers
│   │   │   ├── text.py                     #   Case- and accent-free comparison form
│   │   │   ├── schemas.py                  #   Core data schemas
│   │   │   └── state.py                    #   Graph state definition
│   │   ├── document_rag/                   # Documentary RAG pipeline
│   │   │   ├── attachments/                #   Files attached to a conversation (upload, reading, OCR, images)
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
│   │   │   ├── vectorstore/                #   Passage store
│   │   │   │   ├── chunk_store.py          #     Passages in PostgreSQL: pgvector and full-text search
│   │   │   │   └── embedding_functions.py  #     Ollama embedding wrapper
│   │   │   ├── retrieval/                  #   Search and ranking
│   │   │   │   ├── search.py               #     Hybrid search and its completion
│   │   │   │   ├── search_contiguous.py    #     Contiguous chunk expansion
│   │   │   │   ├── search_ranking.py       #     Result ranking (RRF)
│   │   │   │   └── lexical.py              #     Terms of the full-text search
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
│   │       │   ├── langchain_tools.py      #     LangChain tool wrappers
│   │       │   └── verify_link.py          #     "Check in Odoo" link built from the data read
│   │       └── agent/                      #   ERP agent
│   │           ├── orm_agent_node.py       #     LangGraph ORM agent node
│   │           ├── orm_agent_helpers.py    #     Agent utilities (plan, synthesis)
│   │           └── prompts.py              #     ERP system prompts
│   ├── controllers/                #   HTTP routes: ask, poll, attach, history
│   ├── models/                     #   Odoo models (history and answer cron, settings, attachments, passages, Drive sync)
│   ├── time_limit.py               #   Time limits of Odoo (HTTP request, cron pass) read to end each long step before them
│   ├── data/                       #   Scheduled actions (answers, Drive synchronization)
│   ├── migrations/                 #   Upgrade scripts
│   ├── views/                      #   XML views and menus
│   ├── security/                   #   Access rules (CSV + record rules)
│   ├── static/src/                 #   Frontend (JS, CSS, XML templates)
│   ├── tests/                      #   Tests run inside Odoo (access, answer cron, connector, passages, routes)
│   └── i18n/                       #   Translations (miro_ai.pot, fr.po)
├── scripts/                        # Evaluation and utility scripts (project_env.py: engine path and .env)
├── tests/                          # Tests of the engine and the addon outside Odoo (pytest)
│   ├── core/                       #   Graph, verification, LLM, languages, traces
│   ├── config/                     #   Settings
│   ├── document_rag/               #   Documentary RAG
│   ├── erp_data/                   #   ERP agent, connector, runtime
│   ├── evaluation/                 #   Benchmark and evaluation tooling
│   ├── miro_ai/                    #   Odoo addon
│   └── architecture/               #   Import layer rules
├── todo/                           # Project documentation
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

`engine/config/` reads from the environment (the shell or the Odoo service, plus `.env` for the tests and scripts) only what varies per machine or deployment: secrets, addresses of the LLM server and the Odoo instance, and locations of the Odoo installation (each with a portable default), listed below. Application behavior, model choices, thresholds, limits, and other stable settings are constants in `engine/config/settings.py` or `engine/config/google_drive.py`; paths to external installations may be configured per machine.

| Variable | Required | Default | Description |
|---|---|---|---|
| `OLLAMA_HOST` | Outside Odoo only | none | Ollama server address for scripts and benchmarks; inside Odoo the address comes from *MIRO AI > Settings* |
| `LLM_API_KEY` | No | `ollama` | Fallback of the *Answer model API key* setting, and the key of scripts run outside Odoo; Ollama ignores it |
| `ODOO_SOURCE_PATH` | No | the installed `odoo` package | Odoo source checkout (set only outside Odoo); the answer verifier reads the native ORM method names from `odoo/models.py` |
| `ODOO_URL` | Benchmarks and manual checks only | `http://localhost:8069` | Address of the instance they target |
| `ODOO_DB` | Benchmarks and scripts only | none | Database they target; a user request always uses its own database |
| `ODOO_BENCH_PASSWORD` | Benchmarks and manual checks only | none | Password of the Odoo user the model benchmark and `scripts/manual_check_odoo_assistant.py` sign in as |
| `PGHOST`, `PGUSER`, `PGPASSWORD` | Scripts and benchmarks only | libpq defaults | Connection to the database `ODOO_DB` that holds the document passages, outside Odoo |
| `REASONING_TRACE_ENABLED` | No | `false` | Reasoning trace of the scripts run outside Odoo; inside Odoo the switch is in *MIRO AI > Settings* |
| `GOOGLE_APPLICATION_CREDENTIALS` | No | none | Fallback of the *Google credentials file* setting: read by the Google client library when that setting is empty |

---

## Troubleshooting

| Problem | Cause | Solution |
|---|---|---|
| The assistant is temporarily unavailable | The inference server is not running or reachable | Start it or check the address in *MIRO AI > Settings*; the Odoo log has the cause |
| The module cannot be installed (missing dependency) | A Python package, `tesseract` or `pdftoppm` is missing | Follow Step 4 |
| Installing or updating the module fails on the extension `vector` | pgvector is missing on the PostgreSQL server, or the Odoo role may not create it | Install pgvector (Step 5), then run `CREATE EXTENSION vector;` in the database as a superuser |
| MIRO AI button not visible in Odoo | Module not loaded or browser cache | Run `python odoo-bin -c odoo.conf -d odoo-dev -u miro_ai --stop-after-init` and refresh with Ctrl+F5 |
| A document added to Google Drive is not found | The next synchronization has not run yet or the Drive settings or credentials are missing | Wait, or run the scheduled action manually, and check the Odoo log |
| Odoo restarts (*virtual real time limit* in the log) | A request or scheduled action exceeded its time limit in threaded mode; the steps of MIRO AI end before it (*Time limits*) | Find the job in the stack dumped by Odoo; in production, run in multiprocess mode (*Deployment*) |
| A question ends as too slow sooner than the *Maximum response time* | The time limit of the cron pass came first | Raise `limit_time_real_cron` (300 to 600) |
| Every question ends as too slow | No cron worker answers them (`max_cron_threads = 0`, the action is archived) or the queue is long | Check *MIRO AI: answer the questions* in the scheduled actions and `max_cron_threads` (Step 6) |

---

## Google Drive Corpus

For initial setup, see [Step 9](#step-9--synchronize-the-documents-into-the-document-index).

### Authentication

Enable the Google Drive API in your Google Cloud project. Use Application Default Credentials (ADC), preferably a dedicated service account with **reader access only** to the approved folders. Share those folders with the service account. On AWS, use supported workload identity federation or a credential file provisioned outside the repository (or in the git-ignored `secrets/` folder at the repository root). Authorized-user ADC is also supported; there is no interactive OAuth setup.

Never commit credential JSON, index it as a document, or paste keys into chat.

### Synchronization behavior

Each cycle uses a **full paginated folder inventory**, not Drive Changes or a persistent cursor. File revisions avoid unnecessary downloads. Inventory limits or incomplete listings abort before removal. Timeouts, generic 403/quota errors and other ambiguous failures do not imply deletion.

After a complete inventory, the passages of files absent from the selected corpus, unsupported files, or files explicitly marked non-downloadable are deleted. Ingestion of current readable files reuses the original loaders; the new passages of a document and the deletion of its old ones are written together or not at all, and each indexed document is committed, so a long first indexing keeps its progress. A change of embedding model or chunking re-indexes every document.

If a configured root folder returns 404, the entire Drive corpus is purged. Generic 403 errors pause synchronization without purging. A download error occurring after inventory does not revoke an existing indexed copy.

Vector and full-text search read the same table in the same transaction: a deleted passage is never returned.

This is periodic shared-corpus reconciliation, not instantaneous revocation or an end-user permission check. Already generated answers and requests in flight are not erased by chunk removal. Do not use a private/dynamically restricted corpus with this shared-reader model.

### Manual synchronization

In developer mode, open *Settings > Technical > Scheduled Actions*, then *Run Manually* on *MIRO AI: synchronize the Google Drive documents*. Odoo never runs a scheduled action twice at the same time.

### Supported formats

PDF, TXT, Markdown and DOCX reuse existing loaders. Google Docs export as DOCX. Other Google-native types and shortcuts are skipped. Subfolders and shared-drive listing flags are supported. Downloads are bounded and temporary. Redirects are refused to avoid forwarding bearer tokens. Sources retain stable Drive file URLs.

### Safety notes

- One approved shared Drive corpus per Odoo database, readable by every assistant user; no mapping between Google accounts and Odoo users is required.
- Use separate Odoo databases for distinct audiences or tenants. Changing the folder set authorizes reconciliation against the new set, including removal of old out-of-scope passages.
- Request timeout, size limits, file-count limits and sync interval are constants of `engine/config/google_drive.py`.
