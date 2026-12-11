"""Time limits of Odoo, so that the long steps of MIRO AI (answers, Drive synchronization, OCR) end before them.

Past `limit_time_real` (an HTTP request) or `limit_time_real_cron` (a cron pass, else `limit_time_real`; 120 s by
default) Odoo restarts the whole server in threaded mode (workers = 0), cutting off every user, or kills the worker in
multiprocess mode. The steps of the addon end on their own before those limits, whatever the configuration.
"""
import threading
import time

from odoo.tools import config as server_config


def _deadline(limit, share):
    if not limit or limit <= 0:
        return None
    # The threaded server counts the limit from the start of the request, or of the whole pass over the scheduled
    # actions; a worker of the multiprocess server has no such mark and is timed from now.
    started = getattr(threading.current_thread(), 'start_time', None) or time.time()
    return started + limit * share


def cron_pass_deadline(share):
    """time.time() at which `share` of the time limit of the current cron pass is spent, None without a limit."""
    limit = server_config['limit_time_real_cron']
    return _deadline(limit if limit and limit > 0 else server_config['limit_time_real'], share)


def request_deadline(share):
    """time.time() at which `share` of the time limit of the current HTTP request is spent, None without a limit."""
    return _deadline(server_config['limit_time_real'], share)
