"""The `ocr` job's payload, batches and time limit, without a database."""

import operator
import os
import time
from collections.abc import Callable
from typing import Any, cast

import pytest
from generated_files import FakePage, make_pdf
from pymupdf import mupdf

from giu_cms_mcp.extract.base import Page
from giu_cms_mcp.worker.extract import ocr_batches
from giu_cms_mcp.worker.ocr import (
    OCR_TIMEOUT_SECONDS,
    ImageRequest,
    OcrChild,
    OcrProcess,
    OcrTimeout,
    images_to_read,
    ocr_document_pages,
    ocr_embedded_picture,
    open_documents,
    pages_to_read,
    read_images,
)


def test_payload_pages_are_grouped_by_inner_path() -> None:
    payload = {
        "pages": [
            {"inner_path": "", "page_no": 2},
            {"inner_path": "lab/scan.pdf", "page_no": 1},
            {"inner_path": "", "page_no": 4},
            {"inner_path": "lab/scan.pdf", "page_no": 3},
        ]
    }

    assert pages_to_read(payload) == {"": [2, 4], "lab/scan.pdf": [1, 3]}


def test_payload_images_keep_their_page_order() -> None:
    payload = {
        "images": [
            {"inner_path": "", "page_no": 2, "count": 1},
            {"inner_path": "", "page_no": 5, "count": 3},
            {"inner_path": "lab/slides.pptx", "page_no": 1, "count": 2},
        ]
    }

    assert images_to_read(payload) == [
        ImageRequest("", 2, 1),
        ImageRequest("", 5, 3),
        ImageRequest("lab/slides.pptx", 1, 2),
    ]
    assert images_to_read({"pages": [{"inner_path": "", "page_no": 1}]}) == []


def mupdf_cache() -> bytes:
    """What MuPDF keeps in memory. PyMuPDF's `store_size` isn't implemented."""
    buffer = mupdf.FzBuffer(1024)
    output = mupdf.FzOutput(buffer)
    mupdf.fz_debug_store(output)
    output.fz_close_output()
    return cast(bytes, buffer.fz_buffer_extract())


def test_memory_of_a_picture_or_page_is_given_back_after_its_ocr() -> None:
    data = make_pdf(
        [FakePage("Lecture", picture="Cache"), FakePage("Memory", scanned=True)]
    )
    open_documents({"": ("pdf", data)})
    try:
        assert "Cache" in ocr_embedded_picture("", 1, 0)
        assert b"(image" not in mupdf_cache()
        assert "Memory" in ocr_document_pages("", [2])[2]
        assert b"(image" not in mupdf_cache()
    finally:
        open_documents({})


def test_ocr_child_runs_calls_and_raises_their_errors() -> None:
    with OcrChild({}, timeout=60) as child:
        assert child.call(operator.add, 2, 3) == 5
        with pytest.raises(ValueError):
            child.call(int, "not a number")
        assert child.call(operator.mul, 2, 3) == 6


def test_ocr_child_limit_covers_all_its_calls() -> None:
    started = time.monotonic()
    with OcrChild({}, timeout=2) as child:
        with pytest.raises(OcrTimeout):
            child.call(time.sleep, 60)
        # The limit is for the whole file: later calls are not started.
        with pytest.raises(OcrTimeout):
            child.call(operator.add, 2, 3)
    assert time.monotonic() - started < 30


class FakeChild:
    """Answers `calls_allowed` calls, then reaches the time limit."""

    def __init__(self, calls_allowed: int) -> None:
        self.calls_allowed = calls_allowed
        self.calls: list[tuple[Any, ...]] = []

    def call(self, function: Callable[..., Any], *args: Any) -> str:
        if len(self.calls) == self.calls_allowed:
            raise OcrTimeout
        self.calls.append(args)
        inner_path, page_no, index = args
        return f"{inner_path}:{page_no}:{index}"


def test_images_are_read_in_page_order_until_the_limit() -> None:
    child = FakeChild(calls_allowed=3)
    requests = [
        ImageRequest("", 2, 2),
        ImageRequest("", 3, 2),
        ImageRequest("", 6, 1),
    ]

    texts = read_images(cast(OcrChild, child), requests)

    assert child.calls == [("", 2, 0), ("", 2, 1), ("", 3, 0)]
    assert texts == {
        ("", 2): [":2:0", ":2:1"],
        ("", 3): [":3:0", None],
        ("", 6): [None],
    }


