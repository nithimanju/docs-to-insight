"""Tests for src.ingest.docling.converter — config resolution only.

These patch attributes directly on the already-imported ``src.config.settings``
module object rather than setting env vars and reloading, so they never touch
the real project ``.env`` file and don't depend on load order.
"""

from __future__ import annotations

import pytest
from docling.backend.pdf_backend import PdfDocumentBackend
from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
from docling.datamodel.accelerator_options import AcceleratorDevice
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import RapidOcrOptions, TesseractCliOcrOptions

from src.ingest.docling.converter import (
    DoclingConvertConfig,
    _resolve_batch_size,
    _resolve_ocr_backend,
    _resolve_pdf_backend,
    get_default_modes,
    load_docling_config,
)
from src.ingest.docling.docling_parse_backend import DoclingParseBackend


class TestResolvePdfBackend:
    @pytest.mark.parametrize("name", ["pypdfium2", "pypdfium", "PyPdfium2", "  pypdfium2  "])
    def test_recognizes_pypdfium_variants(self, name):
        assert _resolve_pdf_backend(name) is PyPdfiumDocumentBackend

    @pytest.mark.parametrize("name", ["docling_parse", "docling-parse", "default", "DEFAULT"])
    def test_recognizes_docling_parse_variants(self, name):
        assert _resolve_pdf_backend(name) is DoclingParseBackend

    @pytest.mark.parametrize("name", ["pypdfium2", "docling_parse"])
    def test_docling_accepts_every_resolved_backend(self, name):
        modes = get_default_modes(backend=_resolve_pdf_backend(name))
        assert issubclass(modes[InputFormat.PDF].backend, PdfDocumentBackend)

    def test_unknown_backend_raises(self):
        with pytest.raises(ValueError, match="Unknown DOCLING_PDF_BACKEND"):
            _resolve_pdf_backend("some_other_backend")


