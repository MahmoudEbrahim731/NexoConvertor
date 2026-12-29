"""Verify single-file conversion graph and multi-file merge capability matrix."""

from __future__ import annotations

from app.core.matrix import get_valid_merge_targets, get_valid_single_targets
from app.core.models import FileFormat


def test_single_targets_for_pdf() -> None:
    targets = get_valid_single_targets([FileFormat.PDF])
    assert FileFormat.MD in targets
    assert FileFormat.DOCX in targets
    assert FileFormat.TXT in targets
    assert FileFormat.HTML in targets
    assert FileFormat.RTF in targets
    assert FileFormat.PNG in targets
    assert FileFormat.PDF not in targets


def test_merge_targets_for_multiple_pdfs() -> None:
    targets = get_valid_merge_targets([FileFormat.PDF, FileFormat.PDF, FileFormat.PDF])
    assert FileFormat.MD in targets
    assert FileFormat.PDF in targets
    assert FileFormat.DOCX in targets


def test_merge_targets_for_multiple_csvs_prioritizes_xlsx() -> None:
    targets = get_valid_merge_targets([FileFormat.CSV, FileFormat.CSV])
    assert targets[0] == FileFormat.XLSX
    assert FileFormat.JSON in targets
    assert FileFormat.XML in targets
    assert FileFormat.MD in targets


def test_merge_targets_for_mixed_docs_and_images() -> None:
    targets = get_valid_merge_targets([FileFormat.DOCX, FileFormat.PNG, FileFormat.PDF])
    assert FileFormat.PDF in targets
    assert FileFormat.MD in targets
    assert FileFormat.DOCX in targets
