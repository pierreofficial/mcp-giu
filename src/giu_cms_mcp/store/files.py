"""The shared file cache tables `files` and `file_pages` (D06, D12).

Shared by file URL, with no personal data. The bytes themselves (originals and
rendered page images) are on the volume (`store.volume`); these rows hold their
volume paths. Who may read a file is decided by `file_access` (T042).
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
)

metadata = MetaData()

# Mirrors migration 0003; Core only, no ORM.
files = Table(
    "files",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("url", Text, nullable=False, unique=True),
    Column("course_id", Integer),
    Column("season_id", Integer),
    Column("week_id", Integer),
    Column("ext", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("page_count", Integer),
    Column("error", Text),
    Column("original_path", Text, nullable=False),
    Column("extracted_at", DateTime(timezone=True)),
)

file_pages = Table(
    "file_pages",
    metadata,
    Column(
        "file_id",
        BigInteger,
        ForeignKey("files.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("inner_path", Text, primary_key=True),
    Column("page_no", Integer, primary_key=True),
    Column("text", Text, nullable=False),
    Column("ocr", Boolean, nullable=False),
    Column("has_images", Boolean, nullable=False),
    Column("image_path", Text),
)