class TestGetDefaultModes:
    def test_keys_on_pdf_input_format(self):
        modes = get_default_modes(backend=PyPdfiumDocumentBackend)
        assert set(modes.keys()) == {InputFormat.PDF}

    def test_tesseract_selected_when_isTesseract_true(self):
        modes = get_default_modes(isTesseract=True, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert isinstance(opts.ocr_options, TesseractCliOcrOptions)

    def test_rapidocr_selected_when_isTesseract_false(self):
        modes = get_default_modes(isTesseract=False, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert isinstance(opts.ocr_options, RapidOcrOptions)

    def test_do_ocr_and_table_structure_flags_passed_through(self):
        modes = get_default_modes(do_ocr=False, do_table_structure=False, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert opts.do_ocr is False
        assert opts.do_table_structure is False

    def test_heading_hierarchy_enabled_flag_passed_through(self):
        modes = get_default_modes(do_heading_hierarchy=False, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert opts.heading_hierarchy_options.enabled is False

    def test_cpu_only_forces_cpu_accelerator(self):
        modes = get_default_modes(cpu_only=True, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert opts.accelerator_options.device == AcceleratorDevice.CPU

    def test_not_cpu_only_uses_auto_accelerator(self):
        modes = get_default_modes(cpu_only=False, backend=PyPdfiumDocumentBackend)
        opts = modes[InputFormat.PDF].pipeline_options
        assert opts.accelerator_options.device == AcceleratorDevice.AUTO

    def test_default_backend_param_is_already_resolved(self):
        """backend's default must be a real backend class, not a name string."""
        modes = get_default_modes()
        opts = modes[InputFormat.PDF]
        assert opts.backend is DoclingParseBackend


class TestLoadDoclingConfig:
    def test_vlm_mode_returns_no_modes(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", True)
        monkeypatch.setattr(settings, "DOCLING_VLM_PRESET", "granite_docling")
        cfg = load_docling_config()
        assert cfg == DoclingConvertConfig(is_vlm=True, modes=None, vlm_preset="granite_docling")

    def test_standard_mode_builds_modes_dict(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_DO_OCR", True)
        monkeypatch.setattr(settings, "DOCLING_DO_TABLE_STRUCTURE", True)
        monkeypatch.setattr(settings, "DOCLING_DO_CELL_MATCHING", True)
        monkeypatch.setattr(settings, "DOCLING_IS_TESSERACT", True)
        monkeypatch.setattr(settings, "DOCLING_CPU_ONLY", False)
        monkeypatch.setattr(settings, "DOCLING_CPU_ONLY_FROM_OLD_NAME", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_DO_HEADING_HIERARCHY", True)
        cfg = load_docling_config()
        assert cfg.is_vlm is False
        assert InputFormat.PDF in cfg.modes

    def test_unknown_backend_in_settings_raises(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "nonsense_backend")
        with pytest.raises(ValueError):
            load_docling_config()


class TestOcrBackend:
    def test_default_is_onnxruntime(self):
        opts = get_default_modes(isTesseract=False, backend=PyPdfiumDocumentBackend)[InputFormat.PDF].pipeline_options
        assert isinstance(opts.ocr_options, RapidOcrOptions)
        assert opts.ocr_options.backend == "onnxruntime"

    @pytest.mark.parametrize("name", ["onnxruntime", "torch", "openvino", "paddle"])
    def test_backend_is_passed_to_rapidocr(self, name):
        modes = get_default_modes(isTesseract=False, ocr_backend=name, backend=PyPdfiumDocumentBackend)
        assert modes[InputFormat.PDF].pipeline_options.ocr_options.backend == name

    def test_tesseract_ignores_the_backend(self):
        modes = get_default_modes(isTesseract=True, ocr_backend="torch", backend=PyPdfiumDocumentBackend)
        assert isinstance(modes[InputFormat.PDF].pipeline_options.ocr_options, TesseractCliOcrOptions)

    @pytest.mark.parametrize("name", ["onnxruntime", "torch"])
    def test_resolve_accepts_known_backends(self, name):
        assert _resolve_ocr_backend(name) == name

    def test_resolve_rejects_unknown_backend_and_lists_the_choices(self):
        with pytest.raises(ValueError, match="onnxruntime, torch"):
            _resolve_ocr_backend("cuda")

    def test_settings_value_reaches_the_pipeline(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_IS_TESSERACT", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "torch")
        opts = load_docling_config().modes[InputFormat.PDF].pipeline_options
        assert opts.ocr_options.backend == "torch"

    def test_unknown_backend_in_settings_raises(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "nonsense")
        with pytest.raises(ValueError, match="DOCLING_OCR_BACKEND"):
            load_docling_config()

    def test_backend_is_recorded_in_the_index_parser_config(self):
        from src.config.parser_settings import get_parser_setting

        names = {c.name for c in get_parser_setting().configs}
        assert "ocr_backend" in names


class TestBatchSizes:
    def _opts(self, **kwargs):
        return get_default_modes(backend=PyPdfiumDocumentBackend, **kwargs)[InputFormat.PDF].pipeline_options

    def test_defaults_are_four(self):
        opts = self._opts()
        assert (opts.layout_batch_size, opts.table_batch_size, opts.ocr_batch_size) == (4, 4, 4)

    def test_each_size_is_applied_to_its_own_option(self):
        opts = self._opts(layout_batch_size=2, table_batch_size=8, ocr_batch_size=1)
        assert (opts.layout_batch_size, opts.table_batch_size, opts.ocr_batch_size) == (2, 8, 1)

    @pytest.mark.parametrize("bad", [0, -1])
    def test_resolve_rejects_less_than_one(self, bad):
        with pytest.raises(ValueError, match="DOCLING_OCR_BATCH_SIZE must be at least 1"):
            _resolve_batch_size("DOCLING_OCR_BATCH_SIZE", bad)

    def test_settings_values_reach_the_pipeline(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "onnxruntime")
        monkeypatch.setattr(settings, "DOCLING_LAYOUT_BATCH_SIZE", 6)
        monkeypatch.setattr(settings, "DOCLING_TABLE_BATCH_SIZE", 3)
        monkeypatch.setattr(settings, "DOCLING_OCR_BATCH_SIZE", 2)
        opts = load_docling_config().modes[InputFormat.PDF].pipeline_options
        assert (opts.layout_batch_size, opts.table_batch_size, opts.ocr_batch_size) == (6, 3, 2)

    def test_a_zero_in_settings_raises_before_any_conversion(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "onnxruntime")
        monkeypatch.setattr(settings, "DOCLING_LAYOUT_BATCH_SIZE", 0)
        with pytest.raises(ValueError, match="DOCLING_LAYOUT_BATCH_SIZE"):
            load_docling_config()

    def test_batch_sizes_are_not_part_of_the_index_parser_config(self):
        from src.config.parser_settings import get_parser_setting

        names = {c.name for c in get_parser_setting().configs}
        assert not any("batch" in n for n in names)


class TestCpuOnlyWarning:
    def test_the_old_name_logs_a_deprecation_warning(self, monkeypatch):
        import src.config.settings as settings
        from src.ingest.docling import converter

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "onnxruntime")
        monkeypatch.setattr(settings, "DOCLING_CPU_ONLY_FROM_OLD_NAME", True)
        seen: list[str] = []
        monkeypatch.setattr(converter.logger, "warning", lambda msg, *a, **k: seen.append(msg))
        load_docling_config()
        assert any("DOCLING_CPU_ONLY" in m and "deprecated" in m for m in seen)

    def test_the_cpu_flag_reaches_the_accelerator(self, monkeypatch):
        import src.config.settings as settings

        monkeypatch.setattr(settings, "DOCLING_IS_VLM", False)
        monkeypatch.setattr(settings, "DOCLING_PDF_BACKEND", "pypdfium2")
        monkeypatch.setattr(settings, "DOCLING_OCR_BACKEND", "onnxruntime")
        monkeypatch.setattr(settings, "DOCLING_CPU_ONLY", True)
        opts = load_docling_config().modes[InputFormat.PDF].pipeline_options
        assert opts.accelerator_options.device == "cpu"

    def test_the_cpu_flag_is_recorded_in_the_parser_config_under_its_new_name(self):
        from src.config.parser_settings import get_parser_setting

        names = {c.name for c in get_parser_setting().configs}
        assert "cpu_only" in names and "ocr_cpu_only" not in names
