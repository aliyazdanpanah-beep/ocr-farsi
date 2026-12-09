"""TIFF (multi-page), WebP and BMP: identification by signature and loading for OCR."""

import json
import sys

import pytest
from PIL import Image

from conftest import FakeOCR
from parsextract.app import run_process
from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import PROBLEM_CORRUPT
from parsextract.extractors import default_extractors
from parsextract.extractors.image import IMAGE_FORMATS, load_page_images
from parsextract.output.schemas import validate_output_dict
from parsextract.pipeline.strategy import Registry

TEXT = "متن بازشناسی شده توسط موتور OCR برای این صفحه از سند آزمایشی"


def save(path, fmt, mode="RGB", size=(60, 40), color="white", **kwargs):
    Image.new(mode, size, color).save(path, fmt, **kwargs)
    return path


def multipage_tiff(path, pages=3):
    frames = [Image.new("RGB", (60, 40), (n * 40, 255, 255)) for n in range(pages)]
    frames[0].save(path, "TIFF", save_all=True, append_images=frames[1:])
    return path


def load(info, ctx):
    return list(load_page_images(info, ctx))


class TestIdentification:
    @pytest.mark.parametrize(
        ("name", "fmt", "writer"),
        [
            ("a.tif", "tiff", lambda p: save(p, "TIFF")),
            ("b.tiff", "tiff", lambda p: save(p, "TIFF")),
            ("c.webp", "webp", lambda p: save(p, "WEBP")),
            ("d.bmp", "bmp", lambda p: save(p, "BMP")),
        ],
    )
    def test_detected_by_signature_with_the_right_extension(self, project, info_for, name, fmt, writer):
        info = info_for(writer(project / "data" / name))
        assert (info.format, info.problem) == (fmt, None)

    @pytest.mark.parametrize(("name", "fmt"), [("scan.dat", "tiff"), ("photo", "webp"), ("pic.png", "bmp")])
    def test_signature_wins_over_a_wrong_or_missing_extension(self, project, info_for, name, fmt):
        pil_format = {"tiff": "TIFF", "webp": "WEBP", "bmp": "BMP"}[fmt]
        path = project / "data" / name
        Image.new("RGB", (20, 20), "white").save(path, pil_format)
        assert info_for(path).format == fmt

    def test_big_endian_tiff_is_recognised(self, project, info_for):
        path = project / "data" / "be.tif"
        Image.new("RGB", (20, 20), "white").save(path, "TIFF")
        data = path.read_bytes()
        assert data[:4] == b"II*\x00"  # Pillow writes little-endian; check the big-endian magic separately
        be = project / "data" / "magic.tif"
        be.write_bytes(b"MM\x00*" + b"\x00" * 64)
        assert info_for(be).format == "tiff"

    def test_page_count_of_a_multipage_tiff(self, project, info_for):
        assert info_for(multipage_tiff(project / "data" / "m.tiff", pages=4)).page_count == 4

    def test_single_page_images_have_no_page_count_like_png_and_jpg(self, project, info_for):
        assert info_for(save(project / "data" / "w.webp", "WEBP")).page_count is None

    def test_tiff_is_identified_even_without_pillow(self, project, info_for, monkeypatch):
        path = multipage_tiff(project / "data" / "np.tif")
        monkeypatch.setitem(sys.modules, "PIL", None)  # makes `import PIL` fail
        info = info_for(path)
        assert info.format == "tiff" and info.problem is None and info.page_count is None

    def test_a_text_file_starting_with_BM_is_not_a_bmp(self, project, info_for):
        path = project / "data" / "note.txt"
        path.write_text("BM25 is a ranking function used in search engines.", encoding="utf-8")
        assert info_for(path).format == "txt"

    def test_riff_that_is_not_webp_is_not_an_image(self, project, info_for):
        path = project / "data" / "sound.wav"
        path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 40)
        assert info_for(path).format is None

    @pytest.mark.parametrize("ext", [".tif", ".webp", ".bmp"])
    def test_wrong_content_with_an_image_extension_is_corrupt(self, project, info_for, ext):
        path = project / "data" / f"fake{ext}"
        path.write_bytes(b"this is definitely not an image" * 3)
        info = info_for(path)
        assert info.problem == PROBLEM_CORRUPT and "signature" in info.reason

    def test_all_image_formats_are_ocr_capable(self):
        from parsextract.pipeline.strategy import OCR_CAPABLE

        assert {"png", "jpg", "tiff", "webp", "bmp"} <= IMAGE_FORMATS <= OCR_CAPABLE


