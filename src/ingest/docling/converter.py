"""Docling PDF conversion — standard layout pipeline or VLM pipeline."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import DocumentStream, InputFormat
from docling.datamodel.document import ConversionResult
from docling.datamodel.pipeline_options import (
    HeadingHierarchyOptions,
    PdfPipelineOptions,
    RapidOcrOptions,
    TableStructureOptions,
    TesseractCliOcrOptions,
    VlmConvertOptions,
    VlmPipelineOptions,
)
from docling.datamodel.vlm_engine_options import (
    MlxVlmEngineOptions,
    TransformersVlmEngineOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.pipeline.vlm_pipeline import VlmPipeline

from src.config import settings
from src.ingest.docling.docling_parse_backend import DoclingParseBackend
from src.utils.logger import logger


@dataclass(frozen=True)
class DoclingConvertConfig:
    is_vlm: bool
    modes: dict[Any, Any] | None
    vlm_preset: str


@dataclass(frozen=True)
class ConversionOutput:
    """ConversionResult plus wall-clock bounds (Docling timings are often empty)."""

    result: ConversionResult
    start_date: datetime
    end_time: datetime

    @property
    def document(self) -> Any:
        return self.result.document



def _source_name(source: str | DocumentStream) -> str:
    """Label for logs: the path itself, or the stream's name."""
    return source.name if isinstance(source, DocumentStream) else source


OCR_BACKENDS: tuple[str, ...] = ("onnxruntime", "torch", "openvino", "paddle")


def _resolve_ocr_backend(name: str) -> str:
    """Validate ``DOCLING_OCR_BACKEND`` against the runtimes Docling's RapidOCR accepts."""
    if name not in OCR_BACKENDS:
        raise ValueError(f"Unknown DOCLING_OCR_BACKEND={name!r}; use one of {', '.join(OCR_BACKENDS)}")
    return name


def _resolve_batch_size(setting_name: str, value: int) -> int:
    """A Docling batch size must be a whole number of at least 1."""
    if value < 1:
        raise ValueError(f"{setting_name} must be at least 1, got {value}")
    return value


def _resolve_pdf_backend(name: str) -> Any:
    key = name.strip().lower()
    if key in {"pypdfium2", "pypdfium"}:
        return PyPdfiumDocumentBackend
    if key in {"docling_parse", "docling-parse", "default"}:
        return DoclingParseBackend
    raise ValueError(
        f"Unknown DOCLING_PDF_BACKEND={name!r}; use 'pypdfium2' or 'docling_parse'"
    )


def load_docling_config() -> DoclingConvertConfig:
    """Build conversion options from env / ``src.config.settings``."""
    is_vlm = settings.DOCLING_IS_VLM
    preset = settings.DOCLING_VLM_PRESET
    if is_vlm:
        logger.info(
            "Docling config: VLM pipeline (preset=%s)",
            preset,
        )
        return DoclingConvertConfig(is_vlm=True, modes=None, vlm_preset=preset)

    if settings.DOCLING_CPU_ONLY_FROM_OLD_NAME:
        logger.warning(
            "DOCLING_OCR_CPU_ONLY is deprecated and moves every Docling model to the CPU; "
            "rename it to DOCLING_CPU_ONLY in .env"
        )
    modes = get_default_modes(
        do_ocr=settings.DOCLING_DO_OCR,
        do_table_structure=settings.DOCLING_DO_TABLE_STRUCTURE,
        do_cell_matching=settings.DOCLING_DO_CELL_MATCHING,
        isTesseract=settings.DOCLING_IS_TESSERACT,
        cpu_only=settings.DOCLING_CPU_ONLY,
        ocr_backend=_resolve_ocr_backend(settings.DOCLING_OCR_BACKEND),
        layout_batch_size=_resolve_batch_size(
            "DOCLING_LAYOUT_BATCH_SIZE", settings.DOCLING_LAYOUT_BATCH_SIZE
        ),
        table_batch_size=_resolve_batch_size(
            "DOCLING_TABLE_BATCH_SIZE", settings.DOCLING_TABLE_BATCH_SIZE
        ),
        ocr_batch_size=_resolve_batch_size(
            "DOCLING_OCR_BATCH_SIZE", settings.DOCLING_OCR_BATCH_SIZE
        ),
        backend=_resolve_pdf_backend(settings.DOCLING_PDF_BACKEND),
        do_heading_hierarchy=settings.DOCLING_DO_HEADING_HIERARCHY,
    )
    logger.info(
        "Docling config: standard pipeline "
        "(cpu_only=%s ocr=%s tesseract=%s ocr_backend=%s batch layout/table/ocr=%s/%s/%s "
        "tables=%s heading_hierarchy=%s backend=%s)",
        settings.DOCLING_CPU_ONLY,
        settings.DOCLING_DO_OCR,
        settings.DOCLING_IS_TESSERACT,
        settings.DOCLING_OCR_BACKEND,
        settings.DOCLING_LAYOUT_BATCH_SIZE,
        settings.DOCLING_TABLE_BATCH_SIZE,
        settings.DOCLING_OCR_BATCH_SIZE,
        settings.DOCLING_DO_TABLE_STRUCTURE,
        settings.DOCLING_DO_HEADING_HIERARCHY,
        settings.DOCLING_PDF_BACKEND,
    )
    return DoclingConvertConfig(is_vlm=False, modes=modes, vlm_preset=preset)


