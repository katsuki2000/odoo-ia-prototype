"""Setup of the scripts run outside Odoo: the engine of the addon importable and the .env of the repository loaded."""
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def setup() -> Path:
    """Return the project root once the engine is importable and the .env loaded."""
    for path in (str(PROJECT_ROOT / 'odoo_addons' / 'miro_ai'), str(PROJECT_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)
    load_dotenv(PROJECT_ROOT / '.env')
    return PROJECT_ROOT