class TestLoading:
    @pytest.mark.parametrize(("name", "fmt"), [("a.tif", "TIFF"), ("b.webp", "WEBP"), ("c.bmp", "BMP")])
    def test_single_image_becomes_one_rgb_page(self, project, info_for, ctx, name, fmt):
        pages = load(info_for(save(project / "data" / name, fmt)), ctx)
        assert [p.page_number for p in pages] == [1]
        assert pages[0].image.mode == "RGB" and pages[0].image.size == (60, 40)

    def test_multipage_tiff_yields_one_page_per_frame_in_order(self, project, info_for, ctx):
        pages = load(info_for(multipage_tiff(project / "data" / "m.tif", pages=3)), ctx)
        assert [p.page_number for p in pages] == [1, 2, 3]
        assert [p.image.getpixel((0, 0))[0] for p in pages] == [0, 40, 80]  # frames are not mixed up

    def test_page_filter_selects_frames(self, project, info_for, ctx):
        ctx.page_filter = {2}
        pages = load(info_for(multipage_tiff(project / "data" / "m.tif", pages=3)), ctx)
        assert [p.page_number for p in pages] == [2]

    def test_too_many_pages_is_refused_before_decoding_them(self, project, info_for, ctx):
        ctx.page_limit = 2
        with pytest.raises(ExtractionError) as exc:
            load(info_for(multipage_tiff(project / "data" / "m.tif", pages=3)), ctx)
        assert exc.value.code == "too_many_pages"

    def test_only_the_first_frame_of_an_animated_webp_is_a_page(self, project, info_for, ctx):
        frames = [Image.new("RGB", (30, 30), c) for c in ("white", "black", "red")]
        path = project / "data" / "anim.webp"
        frames[0].save(path, "WEBP", save_all=True, append_images=frames[1:], duration=50)
        assert [p.page_number for p in load(info_for(path), ctx)] == [1]

    def test_16_bit_greyscale_is_scaled_not_clipped(self, project, info_for, ctx):
        path = project / "data" / "grey16.tif"
        Image.new("I;16", (20, 20), 40000).save(path, "TIFF")
        pixel = load(info_for(path), ctx)[0].image.getpixel((0, 0))
        assert pixel == (156, 156, 156)  # 40000 / 256; a plain convert("RGB") would give white

    def test_transparent_background_becomes_white_not_black(self, project, info_for, ctx):
        img = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        img.paste((0, 0, 0, 255), (10, 10, 20, 20))  # opaque black "ink"
        path = project / "data" / "alpha.webp"
        img.save(path, "WEBP", lossless=True)
        out = load(info_for(path), ctx)[0].image
        assert out.getpixel((2, 2)) == (255, 255, 255) and out.getpixel((15, 15)) == (0, 0, 0)

    def test_png_with_alpha_gets_the_same_treatment(self, project, info_for, ctx):
        img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        path = project / "data" / "alpha.png"
        img.save(path)
        assert load(info_for(path), ctx)[0].image.getpixel((0, 0)) == (255, 255, 255)

    def test_palette_image_with_transparency(self, project, info_for, ctx):
        img = Image.new("P", (10, 10), 0)
        path = project / "data" / "pal.png"
        img.save(path, transparency=0)
        assert load(info_for(path), ctx)[0].image.getpixel((0, 0)) == (255, 255, 255)

    def test_truncated_tiff_is_a_corrupt_image_error(self, project, info_for, ctx):
        good = save(project / "data" / "t.tif", "TIFF", size=(300, 300), compression="raw")
        info = info_for(good)
        good.write_bytes(good.read_bytes()[: len(good.read_bytes()) // 2])
        with pytest.raises(ExtractionError) as exc:
            load(info, ctx)
        assert exc.value.code == "corrupt_image"

    def test_decompression_bomb_is_refused_cleanly(self, project, info_for, ctx, monkeypatch):
        info = info_for(save(project / "data" / "big.bmp", "BMP", size=(100, 100)))
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)  # 10_000 pixels is now far above the hard limit
        with pytest.raises(ExtractionError) as exc:
            load(info, ctx)
        assert exc.value.code == "image_too_large"


class TestOrientation:
    """Photos from phones are often stored sideways with an EXIF rotation flag."""

    def tagged(self, path, fmt, orientation):
        img = Image.new("RGB", (60, 40), "white")  # landscape as stored
        exif = Image.Exif()
        exif[0x0112] = orientation
        img.save(path, fmt, exif=exif)
        return path

    @pytest.mark.parametrize(("name", "fmt"), [("a.jpg", "JPEG"), ("b.webp", "WEBP")])
    def test_rotation_flag_is_applied(self, project, info_for, ctx, name, fmt):
        path = self.tagged(project / "data" / name, fmt, orientation=6)  # "rotate 90 degrees to display"
        assert load(info_for(path), ctx)[0].image.size == (40, 60)

    def test_rotation_goes_the_right_way(self, project, info_for, ctx):
        img = Image.new("RGB", (60, 40), "white")
        img.putpixel((0, 0), (0, 0, 0))  # marker in the top-left corner of the stored picture
        exif = Image.Exif()
        exif[0x0112] = 6  # rotate 90 degrees clockwise to display: top-left moves to top-right
        path = project / "data" / "marker.jpg"
        img.save(path, "JPEG", quality=100, subsampling=0, exif=exif)
        out = load(info_for(path), ctx)[0].image
        assert out.size == (40, 60)
        assert sum(out.getpixel((39, 0))) < 120 and sum(out.getpixel((0, 0))) > 600  # dark at top-right only

    def test_images_without_a_flag_or_with_orientation_1_are_unchanged(self, project, info_for, ctx):
        assert load(info_for(self.tagged(project / "data" / "n.jpg", "JPEG", 1)), ctx)[0].image.size == (60, 40)
        assert load(info_for(save(project / "data" / "p.png", "PNG")), ctx)[0].image.size == (60, 40)

    def test_damaged_metadata_does_not_lose_the_page(self, project, info_for, ctx, monkeypatch):
        from PIL import ImageOps

        def broken(image):
            raise ValueError("bad exif")

        monkeypatch.setattr(ImageOps, "exif_transpose", broken)
        pages = load(info_for(save(project / "data" / "x.png", "PNG")), ctx)
        assert [p.page_number for p in pages] == [1] and pages[0].image.size == (60, 40)


def test_multipage_tiff_runs_through_the_whole_pipeline(project, config):
    multipage_tiff(project / "data" / "scan.tiff", pages=3)
    save(project / "data" / "one.webp", "WEBP")
    config.ocr.providers = ["fake-ocr"]
    ocr = FakeOCR(TEXT)
    summary, _ = run_process(config, registry=Registry(default_extractors(), {"fake-ocr": ocr}, {}))
    assert summary.success == 2 and summary.failed == 0
    assert sorted(ocr.calls) == [[1], [1, 2, 3]]
    data = json.loads((config.output_path / "scan.json").read_text(encoding="utf-8"))
    assert data["source"]["format"] == "tiff"
    assert [p["page_number"] for p in data["content"]["pages"]] == [1, 2, 3]
    validate_output_dict(data)
