import zipfile
from pathlib import Path

import pytest

from helpers import FA_LONG, make_docx, make_image, make_scanned_pdf, make_text_pdf, make_xlsx
from parsextract.core.models import (
    PROBLEM_CORRUPT,
    PROBLEM_EMPTY,
    PROBLEM_ENCRYPTED,
    PROBLEM_OUTSIDE,
    PROBLEM_TOO_LARGE,
    PROBLEM_UNSUPPORTED,
)
from parsextract.scanner.discovery import discover
from parsextract.scanner.file_detection import identify


def test_detects_supported_formats(project, info_for):
    d = project / "data"
    make_text_pdf(d / "a.pdf", ["hello world text"])
    make_docx(d / "b.docx", ["x"])
    make_xlsx(d / "c.xlsx", {"S": [[1]]})
    make_image(d / "d.png")
    make_image(d / "e.jpg")
    (d / "f.txt").write_text("متن")
    (d / "g.md").write_text("# t")
    (d / "h.csv").write_text("a,b\n1,2")
    formats = {p.name: info_for(p).format for p in d.iterdir()}
    assert formats == {"a.pdf": "pdf", "b.docx": "docx", "c.xlsx": "xlsx", "d.png": "png",
                       "e.jpg": "jpg", "f.txt": "txt", "g.md": "md", "h.csv": "csv"}
    assert all(info_for(p).problem is None for p in d.iterdir())


def test_pdf_page_count_is_recorded(project, info_for):
    path = make_scanned_pdf(project / "data" / "s.pdf", pages=3)
    assert info_for(path).page_count == 3


def test_signature_wins_over_extension(project, info_for):
    path = make_image(project / "data" / "photo.png")
    renamed = path.rename(project / "data" / "photo.dat")
    info = info_for(renamed)
    assert info.format == "png" and info.problem is None


def test_wrong_extension_with_bad_content_is_corrupt(project, info_for):
    p = project / "data" / "fake.pdf"
    p.write_bytes(b"this is not a pdf")
    info = info_for(p)
    assert info.problem == PROBLEM_CORRUPT and "signature" in info.reason


def test_truncated_pdf_is_corrupt(project, info_for):
    p = project / "data" / "t.pdf"
    p.write_bytes(b"%PDF-1.4\n1 0 obj\n<<")
    assert info_for(p).problem == PROBLEM_CORRUPT


def test_empty_file(project, info_for):
    p = project / "data" / "e.txt"
    p.write_bytes(b"")
    assert info_for(p).problem == PROBLEM_EMPTY


def test_unknown_extension_is_unsupported(project, info_for):
    p = project / "data" / "tool.exe"
    p.write_bytes(b"MZ\x90\x00")
    info = info_for(p)
    assert info.problem == PROBLEM_UNSUPPORTED and not info.is_processable and ".exe" in info.reason


def test_legacy_office_is_unsupported_not_corrupt(project, info_for):
    p = project / "data" / "old.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)
    assert info_for(p).problem == PROBLEM_UNSUPPORTED


def test_ole_container_named_docx_is_reported_as_encrypted(project, info_for):
    p = project / "data" / "locked.docx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)
    assert info_for(p).problem == PROBLEM_ENCRYPTED


def test_zip_that_is_not_ooxml(project, info_for):
    p = project / "data" / "archive.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("a.txt", "x")
    assert info_for(p).problem == PROBLEM_UNSUPPORTED
    q = project / "data" / "fake.docx"
    with zipfile.ZipFile(q, "w") as zf:
        zf.writestr("a.txt", "x")
    assert info_for(q).problem == PROBLEM_CORRUPT


@pytest.mark.parametrize("name", ["deck.pptx", "show.ppsx", "macro.pptm", "noext"])
def test_pptx_is_recognised_by_its_structure(project, info_for, name):
    p = project / "data" / name
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("ppt/presentation.xml", "<x/>")
    info = info_for(p)
    assert info.format == "pptx" and info.problem is None


def test_legacy_ppt_is_still_unsupported(project, info_for):
    p = project / "data" / "old.ppt"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 200)
    info = info_for(p)
    assert info.problem == PROBLEM_UNSUPPORTED and ".ppt" in info.reason


def test_password_protected_pptx_is_encrypted(project, info_for):
    p = project / "data" / "locked.pptx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 200)
    assert info_for(p).problem == PROBLEM_ENCRYPTED


def test_damaged_pptx_is_corrupt(project, info_for):
    p = project / "data" / "bad.pptx"
    p.write_bytes(b"not a presentation at all")
    assert info_for(p).problem == PROBLEM_CORRUPT
    q = project / "data" / "empty-parts.pptx"
    with zipfile.ZipFile(q, "w") as zf:
        zf.writestr("a.txt", "x")
    assert info_for(q).problem == PROBLEM_CORRUPT


def test_binary_data_named_txt_is_corrupt(project, info_for):
    p = project / "data" / "b.txt"
    p.write_bytes(b"\x00\x01\x02\x03binary")
    assert info_for(p).problem == PROBLEM_CORRUPT


def test_utf16_text_is_accepted(project, info_for):
    p = project / "data" / "u.txt"
    p.write_bytes(FA_LONG.encode("utf-16"))
    assert info_for(p).problem is None


def test_size_limit(project, config, info_for):
    config.extraction.max_file_size_mb = 1
    p = project / "data" / "big.txt"
    p.write_bytes(b"a" * (1024 * 1024 + 1))
    assert info_for(p).problem == PROBLEM_TOO_LARGE


def test_symlink_outside_data_dir_is_rejected(project, info_for, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("top secret")
    link = project / "data" / "link.txt"
    link.symlink_to(outside)
    info = info_for(link)
    assert info.problem == PROBLEM_OUTSIDE


def test_discovery_is_recursive_sorted_and_skips_hidden(project):
    d = project / "data"
    (d / "sub").mkdir()
    (d / ".hidden").mkdir()
    (d / ".hidden" / "x.txt").write_text("x")
    (d / ".DS_Store").write_text("x")
    (d / "b.txt").write_text("b")
    (d / "a.txt").write_text("a")
    (d / "sub" / "c.txt").write_text("c")
    names = [p.relative_to(d).as_posix() for p in discover(d)]
    assert names == ["a.txt", "b.txt", "sub/c.txt"]


def test_discovery_missing_dir_returns_empty(tmp_path):
    assert discover(tmp_path / "nope") == []


def test_discovery_excludes_nested_output_dir(project):
    d = project / "data"
    (d / "out").mkdir()
    (d / "out" / "r.json").write_text("{}")
    (d / "a.txt").write_text("a")
    assert [p.name for p in discover(d, exclude_dir=d / "out")] == ["a.txt"]


def test_identify_hashes_content(project, config):
    p = project / "data" / "a.txt"
    p.write_text("hello")
    info = identify(p, config.data_path, config)
    import hashlib

    assert info.sha256 == hashlib.sha256(b"hello").hexdigest() and info.size == 5
