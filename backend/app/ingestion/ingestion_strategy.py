"""Chunking strategies a document can be processed with (F8).

A strategy is an extractor plus a chunker, chosen by INGESTION_CHUNKING_STRATEGY
when the document is processed and recorded with its text (document_texts.
chunking_strategy). Both live side by side; the baseline is never replaced.

  baseline     pypdf text (PdfTextExtractor) + FixedSizeCharChunker
  table_aware  pdfplumber tables as Markdown (TableAwarePdfExtractor) +
               TableSafeChunker; TXT and MD use the usual extractors
"""

from ingestion.ingestion_chunking import FixedSizeCharChunker, TableSafeChunker
from ingestion.ingestion_config_manager import ALLOWED_CHUNKING_STRATEGIES
from ingestion.ingestion_structure_analysis import STRATEGY_BASELINE, STRATEGY_TABLE_AWARE
from ingestion.ingestion_table_extraction import TableAwarePdfExtractor
from ingestion.ingestion_text_extraction import TextExtractionDispatcher

STRATEGIES = ALLOWED_CHUNKING_STRATEGIES


class ChunkingStrategy(object):
    """A named (extractor, chunker) pair."""

    def __init__(self, name, extractor, chunker):
        self.name = name
        self.extractor = extractor
        self.chunker = chunker


def build_strategy(name, config):
    """The strategy called name, with chunk sizes from config. ValueError for an unknown name."""
    if name == STRATEGY_BASELINE:
        return ChunkingStrategy(name, TextExtractionDispatcher(), FixedSizeCharChunker.from_config(config))
    if name == STRATEGY_TABLE_AWARE:
        dispatcher = TextExtractionDispatcher()
        dispatcher.register(".pdf", TableAwarePdfExtractor())
        return ChunkingStrategy(name, dispatcher, TableSafeChunker.from_config(config))
    raise ValueError("Unknown chunking strategy {0!r}; expected one of {1}".format(name, ", ".join(STRATEGIES)))
