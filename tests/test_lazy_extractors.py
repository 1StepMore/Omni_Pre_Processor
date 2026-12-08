"""OPP#188: import opp 不应拖进 pandas/openpyxl/pptx/docx。"""


def test_import_opp_does_not_load_heavy_extractors():
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "-c",
         "import opp,sys;"
         "print(','.join(m for m in ('pandas','openpyxl','pptx','docx') if m in sys.modules))"],
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "", f"heavy modules eagerly imported: {out.stdout}"


def test_lazy_exports_resolve():
    from opp.extractors import DOCXExtractor, XLSXExtractor, CSVExtractor
    assert DOCXExtractor.__name__ == "DOCXExtractor"
    assert XLSXExtractor.__name__ == "XLSXExtractor"
    assert CSVExtractor.__name__ == "CSVExtractor"


def test_all_still_lists_every_extractor():
    import opp.extractors as ex
    assert len(ex.__all__) == 17
    assert "ExtractorBase" in ex.__all__


def test_unknown_attribute_raises():
    import opp.extractors as ex
    try:
        ex.NoSuchExtractor
    except AttributeError:
        pass
    else:
        raise AssertionError("expected AttributeError")


def test_import_opp_cli_does_not_load_heavy_extractors():
    """OPP#188: 用户走的是 opp 命令，要 import opp.cli —— 那才是真实成本。"""
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "-c",
         "import opp.cli,sys;"
         "print(','.join(m for m in ('pandas','openpyxl','pptx','docx') if m in sys.modules))"],
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "", f"CLI import eagerly loaded: {out.stdout}"