def convert_document(
    source: str | DocumentStream,
    modes: dict[str, Any] | None = None,
    *,
    is_vlm: bool | None = None,
    vlm_preset: str | None = None,
) -> ConversionOutput:
    """Convert a PDF (file path or in-memory ``DocumentStream``) via the standard
    pipeline or the VLM pipeline.

    A ``DocumentStream`` is consumed by Docling: build a fresh one per call.

    When ``is_vlm`` / ``modes`` / ``vlm_preset`` are omitted, values come from
    ``load_docling_config()`` (env-driven). Returns the full ConversionResult
    (status, confidence, errors) plus start/end timestamps for DocumentRecord.
    """
    cfg = load_docling_config()
    use_vlm = cfg.is_vlm if is_vlm is None else is_vlm
    preset = vlm_preset or cfg.vlm_preset
    format_options = modes if modes is not None else cfg.modes

    if use_vlm:
        return convert_document_via_vlm(source, preset=preset)
    if format_options is None:
        raise ValueError("modes is required when is_vlm=False")
    return convert_to_docling_document(source, format_options)


def convert_to_docling_document(
    source: str | DocumentStream, modes: dict[str, Any]
) -> ConversionOutput:
    name = _source_name(source)
    logger.info("Converting %s to docling document (standard pipeline)", name)
    start = datetime.now(timezone.utc)
    converter = DocumentConverter(format_options=modes)
    result = converter.convert(source)
    end = datetime.now(timezone.utc)
    logger.info(
        "Converted %s (status=%s)",
        name,
        getattr(result.status, "value", result.status),
    )
    return ConversionOutput(result=result, start_date=start, end_time=end)


def convert_document_via_vlm(
    source: str | DocumentStream,
    *,
    preset: str = "granite_docling",
) -> ConversionOutput:
    """Convert a PDF with Docling's VLM pipeline (Granite-Docling by default).

    Uses the preset API (recommended). Engine is MLX on Apple Silicon, Transformers
    everywhere else (including the Linux Docker host).
    """
    name = _source_name(source)
    logger.info("Converting %s via VLM pipeline (preset=%s)", name, preset)

    engine_options = (
        MlxVlmEngineOptions()
        if platform.system() == "Darwin" and platform.machine() == "arm64"
        else TransformersVlmEngineOptions()
    )
    vlm_options = VlmConvertOptions.from_preset(
        preset,
        engine_options=engine_options,
    )
    repo_id = vlm_options.model_spec.get_repo_id(
        vlm_options.engine_options.engine_type
    )
    logger.info("VLM model: %s", repo_id)

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_cls=VlmPipeline,
                pipeline_options=VlmPipelineOptions(vlm_options=vlm_options),
            ),
        }
    )
    start = datetime.now(timezone.utc)
    result = converter.convert(source=source)
    end = datetime.now(timezone.utc)
    logger.info(
        "Converted %s via VLM (status=%s)",
        name,
        getattr(result.status, "value", result.status),
    )
    return ConversionOutput(result=result, start_date=start, end_time=end)


def get_default_modes(
    do_ocr: bool = True,
    do_table_structure: bool = True,
    do_cell_matching: bool = True,
    isTesseract: bool = True,
    cpu_only: bool = False,
    ocr_backend: str = "onnxruntime",
    layout_batch_size: int = 4,
    table_batch_size: int = 4,
    ocr_batch_size: int = 4,
    backend: Any = DoclingParseBackend,
    do_heading_hierarchy: bool = True,
) -> dict[Any, Any]:
    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = do_ocr
    pipeline_options.do_table_structure = do_table_structure
    pipeline_options.table_structure_options = TableStructureOptions(
        do_cell_matching=do_cell_matching
    )
    pipeline_options.generate_parsed_pages = True
    pipeline_options.layout_batch_size = layout_batch_size
    pipeline_options.table_batch_size = table_batch_size
    pipeline_options.ocr_batch_size = ocr_batch_size
    pipeline_options.heading_hierarchy_options = HeadingHierarchyOptions(
        enabled=do_heading_hierarchy
    )
    if isTesseract:
        pipeline_options.ocr_options = TesseractCliOcrOptions(lang=["eng"])
    else:
        pipeline_options.ocr_options = RapidOcrOptions(backend=ocr_backend)

    # One device for the whole pipeline: layout, table structure and OCR all follow it.
    device = AcceleratorDevice.CPU if cpu_only else AcceleratorDevice.AUTO
    pipeline_options.accelerator_options = AcceleratorOptions(device=device)

    return {
        InputFormat.PDF: PdfFormatOption(
            pipeline_options=pipeline_options,
            backend=backend,
        )
    }