def test_ocr_child_with_no_time_left_starts_no_process() -> None:
    with OcrChild({}, timeout=0) as child:
        assert child.pool is None
        with pytest.raises(OcrTimeout):
            child.call(operator.add, 2, 3)
    assert child.seconds_used < 30


def test_ocr_child_records_the_time_it_used() -> None:
    with OcrChild({}, timeout=60) as child:
        child.call(time.sleep, 0.2)
    assert 0.2 <= child.seconds_used < 30


def test_ocr_process_keeps_one_child_per_file_across_its_batches() -> None:
    process = OcrProcess()
    try:
        with process.child(1, {"": ("pdf", b"a")}, timeout=60) as child:
            first = child.call(os.getpid)
        with process.child(1, {"": ("pdf", b"a")}, timeout=60) as child:
            assert child.call(os.getpid) == first
        # Another file never shares the child.
        with process.child(2, {"": ("pdf", b"b")}, timeout=60) as child:
            second = child.call(os.getpid)
        assert second != first
        process.close()
        assert process.pool is None
        with process.child(2, {"": ("pdf", b"b")}, timeout=60) as child:
            assert child.call(os.getpid) != second
    finally:
        process.close()


def test_ocr_process_closes_the_child_of_a_batch_that_timed_out() -> None:
    process = OcrProcess()
    try:
        with process.child(1, {}, timeout=60) as child:
            first = child.call(os.getpid)
        # Even when the batch goes on after the timeout, as for images.
        with process.child(1, {}, timeout=1) as child:
            try:
                child.call(time.sleep, 60)
            except OcrTimeout:
                pass
            else:
                pytest.fail("No OcrTimeout")
        assert process.pool is None
        with process.child(1, {}, timeout=60) as child:
            assert child.call(os.getpid) != first
    finally:
        process.close()


def test_ocr_process_sends_a_kept_child_only_the_documents_it_lacks() -> None:
    process = OcrProcess()
    try:
        pool, unsent = process.pool_for(1, {"a.pdf": ("pdf", b"a")})
        assert unsent == {}
        same, unsent = process.pool_for(
            1, {"a.pdf": ("pdf", b"a"), "b.pdf": ("pdf", b"b")}
        )
        assert (same, unsent) == (pool, {"b.pdf": ("pdf", b"b")})
        # The file was extracted again with other bytes: a new child.
        other, unsent = process.pool_for(1, {"a.pdf": ("pdf", b"new")})
        assert other is not pool
        assert unsent == {}
    finally:
        process.close()


def test_ocr_batches_hold_five_pages_or_images_each() -> None:
    pages = [Page(n, "", needs_ocr=True) for n in range(1, 13)]

    batches = ocr_batches(pages)

    assert [[page["page_no"] for page in batch["pages"]] for batch in batches] == [
        [1, 2, 3, 4, 5],
        [6, 7, 8, 9, 10],
        [11, 12],
    ]
    # Every batch starts with the file's whole time limit (T101 Q2).
    assert {batch["ocr_seconds_left"] for batch in batches} == {OCR_TIMEOUT_SECONDS}


def test_ocr_batches_read_pages_first_and_keep_a_page_s_images_together() -> None:
    pages = [
        Page(1, "Typed", large_images=2),
        Page(2, "", needs_ocr=True),
        Page(3, "Typed", large_images=3),
        Page(4, "Typed", large_images=7),
        Page(5, "Typed", large_images=1, inner_path="lab/slides.pptx"),
    ]

    batches = ocr_batches(pages)

    def image(page_no: int, count: int, inner_path: str = "") -> dict[str, Any]:
        return {"inner_path": inner_path, "page_no": page_no, "count": count}

    left = {"ocr_seconds_left": OCR_TIMEOUT_SECONDS}
    assert batches == [
        {**left, "pages": [{"inner_path": "", "page_no": 2}], "images": [image(1, 2)]},
        # Page 3's images would make six, so they start the next batch.
        {**left, "images": [image(3, 3)]},
        # More than a batch on one page: its images get a batch of their own.
        {**left, "images": [image(4, 7)]},
        {**left, "images": [image(5, 1, "lab/slides.pptx")]},
    ]
    assert ocr_batches([Page(1, "Typed")]) == []
