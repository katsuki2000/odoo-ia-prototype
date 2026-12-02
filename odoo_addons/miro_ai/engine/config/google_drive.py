"""Google Drive corpus: the folders and the approval come from the addon settings, the limits are constants."""

from dataclasses import dataclass

DEFAULT_TIMEOUT = 30
DEFAULT_MAX_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_FILES = 10000


@dataclass(frozen=True)
class GoogleDriveSettings:
    folder_ids: tuple[str, ...] = ()
    approved_for_rag: bool = False
    credentials_file: str = ''
    timeout: float = DEFAULT_TIMEOUT
    max_bytes: int = DEFAULT_MAX_BYTES
    max_files: int = DEFAULT_MAX_FILES

    @classmethod
    def from_text(cls, folder_ids, approved_for_rag, credentials_file=''):
        """Build the settings from a comma-separated list of folder IDs."""
        stripped = (value.strip() for value in (folder_ids or '').split(','))
        return cls(folder_ids=tuple(dict.fromkeys(filter(None, stripped))), approved_for_rag=bool(approved_for_rag),
                   credentials_file=(credentials_file or '').strip())
