"""Reconciliation and refresh of the approved Drive corpus in the passage store."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from ...config.google_drive import DEFAULT_MAX_FILES
from ...config.settings import EMBEDDING_MODEL, RAG_CHUNK_OVERLAP, RAG_CHUNK_SIZE
from .document_loader import load_document
from .google_drive import GoogleDriveClient, document_suffix, validate_drive_id


class DriveScopeUnavailable(Exception):
    pass


def _source_url(file_id):
    return f'https://drive.google.com/file/d/{file_id}/view'


def verify_folders(client, folder_ids):
    for folder_id in folder_ids:
        validate_drive_id(folder_id)
        try:
            with client._request('/' + folder_id, {'fields': 'id,mimeType', 'supportsAllDrives': 'true'}) as response:
                record = json.load(response)
        except HTTPError as error:
            if error.code == 404:
                raise DriveScopeUnavailable('Configured folder is missing or inaccessible.') from error
            raise
        if record.get('mimeType') != 'application/vnd.google-apps.folder':
            raise ValueError('Configured Drive identifier is not a folder.')


def drive_inventory(store):
    chunks = store.drive_chunks()
    if any(not chunk['metadata'].get('drive_file_id') for chunk in chunks):
        raise ValueError('Drive index inventory is incomplete.')
    return [(chunk['id'], chunk['metadata']) for chunk in chunks]


def _refresh_document(client, record, store, loader, chunk_size, chunk_overlap, profile):
    """Index one readable document; return (status, chunks_added, chunks_deleted)."""
    file_id = validate_drive_id(record['id'])
    source = _source_url(file_id)
    revision = str(record.get('version') or record.get('modifiedTime') or '')
    existing = store.by_source(source)
    if revision and existing and all(
        chunk['metadata'].get('drive_revision') == revision and chunk['metadata'].get('drive_profile') == profile
        for chunk in existing
    ):
        return 'skipped', 0, 0
    with TemporaryDirectory(prefix='miro-drive-') as temporary:
        path = Path(temporary) / ('document' + document_suffix(record))
        client.download(record, path)
        chunks, metadatas = loader(path, chunk_size, chunk_overlap, Path(temporary))
    if not chunks or len(chunks) != len(metadatas):
        raise ValueError('Document parsing did not return valid chunks and metadata.')
    new_ids = []
    for index, (text, metadata) in enumerate(zip(chunks, metadatas)):
        metadata.update(source=source, title=record.get('name', ''), drive_file_id=file_id,
                        drive_revision=revision, drive_profile=profile, origin='google_drive')
        new_ids.append('drive_' + hashlib.sha256(f'{source}\0{revision}\0{profile}\0{index}\0{text}'.encode()).hexdigest())
    old_ids = {chunk['id'] for chunk in existing}
    pending = [index for index, chunk_id in enumerate(new_ids) if chunk_id not in old_ids]
    with store.atomic():
        store.add([new_ids[index] for index in pending], [chunks[index] for index in pending],
                  [metadatas[index] for index in pending])
        chunks_deleted = store.delete(list(old_ids - set(new_ids)))
    return ('updated' if old_ids else 'added'), len(pending), chunks_deleted


def refresh_documents(client, records, store, loader=None, chunk_size=RAG_CHUNK_SIZE, chunk_overlap=RAG_CHUNK_OVERLAP,
                      checkpoint=None):
    """Index new and changed readable documents; a failed document keeps its previous chunks.

    checkpoint is called after each indexed document, so that a long first indexing keeps its progress.
    """
    if loader is None:
        loader = load_document
    result = {'added': [], 'updated': [], 'skipped': [], 'failed': {}, 'chunks_added': 0, 'chunks_deleted': 0}
    profile = f'google-drive-v4:{EMBEDDING_MODEL}:{chunk_size}:{chunk_overlap}'
    for record in records:
        source = _source_url(validate_drive_id(record['id']))
        try:
            status, chunks_added, chunks_deleted = _refresh_document(
                client, record, store, loader, chunk_size, chunk_overlap, profile)
        except Exception as error:
            result['failed'][source] = type(error).__name__
            continue
        result[status].append(source)
        result['chunks_added'] += chunks_added
        result['chunks_deleted'] += chunks_deleted
        if checkpoint and status != 'skipped':
            checkpoint()
    return result


def synchronize_google_drive(client, folder_ids, store, loader=None, chunk_size=RAG_CHUNK_SIZE,
                             chunk_overlap=RAG_CHUNK_OVERLAP, max_files=DEFAULT_MAX_FILES, checkpoint=None):
    if not folder_ids:
        raise ValueError('Configure at least one approved Drive folder.')
    if chunk_size <= 0 or not 0 <= chunk_overlap < chunk_size or max_files <= 0:
        raise ValueError('Invalid Drive synchronization settings.')
    try:
        verify_folders(client, folder_ids)
    except DriveScopeUnavailable:
        deleted = store.delete([chunk_id for chunk_id, _metadata in drive_inventory(store)])
        return {'status': 'blocked', 'reason': 'configured_folder_unavailable', 'chunks_deleted': deleted, 'failed': {}}
    readable = [record for record in client.list_documents(folder_ids, max_files=max_files)
                if document_suffix(record) is not None and record.get('capabilities', {}).get('canDownload') is not False]
    readable_ids = {record['id'] for record in readable}
    deleted = store.delete([chunk_id for chunk_id, metadata in drive_inventory(store)
                            if metadata['drive_file_id'] not in readable_ids])
    result = refresh_documents(client, readable, store, loader, chunk_size, chunk_overlap, checkpoint)
    result['chunks_deleted'] += deleted
    result['status'] = 'partial' if result['failed'] else 'complete'
    return result


def configured_synchronizer(settings, store, checkpoint=None):
    """Return the function that runs one synchronization of the approved Drive folders."""
    client = GoogleDriveClient(timeout=settings.timeout, max_bytes=settings.max_bytes,
                               credentials_file=settings.credentials_file)

    def synchronize():
        return synchronize_google_drive(client, settings.folder_ids, store, max_files=settings.max_files,
                                        checkpoint=checkpoint)
    return synchronize
