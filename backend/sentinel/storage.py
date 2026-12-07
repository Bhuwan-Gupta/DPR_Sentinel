from hashlib import file_digest, sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pymupdf

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_REVISION_PDF_BYTES = 384 * 1024 * 1024
MAX_PAGES = 300
SOURCE_DIR = Path(os.environ.get("SENTINEL_SOURCE_DIR", "/var/lib/sentinel/sources"))


class InvalidPDF(ValueError):
    pass


def source_path(digest):
    return SOURCE_DIR / digest


def verified_source(digest):
    path = source_path(digest)
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != digest:
            raise OSError("Source hash mismatch")
    return path


def inspect_pdf(path, source_pages=None):
    try:
        with pymupdf.open(path, filetype="pdf") as pdf:
            if (not pdf.is_pdf or pdf.needs_pass or (pdf.metadata or {}).get("encryption")
                    or not 1 <= pdf.page_count <= MAX_PAGES):
                raise InvalidPDF("Use an unencrypted PDF with 1 to 300 pages")
            if source_pages and max(source_pages) > pdf.page_count:
                raise InvalidPDF("A selected page exceeds the original PDF page count")
            pages = (pdf[number - 1] for number in source_pages) if source_pages else pdf
            return [((page.get_label() or str(page.number + 1)).replace("\x00", "\ufffd"), page.rotation)
                    for page in pages]
    except InvalidPDF:
        raise
    except (RuntimeError, ValueError) as error:
        raise InvalidPDF("The upload could not be opened as a PDF") from error


def store_pdf(stream, max_bytes=MAX_PDF_BYTES, source_pages=None):
    digest = sha256()
    size = 0
    staged = NamedTemporaryFile(dir=SOURCE_DIR, delete=False)
    temporary_path = Path(staged.name)
    try:
        with staged:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise InvalidPDF(f"PDF is larger than {max_bytes // (1024 * 1024)} MiB")
                digest.update(chunk)
                staged.write(chunk)
            staged.flush()
            os.fsync(staged.fileno())
        checksum = digest.hexdigest()
        inventory = inspect_pdf(temporary_path, source_pages)
        if os.name == "posix":
            temporary_path.chmod(0o400)
        try:
            os.link(temporary_path, source_path(checksum))
        except FileExistsError:
            verified_source(checksum)
        if os.name == "posix":
            # The database can commit the source record only after the digest name is durable.
            directory_fd = os.open(SOURCE_DIR, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        return checksum, size, inventory
    finally:
        temporary_path.unlink(missing_ok=True)


def manifest_entries(documents):
    entries = []
    for doc in documents:
        entry = {key: doc[key] for key in ("source_sha256", "filename", "role")}
        if doc["source_pages"] is not None:
            entry["source_pages"] = doc["source_pages"]
        entries.append(entry)
    return entries
