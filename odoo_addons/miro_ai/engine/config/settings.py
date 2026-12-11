"""Environment and instance configuration.

Inside Odoo nothing reads a .env file: the scripts and the tests outside Odoo load it themselves.
"""

import os
from importlib.util import find_spec
from pathlib import Path

# ---------------------------------------------------------------------------
# LLM inference server
# ---------------------------------------------------------------------------
def require_inference_server(url):
    if not url:
        raise ValueError('No inference server configured: set its address in the MIRO AI settings (OLLAMA_HOST in .env outside Odoo).')
    return url


OLLAMA_HOST = os.getenv('OLLAMA_HOST', '')
_ollama_url = f'{OLLAMA_HOST}/v1' if OLLAMA_HOST else ''
LLM_BASE_URL = _ollama_url
LLM_MODEL = 'gemma4:26b'
LLM_API_KEY = os.getenv('LLM_API_KEY', 'ollama')
# 'none' switches reasoning off on models that support it; None keeps the model default.
RAG_REASONING_EFFORT = 'none'
RAG_ANSWER_TEMPERATURE = 0.2
STANDALONE_QUESTION_MAX_TOKENS = 128
ERP_REASONING_EFFORT = None
LLM_REQUEST_TIMEOUT_SECONDS = 90.0
LLM_MAX_RETRIES = 1
LLM_MIN_CALL_SECONDS = 10.0  # a model call is not started with less time left before the deadline of the job

# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------
EMBEDDING_BASE_URL = _ollama_url
EMBEDDING_MODEL = 'bge-m3:latest'
EMBEDDING_API_KEY = 'ollama'
EMBEDDING_TIMEOUT = 30.0
EMBEDDING_MIN_CALL_SECONDS = 2.0
OCR_PAGE_TIMEOUT_SECONDS = 60.0  # one page that Tesseract cannot read in this time is skipped

# ---------------------------------------------------------------------------
# Data folder: what the addon writes, outside its own folder
# ---------------------------------------------------------------------------
DATA_DIR = Path(os.getenv('XDG_DATA_HOME') or Path.home() / '.local' / 'share') / 'miro_ai'
# One file per day, deleted after the log retention set in the addon (autovacuum).
REASONING_TRACE_DIR = DATA_DIR / 'reasoning_trace'
# Single file written before the daily files; deleted once older than the retention.
LEGACY_REASONING_TRACE_PATH = DATA_DIR / 'reasoning_trace.jsonl'
INGESTION_LOG_PATH = DATA_DIR / 'ingestion.log'
OCR_CACHE_DIR = DATA_DIR / 'ocr_cache'  # pages already read of a scanned PDF whose OCR is spread over several passes

# ---------------------------------------------------------------------------
# RAG / document retrieval
# ---------------------------------------------------------------------------
RAG_CHUNK_SIZE = 512
RAG_CHUNK_OVERLAP = 50
DOCUMENT_MAX_TOKENS = 2048
VECTOR_SIMILARITY_FLOOR = 0.20
RAG_VECTOR_WEIGHT = 0.7
RAG_LEXICAL_WEIGHT = 0.3
RAG_RELEVANCE_THRESHOLD = 0.01
RAG_TOP_K = 10
RAG_LEXICAL_SLOTS = 2
RAG_DOCUMENT_EXPANSION_MIN_CHUNKS = 3
RAG_DOCUMENT_EXPANSION_MAX_CHUNKS = 20

# ---------------------------------------------------------------------------
# Files attached to a conversation and voice dictation
# ---------------------------------------------------------------------------
ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024
ATTACHMENT_MAX_CHARS = 12000
ATTACHMENT_CHUNK_CHARS = 2000
ATTACHMENT_MAX_PER_SESSION = 3
ATTACHMENT_MAX_OCR_PAGES = 5
ATTACHMENT_IMAGE_MAX_SIDE = 1536

# ---------------------------------------------------------------------------
# Odoo connection (secrets and addresses from .env)
# ---------------------------------------------------------------------------
_odoo_package = find_spec('odoo')
ODOO_SOURCE_PATH = os.getenv('ODOO_SOURCE_PATH') or (str(Path(_odoo_package.origin).parent.parent) if _odoo_package else '')
ODOO_URL = os.getenv('ODOO_URL') or 'http://localhost:8069'
ODOO_DB = os.getenv('ODOO_DB', '')
ODOO_ALLOWED_MODELS = frozenset()
# Odoo's store of technical secrets (session signing key, API keys) never reaches the language model.
ODOO_DENIED_MODELS = frozenset({'ir.config_parameter'})

# ---------------------------------------------------------------------------
# ORM agent
# ---------------------------------------------------------------------------
ORM_RUNTIME_MAX_ROWS = 200
ORM_OBSERVATION_MAX_CHARS = 16000
ORM_FIELDS_INDEX_MAX_CHARS = 16000
ORM_SYNTHESIS_MAX_TOKENS = 1024
REACT_RECURSION_LIMIT = 10
ORM_MAX_QUERY_REFUSALS = 2
ORM_MAX_EMPTY_REPLIES = 3  # consecutive empty replies before the loop gives up and synthesizes
ORM_EMPTY_REPLY_RETRY_TEMPERATURE = 0.5  # at 0.0 a retry after an empty reply repeats the same empty reply
ORM_NAME_SEARCH_LIMIT = 20
ORM_CONFIDENCE_WITH_DATA = 0.9
ORM_CONFIDENCE_WITHOUT_DATA = 0.5
ANSWER_VERIFIER_MODE = 'enforce'

# ---------------------------------------------------------------------------
# Background questions (answered by the cron "MIRO AI: answer the questions")
# ---------------------------------------------------------------------------
ASK_JOB_MAX_PENDING = 20

# ---------------------------------------------------------------------------
# Session and display
# ---------------------------------------------------------------------------
QUESTION_PREVIEW_CHARS = 80
OBSERVATION_PREVIEW_CHARS = 300
# Diagnostic files of the agent's reasoning hops (question preview, tool arguments, result excerpts): they hold
# business data, so they are off unless enabled.
REASONING_TRACE_ENABLED = os.getenv('REASONING_TRACE_ENABLED', 'false').lower() == 'true'
CHAT_HISTORY_MAX_MESSAGES = 10
