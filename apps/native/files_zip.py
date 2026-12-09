"""Files-facing ZIP API backed by the shared archive engine (Linux).

Source identities are the six-field ``entry_identity`` stamps from a Files
snapshot's mutationIdentities; destination identities contain three fields.
No identity is recaptured here: a stale selection must fail, not be refreshed.
Creation/extraction return True on confirmed publication, False on a published
result with a sync/cleanup warning. Progress is logical bytes, not completion.

Archive parsing, limits, CRC checks and exclusive publication belong to
archive_zip/archive_catalog. Keep those policies in one place. As with that
engine, use stable sources and a trusted destination directory.
"""
import zipfile

from . import archive_catalog, archive_zip
from .archive_catalog import capture, output_name
from .archive_fs import CopyCancelled as _ArchiveCancelled
from .archive_zip import MAX_ARCHIVE, MAX_BYTES, MAX_CENTRAL
from .files_copy import CopyCancelled
from .files_mutations import directory_identity, entry_identity

# Compatibility names from the original Files extraction API.
Cancelled = CopyCancelled
identity = entry_identity
directory_id = directory_identity

__all__ = [
    'create_zip', 'extract_zip', 'inspect_zip', 'verify_zip', 'capture', 'output_name',
    'CopyCancelled', 'Cancelled', 'entry_identity', 'directory_identity',
    'identity', 'directory_id', 'MAX_ARCHIVE', 'MAX_BYTES', 'MAX_CENTRAL',
]


def _files_call(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except _ArchiveCancelled as error:
        # The archive app keeps its own cancellation type. Files callers must
        # continue to catch the same type as other Files transfer operations.
        raise CopyCancelled(str(error)) from error


def create_zip(source, expected, destination, destination_id, name, cancel,
               progress=None, *, compression=zipfile.ZIP_DEFLATED):
    """Create one new ZIP, preserving the existing Files calling convention."""
    return _files_call(archive_zip.create_zip, source, expected, destination,
                       destination_id, name, cancel, progress, compression=compression)


def extract_zip(source, expected, destination, destination_id, name, cancel, progress=None):
    """Extract into one new folder; never merge into an existing target."""
    return _files_call(archive_zip.extract_zip, source, expected, destination,
                       destination_id, name, cancel, progress)


def inspect_zip(path, expected, cancel):
    """Return the validated catalog (rows/totals), without checking member CRCs."""
    return _files_call(archive_catalog.inspect_zip, path, expected, cancel)


def verify_zip(path, expected, cancel, progress=None):
    """CRC-check every member without extraction; return the entry count.

    Catalog/verification errors retain archive_catalog's exception contract,
    including zipfile.BadZipFile for a damaged CRC. Cancellation uses Files'
    CopyCancelled, consistently with creation and extraction.
    """
    return _files_call(archive_catalog.verify_zip, path, expected, cancel, progress)
