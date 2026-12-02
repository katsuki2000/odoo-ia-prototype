"""The reasoning trace holds business data: it becomes opt-in, also on existing databases."""


def migrate(cr, version):
    cr.execute("UPDATE miro_ai_settings SET reasoning_trace_enabled = false")
