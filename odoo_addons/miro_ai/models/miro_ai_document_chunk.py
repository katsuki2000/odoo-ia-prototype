"""Passages of the indexed documents, searched by pgvector and the PostgreSQL full-text search."""
import psycopg2

from odoo import _, fields, models
from odoo.exceptions import UserError


class MiroAiDocumentChunk(models.Model):
    _name = 'miro.ai.document.chunk'
    _description = 'MIRO AI - Document passage'
    _order = 'source, chunk_index, id'

    name = fields.Char(string='Key', required=True, readonly=True, index=True)
    source = fields.Char(required=True, readonly=True, index=True)
    title = fields.Char(readonly=True)
    chunk_index = fields.Integer(string='Position', readonly=True)
    text = fields.Text(readonly=True)
    search_text = fields.Text(string='Search terms', readonly=True)
    metadata = fields.Json(readonly=True)
    embedding_model = fields.Char(readonly=True, index=True)

    _sql_constraints = [
        ('name_unique', 'UNIQUE(name)', 'A passage key is unique.'),
    ]

    def init(self):
        cr = self.env.cr
        cr.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        if not cr.fetchone():
            try:
                with cr.savepoint():
                    cr.execute("CREATE EXTENSION vector")
            except psycopg2.Error as error:
                raise UserError(_(
                    "MIRO AI needs the PostgreSQL extension pgvector. Install it on the database server, then run "
                    "CREATE EXTENSION vector; in this database as a superuser. Error: %(error)s",
                    error=error.pgerror or error,
                )) from error
        cr.execute("""
            ALTER TABLE miro_ai_document_chunk
                ADD COLUMN IF NOT EXISTS embedding vector,
                ADD COLUMN IF NOT EXISTS search_vector tsvector
                    GENERATED ALWAYS AS (to_tsvector('simple', coalesce(search_text, ''))) STORED
        """)
        cr.execute("""
            CREATE INDEX IF NOT EXISTS miro_ai_document_chunk_search_vector_index
                ON miro_ai_document_chunk USING GIN (search_vector)
        """)
