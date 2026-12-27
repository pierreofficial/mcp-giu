"""Text extraction from downloaded files: one extractor per file type (D07).

`extract_file` picks the extractor by the file's extension, so the worker's `extract`
handler and ZIP inner files (T036) use the same dispatch. A new file type adds its
module here and one entry to `EXTRACTORS`.
"""

from giu_cms_mcp.extract.base import ExtractError, Extractor, Page
from giu_cms_mcp.extract.docx import extract_docx
from giu_cms_mcp.extract.image import IMAGE_EXTENSIONS, extract_image, is_image
from giu_cms_mcp.extract.notebook import extract_notebook
from giu_cms_mcp.extract.pdf import extract_pdf
from giu_cms_mcp.extract.pptx import extract_pptx
from giu_cms_mcp.extract.text import TEXT_EXTENSIONS, extract_text
from giu_cms_mcp.extract.xlsx import extract_xlsx
from giu_cms_mcp.extract.zip import extract_zip

__all__ = [
    "EXTRACTION_VERSION",
    "EXTRACTORS",
    "OCR_VERSION",
    "ExtractError",
    "Extractor",
    "Page",
    "UnsupportedFileType",
    "extract_file",
    "extractor_for",
    "is_image",
]

# Stored with each file it read. Raise it when an extractor's output changes, and set
# `worker.reextract.CHANGED_TYPES` to the types whose output changed: the worker then
# reads those stored files again (T144).
EXTRACTION_VERSION = 2
# The version in which OCR last read better than before (T155). Set it to the new
# `EXTRACTION_VERSION` when OCR changes: scanned pages and pictures of files read by an
# older version are then read again too (T160). Leave it when OCR didn't change.
OCR_VERSION = 2

# Keyed by lower-case extension without the dot, as stored in `files.ext`.
EXTRACTORS: dict[str, Extractor] = {
    "docx": extract_docx,
    "ipynb": extract_notebook,
    "pdf": extract_pdf,
    "pptx": extract_pptx,
    "xlsx": extract_xlsx,
    "zip": extract_zip,
    **dict.fromkeys(sorted(TEXT_EXTENSIONS), extract_text),
    **dict.fromkeys(sorted(IMAGE_EXTENSIONS), extract_image),
}


class UnsupportedFileType(ExtractError):
    pass


def extractor_for(ext: str) -> Extractor:
    """The extractor for `ext` (`pdf`, `.PDF`). Raises `UnsupportedFileType`."""
    extractor = EXTRACTORS.get(ext.lower().lstrip("."))
    if extractor is None:
        # `ext` comes from a file URL, so it isn't quoted in the message.
        raise UnsupportedFileType("This file type is not supported.")
    return extractor


def extract_file(ext: str, data: bytes) -> list[Page]:
    return extractor_for(ext)(data)
