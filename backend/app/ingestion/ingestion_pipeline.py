"""Document processing for the worker: extract, analyze, chunk, persist, embed and index (task 8.3, F2, F8, F9)."""

import logging

from ingestion.ingestion_config_manager import IngestionConfig
from ingestion.ingestion_metadata_contract import META_FILE_TYPE, META_KB_ID, META_ORIGINAL_FILENAME
from ingestion.ingestion_strategy import ChunkingStrategy, build_strategy
from ingestion.ingestion_structure_analysis import STRATEGY_BASELINE, StructureAnalyzer
from ingestion.ingestion_text_extraction import TextExtractionDispatcher

LOGGER = logging.getLogger(__name__)


class DocumentProcessor(object):
    """Callable passed to run_worker as process_job.

    Returns normally on success, after the chunks are persisted and indexed;
    only then does the worker mark the document success. Raises on any stage
    failure; stage errors carry a canonical error_code, which run_worker
    stores with the failure. Reprocessing a document replaces its text,
    chunks and vectors (no duplicates).

    The chunking strategy (F8) comes from config.chunking_strategy unless
    strategy names one; it is recorded with the document's text. Passing
    extractor and/or chunker builds a custom strategy (tests do this), recorded
    under strategy (default "baseline"). After extraction the structure
    analyzer (F9) recommends a strategy; a failing analysis is recorded, never
    fails the document.

    indexer is an indexing.indexing_service.DocumentIndexer (or a stand-in
    with the same index_document method).
    """

    def __init__(self, status_repository, artifact_repository, extractor=None, chunker=None,
                 config=None, *, indexer, strategy=None, analyzer=None):
        self.status_repository = status_repository
        self.artifact_repository = artifact_repository
        config = config or IngestionConfig()
        if extractor is not None or chunker is not None:
            name = strategy or STRATEGY_BASELINE
            default = build_strategy(STRATEGY_BASELINE, config)
            self.strategy = ChunkingStrategy(
                name,
                extractor if extractor is not None else TextExtractionDispatcher(),
                chunker if chunker is not None else default.chunker,
            )
        else:
            self.strategy = build_strategy(strategy or config.chunking_strategy, config)
        self.extractor = self.strategy.extractor
        self.chunker = self.strategy.chunker
        self.analyzer = analyzer if analyzer is not None else StructureAnalyzer()
        self.indexer = indexer

    def _analyze(self, job, file_type, full_text, metadata):
        try:
            return self.analyzer.analyze(job.temp_file_path, file_type, full_text, metadata)
        except Exception as exc:  # the recommendation is advice; never fail a document over it
            LOGGER.warning("Structure analysis failed for %s: %s", job.document_id, exc)
            return {
                "recommended_strategy": None,
                "reason": "Structure analysis failed: {0}: {1}".format(type(exc).__name__, exc),
            }

    def __call__(self, job):
        document = self.status_repository.get_document(job.document_id)
        if document is None:
            raise KeyError("Unknown document: {0}".format(job.document_id))
        kb_id = document["kb_id"]
        file_type = document["metadata"][META_FILE_TYPE]

        extracted = self.extractor.extract_text(job.temp_file_path, file_type)
        full_text = extracted["full_text"]
        extraction_metadata = extracted.get("metadata") or {}
        structure = self._analyze(job, file_type, full_text, extraction_metadata)

        chunk_metadata = dict(extraction_metadata)
        chunk_metadata.update({
            "document_id": job.document_id,
            META_KB_ID: kb_id,
            META_ORIGINAL_FILENAME: document["metadata"].get(META_ORIGINAL_FILENAME),
        })
        chunks = self.chunker.iter_chunks(full_text, chunk_metadata)

        saved = self.artifact_repository.save_document_artifacts(
            job.document_id, kb_id, full_text, extraction_metadata, self.chunker.name, chunks,
            chunking_strategy=self.strategy.name, structure=structure,
        )
        # The chunk generator is consumed by now; index what SQLite actually holds.
        persisted = self.artifact_repository.get_chunks(job.document_id, self.chunker.name)
        self.indexer.index_document(document, self.chunker.name, persisted)
        return saved
