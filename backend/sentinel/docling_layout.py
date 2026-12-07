"""Offline layout enhancement. The worker independently checks proposed text against PDF geometry."""
from functools import lru_cache
from importlib.metadata import version
from io import BytesIO
import os
import multiprocessing
import atexit
from pathlib import Path

MODELS = os.environ.get("SENTINEL_DOCLING_MODELS")
TIMEOUT = max(1, int(os.environ.get("SENTINEL_LAYOUT_TIMEOUT", "120")))
RETRIES = max(0, min(2, int(os.environ.get("SENTINEL_LAYOUT_RETRIES", "0"))))
VERSION = (
    f"+docling-{version('docling-slim')}-{Path(MODELS + '.sha256').read_text().strip()}"
    if MODELS else ""
)


@lru_cache(maxsize=1)
def converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        artifacts_path=Path(MODELS),
        do_ocr=False,
        do_table_structure=True,
        enable_remote_services=False,
        allow_external_plugins=False,
        document_timeout=TIMEOUT,
    )
    options.accelerator_options.num_threads = 2
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


def _serve(channel):
    from docling.datamodel.base_models import InputFormat

    converter().initialize_pipeline(InputFormat.PDF)
    channel.send(True)
    while True:
        path = channel.recv()
        try:
            result = document_layout(path)
        except Exception as exc:
            channel.send((False, type(exc).__name__))
        else:
            channel.send((True, result))


_child = None
_channel = None


def _close():
    global _child, _channel
    if _child is not None:
        if _child.is_alive():
            _child.kill()
        _child.join()
        _child.close()
        _child = None
    if _channel is not None:
        _channel.close()
        _channel = None


atexit.register(_close)


def warmup():
    global _child, _channel
    if MODELS and _child is None:
        ctx = multiprocessing.get_context("spawn")
        _channel, peer = ctx.Pipe()
        _child = ctx.Process(target=_serve, args=(peer,), daemon=True)
        _child.start()
        peer.close()
        try:
            if not _channel.poll(TIMEOUT):
                raise TimeoutError("Local layout initialization timed out")
            _channel.recv()
        except (EOFError, OSError, TimeoutError):
            _close()
            raise


def bounded_layout(path):
    for attempt in range(RETRIES + 1):
        try:
            warmup()
            _channel.send(path)
            if not _channel.poll(TIMEOUT):
                raise TimeoutError("Local document layout timed out")
            ok, value = _channel.recv()
            if not ok:
                raise RuntimeError(value)
            return value
        except (RuntimeError, EOFError, OSError):
            _close()
            if attempt == RETRIES:
                raise


def document_layout(path):
    from docling.datamodel.base_models import ConversionStatus, DocumentStream
    from docling_core.types.doc import DocItemLabel, TableItem

    result = converter().convert(DocumentStream(name="source.pdf", stream=BytesIO(path.read_bytes())),
                                 raises_on_error=False)
    if result.status != ConversionStatus.SUCCESS:
        raise RuntimeError("Local Docling layout conversion did not complete")
    document = result.document
    pages = {}
    for item, _ in document.iterate_items():
        for location in getattr(item, "prov", []):
            size = document.pages[location.page_no].size
            page = pages.setdefault(location.page_no - 1, [])
            if item.label in (DocItemLabel.SECTION_HEADER, DocItemLabel.TITLE):
                box = location.bbox.to_top_left_origin(size.height)
                page.append(("section", item.text, box.as_tuple(), size.width, size.height))
            elif isinstance(item, TableItem) and len(item.prov) == 1:
                for cell in item.data.table_cells:
                    if cell.bbox is not None and cell.text.strip():
                        box = cell.bbox.to_top_left_origin(size.height)
                        page.append(("table_cell", cell.text, box.as_tuple(), size.width, size.height))
    return pages
