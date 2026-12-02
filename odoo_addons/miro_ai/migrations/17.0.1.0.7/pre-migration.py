"""The vector store server is replaced by pgvector in the Odoo database: its address is dropped."""


def migrate(cr, version):
    cr.execute("ALTER TABLE miro_ai_settings DROP COLUMN IF EXISTS vector_store_url")
