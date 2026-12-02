"""FastAPI app for the knowledge hub: upload, status and inventory endpoints (F1).

Run from the repo root (one process only; see docs/SPEC.md, section 2):
    .venv\\Scripts\\python -m uvicorn api.api_app:create_app --factory --app-dir backend\\app

The app owns one in-memory job queue and one background worker thread. The
worker starts with the app and stops on shutdown. On startup, documents left
processing by a previous run are marked failed (their vectors removed), and
documents still queued in SQLite are enqueued again.

The worker embeds and indexes each document (F2). The embedder, the Chroma
vector index, the BM25 keyword index, the indexer and the retriever live on
app.state. POST /search (F3) returns the raw vector and keyword lists per KB
and the merged list.

POST /ask (F4) routes the question (agent_router.route), retrieves from the
routed KBs, merges with RRF and answers from the merged chunks with the LLM
(Gemini by default, created lazily so the app starts without a key).

POST /evaluate/answer (F11) scores one answer with the Judge Agent against the
full text of the chunks it cites.

Re-ranking (F7): with RERANK_ENABLED (default true), /ask and /search take the
RRF top RERANK_CANDIDATES (20), score them with the cross-encoder on
app.state.reranker and keep the best 10. The model loads on the first query,
like the embedder. If it fails, the RRF order is used and the response says so.

Operations (F12, F13): every /ask writes one query log row (tokens per LLM
call, latency, estimated cost) and returns its query_id; GET /usage reports
the totals. PATCH /kbs/{kb_id} enables or disables a KB: the router and
/search skip disabled KBs. /ask sources and GET /documents carry provenance
(source URL from MANIFEST.md, ingested_at, age_days, stale).
"""

import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import FastAPI, File, Form, Query, UploadFile
from pydantic import BaseModel, Field, StrictBool
from starlette.concurrency import run_in_threadpool

from agent import agent_router
from agent.agent_answer import NO_ANSWER_SENTENCE, answer_question, off_topic_answer
from agent.agent_config import AgentConfig, kb_descriptions, load_kb_infos
from agent.agent_llm import LlmError, LlmUnavailableError, UsageRecorder, build_llm
from api.api_errors import LLM_RETRY_AFTER_SECONDS, ApiError, install_error_handlers
from api.api_uploads import (
    RequestSizeLimitMiddleware,
    max_request_bytes,
    remove_upload_dir,
    sanitize_filename,
    save_upload,
    upload_path,
)
from evaluation.evaluation_judge import chunks_to_judge, judge_answer
from indexing.indexing_embedder import BgeSmallEmbedder
from indexing.indexing_keyword_index import BM25KeywordIndex
from indexing.indexing_service import DocumentIndexer
from indexing.indexing_vector_index import ChromaVectorIndex
from ingestion.ingestion_artifact_repository import SQLiteArtifactRepository
from ingestion.ingestion_config_manager import IngestionConfig
from ingestion.ingestion_error_model import (
    ERROR_DOCUMENT_BUSY,
    ERROR_INTERNAL_FAILURE,
    ERROR_LLM_UNAVAILABLE,
    ERROR_NOT_FOUND,
    ERROR_NOT_IMPLEMENTED,
    ERROR_VALIDATION_FAILED,
    build_ingestion_error,
)
from ingestion.ingestion_job_queue import IngestionJob, InMemoryIngestionJobQueue
from ingestion.ingestion_pipeline import DocumentProcessor
from ingestion.ingestion_status_constants import (
    INGESTION_STATUS_PROCESSING,
    INGESTION_STATUS_QUEUED,
    INGESTION_STATUSES,
)
from ingestion.ingestion_status_repository import (
    DEFAULT_DATABASE_PATH,
    DELETE_BUSY,
    DELETE_DELETED,
    SQLiteIngestionStatusRepository,
)
from ingestion.ingestion_status_service import IngestionStatusService
from ingestion.ingestion_upload_service import IngestionUploadService, UploadFileInput
from ingestion.ingestion_worker import start_background_worker
from operations.operations_config import OperationsConfig
from operations.operations_eval_summary import latest_eval
from operations.operations_kb_settings import SQLiteKbSettings
from operations.operations_prices import load_model_prices
from operations.operations_provenance import ManifestSourceUrls, document_provenance
from operations.operations_query_log import (
    OUTCOME_ALL_DISABLED,
    OUTCOME_ANSWERED,
    OUTCOME_LLM_ERROR,
    OUTCOME_LLM_UNAVAILABLE,
    OUTCOME_NO_ANSWER,
    OUTCOME_OFF_TOPIC,
    SQLiteQueryLog,
)
from operations.operations_usage import usage_report
from retrieval import retrieval_merge
from retrieval.retrieval_config import RetrievalConfig
from retrieval.retrieval_reranker import CrossEncoderReranker, rank_candidates
from retrieval.retrieval_retriever import SOURCE_KEYWORD, SOURCE_VECTOR, Retriever

LOGGER = logging.getLogger(__name__)

DOCUMENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")

# backend/instance/uploads/, next to the dev database (git-ignored).
DEFAULT_UPLOAD_DIR = os.path.join(os.path.dirname(DEFAULT_DATABASE_PATH), "uploads")
DEFAULT_WORKER_JOIN_TIMEOUT_SECONDS = 10.0
INTERRUPTED_REASON = "interrupted by server restart"

# Kept in the service-layer result for the worker, never sent to clients:
# it is an absolute local path.
PRIVATE_FILE_FIELDS = ("temp_file_path",)

# Bounds for POST /search, so a debug call can't ask for the whole KB.
MAX_SEARCH_TOP_K = 100
MAX_SEARCH_TOP_N = 100

# Merged chunks the answer step sees in POST /ask.
ASK_TOP_N = retrieval_merge.DEFAULT_TOP_N
# A route() result may name at most this many KBs (its contract).
MAX_ROUTED_KBS = 2
# POST /evaluate/answer: an answer from /ask is a few sentences; this only stops runaway bodies.
MAX_JUDGED_ANSWER_CHARS = 20000
# /ask's route_reason when every KB is disabled (F12): no LLM call, no retrieval.
ALL_KBS_DISABLED_REASON = "Every knowledge base is disabled, so nothing was searched."
PROVENANCE_FIELDS = ("source_url", "ingested_at", "age_days", "stale")


class SearchRequest(BaseModel):
    query: str = Field(..., max_length=2000)
    kb_ids: Optional[List[str]] = Field(None, description="KBs to search; omitted means every configured KB")
    top_k: Optional[int] = Field(None, ge=1, le=MAX_SEARCH_TOP_K, description="Hits per ranked list")
    top_n: int = Field(retrieval_merge.DEFAULT_TOP_N, ge=1, le=MAX_SEARCH_TOP_N, description="Merged hits")
    chunker: Optional[str] = Field(
        None, max_length=100,
        description="Search only this chunker's chunks; omitted means each document's own chunks (F8)",
    )
    rerank: Optional[bool] = Field(None, description="Re-rank the RRF results (F7); omitted means RERANK_ENABLED")


class AskRequest(BaseModel):
    question: str = Field(..., max_length=2000)


class JudgeSource(BaseModel):
    number: int = Field(..., ge=1, description="The answer's [n] for this chunk")
    chunk_id: str = Field(..., max_length=200)
    cited: bool = True


class EvaluateAnswerRequest(BaseModel):
    question: str = Field(..., max_length=2000)
    answer: str = Field(..., max_length=MAX_JUDGED_ANSWER_CHARS)
    sources: List[JudgeSource] = Field(default_factory=list, max_length=MAX_SEARCH_TOP_N)
    expected_answer: Optional[str] = Field(None, max_length=MAX_JUDGED_ANSWER_CHARS,
                                           description="A reference answer (the eval set's); relevancy only")
    query_id: Optional[int] = Field(None, ge=1, description="The /ask's query_id; its log row gets the judge's "
                                                            "tokens and cost (F12)")


class KbUpdateRequest(BaseModel):
    enabled: StrictBool = Field(..., description="false: the router and /search skip this KB (F12)")


def create_app(config=None, status_repository=None, artifact_repository=None, upload_dir=None,
               worker_join_timeout=DEFAULT_WORKER_JOIN_TIMEOUT_SECONDS, embedder=None, vector_index=None,
               keyword_index=None, retrieval_config=None, llm=None, agent_config=None, kb_infos=None,
               reranker=None, operations_config=None, model_prices=None, query_log=None, kb_settings=None,
               now=None):
    """Build the API. Every argument is injectable so tests can use a temp DB, upload dir and indexes.

    The artifact repository defaults to the status repository's database file,
    and the Chroma directory to chroma/ beside that file
    (backend/instance/chroma/ for the dev DB). The embedder defaults to
    bge-small, which loads on the first document or search, not at startup.
    The LLM defaults to the LLM_PROVIDER provider (no call until the first
    /ask), and kb_infos to the KB descriptions file; a configured KB without
    a description is a ValueError. The reranker defaults to the cross-encoder,
    which loads on the first re-ranked query (F7).

    F12/F13: model prices default to config/model_prices.json (a bad file is
    a ValueError); the query log and the KB enable/disable flags live in the
    status repository's database file (new tables, created if missing). now
    returns the current time as an aware local datetime (tests fix it).
    """
    config = config if config is not None else IngestionConfig()
    retrieval_config = retrieval_config if retrieval_config is not None else RetrievalConfig()
    agent_config = agent_config if agent_config is not None else AgentConfig()
    kb_infos = (
        kb_infos if kb_infos is not None
        else load_kb_infos(agent_config.kb_descriptions_path, config.allowed_kb_ids)
    )
    llm = llm if llm is not None else build_llm(agent_config)
    kb_names = {kb_id: info.name for kb_id, info in kb_infos.items()}
    status_repository = (
        status_repository if status_repository is not None else SQLiteIngestionStatusRepository()
    )
    artifact_repository = (
        artifact_repository if artifact_repository is not None
        else SQLiteArtifactRepository(status_repository.database_path)
    )
    embedder = embedder if embedder is not None else BgeSmallEmbedder()
    vector_index = (
        vector_index if vector_index is not None
        else ChromaVectorIndex.persistent(os.path.join(os.path.dirname(status_repository.database_path), "chroma"))
    )
    keyword_index = keyword_index if keyword_index is not None else BM25KeywordIndex(artifact_repository)
    indexer = DocumentIndexer(embedder, vector_index, keyword_index)
    retriever = Retriever(embedder, vector_index, keyword_index, artifact_repository, top_k=retrieval_config.top_k)
    reranker = reranker if reranker is not None else CrossEncoderReranker()
    operations_config = operations_config if operations_config is not None else OperationsConfig()
    model_prices = model_prices if model_prices is not None else load_model_prices(operations_config.model_prices_path)
    query_log = query_log if query_log is not None else SQLiteQueryLog(status_repository.database_path, model_prices)
    kb_settings = kb_settings if kb_settings is not None else SQLiteKbSettings(status_repository.database_path)
    now = now if now is not None else _local_now
    source_urls = ManifestSourceUrls(operations_config.manifest_path)
    upload_root = os.path.abspath(upload_dir if upload_dir is not None else DEFAULT_UPLOAD_DIR)
    os.makedirs(upload_root, exist_ok=True)

    upload_service = IngestionUploadService(config=config, status_repository=status_repository)
    status_service = IngestionStatusService(status_repository)
    job_queue = InMemoryIngestionJobQueue()

    def _clean_up_deleted_document(kb_id, document_id):
        """Steps 2-4 of a delete; each runs even if an earlier one fails. Returns the names of failed steps."""
        failed = []
        for name, step in (
            ("vectors", lambda: vector_index.delete_document(kb_id, document_id)),
            ("keyword index", lambda: keyword_index.invalidate(kb_id)),
            ("stored file", lambda: remove_upload_dir(upload_root, document_id)),
        ):
            try:
                step()
            except Exception:
                LOGGER.exception("Delete %s: cleanup of %s failed", document_id, name)
                failed.append(name)
        return failed

    def _with_provenance(documents):
        """Add source_url, ingested_at, age_days and stale (F13) to status dicts."""
        moment = now()
        for document in documents:
            document.update(document_provenance(document, source_urls, moment, operations_config.stale_days))
        return documents

    def _source_provenance(sources):
        """The F13 fields for /ask sources, looked up once per document; null if the document is gone."""
        found = {}
        for source in sources:
            document_id = source["document_id"]
            if document_id not in found:
                record = status_service.get_document_status(document_id)
                found[document_id] = (_with_provenance([record])[0] if record is not None
                                      else dict.fromkeys(PROVENANCE_FIELDS))
            source.update({field: found[document_id].get(field) for field in PROVENANCE_FIELDS})
        return sources

    def _kb_entry(kb_id, counts, enabled):
        kb_counts = counts.get(kb_id, {})
        by_status = {status: kb_counts.get(status, 0) for status in INGESTION_STATUSES}
        info = kb_infos[kb_id]
        return {"kb_id": kb_id, "name": info.name, "description": info.description, "enabled": enabled,
                "counts": by_status, "total": sum(by_status.values())}

    def _log_ask(question, kb_ids, outcome, recorder, rerank_info, started):
        """Write the query log row; a logging failure is logged and gives None, never a failed /ask."""
        try:
            return query_log.record_ask(
                question, kb_ids, outcome, recorder.usage()["calls"],
                rerank_latency_ms=(rerank_info or {}).get("latency_ms"),
                total_latency_ms=round((time.perf_counter() - started) * 1000.0, 1))
        except Exception:
            LOGGER.exception("Could not write the query log row for /ask")
            return None

    @asynccontextmanager
    async def lifespan(app):
        interrupted = _fail_interrupted_documents(status_repository, vector_index)
        if interrupted:
            LOGGER.warning("Marked %d document(s) failed: still processing when the server stopped", interrupted)
        requeued = _requeue_queued_documents(status_repository, job_queue)
        if requeued:
            LOGGER.info("Re-enqueued %d document(s) still queued from a previous run", requeued)
        processor = DocumentProcessor(status_repository, artifact_repository, config=config, indexer=indexer)

        def refresh_keyword_index(job, _status):
            # BM25 only covers documents in success, so a finished document
            # becomes keyword-searchable on the next query.
            document = status_repository.get_document(job.document_id)
            if document is not None:
                keyword_index.invalidate(document["kb_id"])

        thread, stop_event = start_background_worker(
            job_queue, processor, status_repository=status_repository, on_finished=refresh_keyword_index,
        )
        app.state.worker_thread = thread
        try:
            yield
        finally:
            # The worker finishes the job in progress; jobs not yet picked up stay
            # queued in SQLite and are re-enqueued on the next start.
            stop_event.set()
            await run_in_threadpool(thread.join, worker_join_timeout)
            if thread.is_alive():
                LOGGER.warning("Ingestion worker did not stop within %.1f s", worker_join_timeout)

    app = FastAPI(title="AI Knowledge Hub API", version="0.1.0", lifespan=lifespan)
    app.state.config = config
    app.state.status_repository = status_repository
    app.state.artifact_repository = artifact_repository
    app.state.embedder = embedder
    app.state.vector_index = vector_index
    app.state.keyword_index = keyword_index
    app.state.indexer = indexer
    app.state.retrieval_config = retrieval_config
    app.state.retriever = retriever
    app.state.reranker = reranker
    app.state.agent_config = agent_config
    app.state.kb_infos = kb_infos
    app.state.llm = llm
    app.state.operations_config = operations_config
    app.state.model_prices = model_prices
    app.state.query_log = query_log
    app.state.kb_settings = kb_settings
    app.state.upload_dir = upload_root
    app.state.job_queue = job_queue
    app.state.worker_thread = None
    install_error_handlers(app)
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=max_request_bytes(config))

    @app.post("/documents", status_code=202)
    async def upload_documents(kb_id: str = Form(...), files: List[UploadFile] = File(...)):
        """Store and register one or more files for one KB; enqueue every accepted file.

        Returns 202 with per-file accepted/rejected results whenever the request
        itself is valid, even if every file was rejected. Request-level problems
        (unknown KB, too many files) return the canonical error instead.
        """
        upload_timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        document_ids = []
        try:
            inputs = []
            for upload in files:
                document_id = IngestionUploadService.new_document_id()
                file_name = sanitize_filename(upload.filename)
                destination = upload_path(upload_root, document_id, file_name)
                document_ids.append(document_id)
                size, too_large = await save_upload(upload, destination, config.max_file_size_bytes)
                if too_large and upload.size is not None:
                    size = max(size, upload.size)
                inputs.append(UploadFileInput(
                    file_name, size, upload_timestamp,
                    temp_file_path=None if too_large else destination,
                    document_id=document_id,
                ))
            response = await run_in_threadpool(upload_service.create_upload_request, inputs, kb_id)
        except BaseException:
            for document_id in document_ids:
                remove_upload_dir(upload_root, document_id)
            raise

        if not response["files"]:
            for document_id in document_ids:
                remove_upload_dir(upload_root, document_id)
            raise ApiError(response["errors"][0])

        # One result per input, in order (the service appends one entry per file).
        for entry, file_input in zip(response["files"], inputs):
            if entry["status"] == "accepted":
                job_queue.enqueue(IngestionJob(entry["document_id"], entry["temp_file_path"], entry["metadata"]))
            else:
                remove_upload_dir(upload_root, file_input.document_id)
        return _public_upload_response(response)

    @app.get("/documents")
    def list_documents(kb_id: Optional[str] = None):
        """Inventory, newest first, optionally for one KB. Same fields as GET /documents/{id}, no history."""
        if kb_id is not None:
            kb_id, kb_error = upload_service.resolve_kb_id(kb_id)
            if kb_error is not None:
                raise ApiError(kb_error)
        return {"documents": _with_provenance(
            _with_strategies(artifact_repository, status_service.list_documents(kb_id)))}

    # Registered before /documents/{document_id}, so "status" is not taken as an ID.
    @app.get("/documents/status")
    def batch_status(document_id: List[str] = Query(...)):
        """Batch status for repeated ?document_id= values; unknown IDs are listed, not errors."""
        try:
            return status_service.get_batch_status(document_id)
        except ValueError as exc:
            raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED, details=str(exc), field="document_id"))

    @app.get("/documents/{document_id}")
    def get_document(document_id: str):
        """Status, history, failure_code and failure_reason for one document."""
        try:
            status = status_service.get_document_status(document_id)
        except ValueError as exc:
            raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED, details=str(exc), field="document_id"))
        if status is None:
            raise ApiError(build_ingestion_error(
                ERROR_NOT_FOUND, details="Unknown document: {0}".format(document_id), field="document_id",
            ))
        return _with_provenance(_with_strategies(artifact_repository, [status]))[0]

    @app.delete("/kbs/{kb_id}/documents/{document_id}")
    async def delete_document(kb_id: str, document_id: str):
        """Hard-delete a document: SQLite rows first (the source of truth), then Chroma, BM25 and the stored file.

        404 for an unknown document, or one that belongs to another KB (nothing
        is touched then). 409 document_busy while it is queued or processing.
        An ID that exists in no KB is a true orphan: its leftover vectors and
        upload are cleaned up before the 404, so a repeated delete finishes an
        interrupted one. Every cleanup step is safe to re-run.
        """
        kb_id, kb_error = upload_service.resolve_kb_id(kb_id)
        if kb_error is not None:
            raise ApiError(kb_error)
        # The ID names a directory under the upload root, so only the generated shape (doc-<hex>) is accepted.
        if not DOCUMENT_ID_PATTERN.match(document_id):
            raise ApiError(build_ingestion_error(
                ERROR_VALIDATION_FAILED, details="document_id has an invalid format", field="document_id"))
        not_found = build_ingestion_error(
            ERROR_NOT_FOUND, details="Unknown document in {0}: {1}".format(kb_id, document_id), field="document_id")
        record = await run_in_threadpool(status_repository.get_document, document_id)
        if record is not None and record["kb_id"] != kb_id:
            raise ApiError(not_found)
        if record is not None:
            outcome = await run_in_threadpool(status_repository.delete_document, document_id)
            if outcome == DELETE_BUSY:
                raise ApiError(build_ingestion_error(
                    ERROR_DOCUMENT_BUSY, details="Document {0} is still queued or processing".format(document_id),
                    field="document_id"))
        failed_steps = await run_in_threadpool(_clean_up_deleted_document, kb_id, document_id)
        if failed_steps:
            raise ApiError(build_ingestion_error(
                ERROR_INTERNAL_FAILURE,
                details="The document record was deleted, but cleanup failed for: {0}. Delete it again to retry."
                        .format(", ".join(failed_steps))))
        if record is None or outcome != DELETE_DELETED:
            raise ApiError(not_found)
        return {"document_id": document_id, "kb_id": kb_id, "deleted": True}

    @app.get("/kbs")
    def list_kbs():
        """Configured KBs in config order: name, description, enabled (F12) and document counts per state."""
        counts = status_repository.count_documents_by_kb_and_status()
        enabled = kb_settings.enabled_map(config.allowed_kb_ids)
        return {"kbs": [_kb_entry(kb_id, counts, enabled[kb_id]) for kb_id in config.allowed_kb_ids]}

    @app.patch("/kbs/{kb_id}")
    def update_kb(kb_id: str, request: KbUpdateRequest):
        """Enable or disable a KB (F12). A disabled KB keeps its documents and takes uploads, but the router
        and /search skip it. Returns the KB as GET /kbs lists it. 400 unknown_kb for a KB that isn't configured.
        """
        kb_id, kb_error = upload_service.resolve_kb_id(kb_id)
        if kb_error is not None:
            raise ApiError(kb_error)
        kb_settings.set_enabled(kb_id, request.enabled)
        LOGGER.info("KB %s %s", kb_id, "enabled" if request.enabled else "disabled")
        counts = status_repository.count_documents_by_kb_and_status()
        return _kb_entry(kb_id, counts, kb_settings.enabled_map([kb_id])[kb_id])

    @app.post("/search")
    def search(request: SearchRequest):
        """Retrieval evidence: per KB, the raw vector and keyword lists, the RRF list and the re-ranked list.

        A debug endpoint (no LLM). "merged" is merge_ranked_lists over every
        KB's two lists, in RRF order: top_n hits, or max(top_n,
        RERANK_CANDIDATES) when re-ranking, so every candidate shows. With
        re-ranking (request "rerank", default RERANK_ENABLED), "reranked" is the
        best top_n candidates by cross-encoder score, each with rrf_rank,
        rerank_score and rerank_rank; "rerank" says what happened. If the merge
        fails or is not implemented yet, "merged" and "reranked" are null,
        "merge_error" holds the canonical error, and the raw lists are still
        returned.

        Disabled KBs (F12) are skipped, whether named in kb_ids or taken by
        default, and listed in skipped_kb_ids; with none left, the lists are
        empty and nothing is searched.
        """
        query = request.query.strip()
        if not query:
            raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED, details="query must not be blank",
                                                 field="query"))
        if request.kb_ids is None:
            kb_ids = list(config.allowed_kb_ids)
        elif not request.kb_ids:
            raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED, details="kb_ids must not be empty",
                                                 field="kb_ids"))
        else:
            kb_ids = []
            for raw_kb_id in request.kb_ids:
                kb_id, kb_error = upload_service.resolve_kb_id(raw_kb_id)
                if kb_error is not None:
                    raise ApiError(dict(kb_error, field="kb_ids"))
                if kb_id not in kb_ids:
                    kb_ids.append(kb_id)
        enabled = kb_settings.enabled_map(kb_ids)
        skipped_kb_ids = [kb_id for kb_id in kb_ids if not enabled[kb_id]]
        kb_ids = [kb_id for kb_id in kb_ids if enabled[kb_id]]
        top_k = request.top_k if request.top_k is not None else retrieval_config.top_k
        rerank_enabled = request.rerank if request.rerank is not None else retrieval_config.rerank_enabled

        results = retriever.retrieve_many(kb_ids, query, chunker=request.chunker, top_k=top_k) if kb_ids else {}
        ranked_lists = []
        for kb_id in kb_ids:
            ranked_lists.append(results[kb_id][SOURCE_VECTOR])
            ranked_lists.append(results[kb_id][SOURCE_KEYWORD])
        merged, merge_error, reranked = None, None, None
        try:
            merged = retrieval_merge.merge_ranked_lists(
                ranked_lists, top_n=_candidate_count(request.top_n, rerank_enabled, retrieval_config))
        except NotImplementedError:
            merge_error = build_ingestion_error(
                ERROR_NOT_IMPLEMENTED, details="merge_ranked_lists (RRF) is not implemented yet")
        except Exception:
            LOGGER.exception("merge_ranked_lists failed for /search")
            merge_error = build_ingestion_error(ERROR_INTERNAL_FAILURE, details="merge_ranked_lists failed")
        if merge_error is not None:
            merge_error.setdefault("details", None)
        hits, rerank_info = rank_candidates(reranker, rerank_enabled, query, merged or [], request.top_n)
        if rerank_info["applied"]:
            reranked = hits
        return {
            "query": query, "kb_ids": kb_ids, "skipped_kb_ids": skipped_kb_ids, "chunker": request.chunker,
            "top_k": top_k, "top_n": request.top_n,
            "results": results, "merged": merged, "merge_error": merge_error, "reranked": reranked,
            "rerank": rerank_info,
        }

    @app.post("/ask")
    def ask(request: AskRequest):
        """Route the question, retrieve from the routed KBs, merge, re-rank, and answer from those chunks only.

        RRF keeps RERANK_CANDIDATES hits, the cross-encoder keeps the best
        ASK_TOP_N (F7; with RERANK_ENABLED off, the RRF top ASK_TOP_N). Each
        source carries rrf_rank and rerank_score; "rerank" says what happened.
        An off-topic question (no KB routed) gets a reply listing what the KBs
        cover, with no retrieval and no answer call. 501 not_implemented until
        route() exists; 503 llm_unavailable when the LLM stays rate-limited.
        Token usage covers every LLM call of the request.

        F12: only enabled KBs are offered to the router (and listed in the
        off-topic reply); with every KB disabled, the no-answer reply comes back
        without an LLM call (all_kbs_disabled true). Every /ask that gets as far
        as the LLM (and one blocked by disabled KBs) writes a query log row; its
        query_id is returned (null if logging failed). F13: each source carries
        source_url, ingested_at, age_days and stale.
        """
        question = request.question.strip()
        if not question:
            raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED, details="question must not be blank",
                                                 field="question"))
        started = time.perf_counter()
        enabled_kb_ids = kb_settings.enabled_kb_ids(config.allowed_kb_ids)
        disabled_kb_ids = [kb_id for kb_id in config.allowed_kb_ids if kb_id not in enabled_kb_ids]
        enabled_infos = {kb_id: kb_infos[kb_id] for kb_id in enabled_kb_ids}
        rerank_enabled = retrieval_config.rerank_enabled
        recorder = UsageRecorder(llm)
        kb_ids, rerank_info = [], None
        try:
            if not enabled_kb_ids:
                reason, fallback = ALL_KBS_DISABLED_REASON, False
                _hits, rerank_info = rank_candidates(reranker, rerank_enabled, question, [], ASK_TOP_N)
                answer = {"answer": NO_ANSWER_SENTENCE, "no_answer": True, "sources": []}
                outcome = OUTCOME_ALL_DISABLED
            else:
                recorder.step = "route"
                try:
                    routing = agent_router.route(question, kb_descriptions(enabled_infos), recorder,
                                                 thinking=agent_config.router_thinking)
                except NotImplementedError:
                    raise ApiError(build_ingestion_error(
                        ERROR_NOT_IMPLEMENTED, details="route() (query routing) is not implemented yet"))
                kb_ids, reason, fallback = _checked_routing(routing, enabled_kb_ids)
                if kb_ids:
                    results = retriever.retrieve_many(kb_ids, question)
                    ranked_lists = []
                    for kb_id in kb_ids:
                        ranked_lists.append(results[kb_id][SOURCE_VECTOR])
                        ranked_lists.append(results[kb_id][SOURCE_KEYWORD])
                    merged = retrieval_merge.merge_ranked_lists(
                        ranked_lists, top_n=_candidate_count(ASK_TOP_N, rerank_enabled, retrieval_config))
                    hits, rerank_info = rank_candidates(reranker, rerank_enabled, question, merged, ASK_TOP_N)
                    recorder.step = "answer"
                    answer = answer_question(question, hits, recorder, kb_names,
                                             thinking=agent_config.answer_thinking)
                    outcome = OUTCOME_NO_ANSWER if answer["no_answer"] else OUTCOME_ANSWERED
                else:
                    _hits, rerank_info = rank_candidates(reranker, rerank_enabled, question, [], ASK_TOP_N)
                    answer = {"answer": off_topic_answer(enabled_infos), "no_answer": True, "sources": []}
                    outcome = OUTCOME_NO_ANSWER if fallback else OUTCOME_OFF_TOPIC
        except LlmUnavailableError as exc:
            LOGGER.warning("LLM unavailable during /ask (%s step): %s", recorder.step, exc)
            _log_ask(question, kb_ids, OUTCOME_LLM_UNAVAILABLE, recorder, rerank_info, started)
            raise ApiError(build_ingestion_error(ERROR_LLM_UNAVAILABLE, details=str(exc)),
                           headers={"Retry-After": str(LLM_RETRY_AFTER_SECONDS)})
        except LlmError as exc:
            LOGGER.error("LLM call failed during /ask (%s step): %s", recorder.step, exc)
            _log_ask(question, kb_ids, OUTCOME_LLM_ERROR, recorder, rerank_info, started)
            raise ApiError(build_ingestion_error(ERROR_INTERNAL_FAILURE, details="The language model call failed"))
        query_id = _log_ask(question, kb_ids, outcome, recorder, rerank_info, started)
        return {
            "question": question,
            "answer": answer["answer"],
            "no_answer": answer["no_answer"],
            "off_topic": bool(enabled_kb_ids) and not kb_ids and not fallback,
            "all_kbs_disabled": not enabled_kb_ids,
            "sources": _source_provenance(answer["sources"]),
            "kb_ids": kb_ids,
            "disabled_kb_ids": disabled_kb_ids,
            "route_reason": reason,
            "routing_fallback": fallback,
            "rerank": rerank_info,
            "usage": recorder.usage(),
            "query_id": query_id,
        }

    @app.post("/evaluate/answer")
    def evaluate_answer(request: EvaluateAnswerRequest):
        """Judge one answer (F11): Faithfulness and Answer Relevancy, 1-5, with a one-line reason.

        sources are the /ask sources (number, chunk_id, cited). The answer is
        judged against the full text of the cited chunks, or of every given
        chunk if none is cited; chunk IDs that no longer exist (a deleted
        document) are listed in missing_chunk_ids. An unusable judge reply,
        even after one retry, is a 200 with judge_error set and null scores.
        503 llm_unavailable when the LLM stays rate-limited.

        F12: the judge's tokens and cost go into the query log: onto the /ask
        row named by query_id, or a row of their own (kind "judge") without
        one or for an unknown id. query_id in the response is that row.
        """
        question, answer = request.question.strip(), request.answer.strip()
        for field, value in (("question", question), ("answer", answer)):
            if not value:
                raise ApiError(build_ingestion_error(ERROR_VALIDATION_FAILED,
                                                     details="{0} must not be blank".format(field), field=field))
        selected = chunks_to_judge([source.model_dump() for source in request.sources])
        found = artifact_repository.get_chunk_hits([source["chunk_id"] for source in selected])
        chunks, missing = [], []
        for source in selected:
            hit = found.get(source["chunk_id"])
            if hit is None:
                missing.append(source["chunk_id"])
                continue
            chunks.append({"number": source["number"], "chunk_id": source["chunk_id"], "text": hit["text"],
                           "document": hit.get("original_filename"), "page_start": hit.get("page_start"),
                           "page_end": hit.get("page_end")})
        recorder = UsageRecorder(llm)
        recorder.step = "judge"
        started = time.perf_counter()
        try:
            verdict = judge_answer(question, answer, chunks, recorder, expected_answer=request.expected_answer,
                                   thinking=agent_config.judge_thinking)
        except LlmUnavailableError as exc:
            LOGGER.warning("LLM unavailable during /evaluate/answer: %s", exc)
            raise ApiError(build_ingestion_error(ERROR_LLM_UNAVAILABLE, details=str(exc)),
                           headers={"Retry-After": str(LLM_RETRY_AFTER_SECONDS)})
        except LlmError as exc:
            LOGGER.error("LLM call failed during /evaluate/answer: %s", exc)
            raise ApiError(build_ingestion_error(ERROR_INTERNAL_FAILURE, details="The language model call failed"))
        logged_query_id = _log_judge(request.query_id, question, recorder, started)
        return dict(verdict, judged_chunk_ids=[chunk["chunk_id"] for chunk in chunks],
                    missing_chunk_ids=missing, usage=recorder.usage(), query_id=logged_query_id)

    def _log_judge(query_id, question, recorder, started):
        """Add the judge calls to the /ask row, or log them on their own; None if logging failed."""
        calls = recorder.usage()["calls"]
        try:
            if query_id is not None and query_log.add_judge_calls(query_id, calls):
                return query_id
            return query_log.record_judge(question, calls,
                                          total_latency_ms=round((time.perf_counter() - started) * 1000.0, 1))
        except Exception:
            LOGGER.exception("Could not write the query log row for /evaluate/answer")
            return None

    @app.get("/usage")
    def usage():
        """Tokens, estimated cost, query count and latency for today and all time, in total and per KB (F12).

        Also: ingestion figures per KB (documents and chunks in success; 0 model
        tokens, since embeddings and re-ranking are local), the newest query log
        rows, the model prices with their source and date, and the latest eval
        quality numbers to read the cost against (null when there are none).
        """
        operations = operations_config
        return usage_report(
            query_log, kb_infos, kb_settings.enabled_map(config.allowed_kb_ids),
            artifact_repository.count_success_by_kb(), model_prices, now(),
            latest_eval=latest_eval(operations.eval_runs_dir, operations.eval_set_path, operations.progress_path,
                                    model_prices),
        )

    return app


def _local_now():
    """The current time as an aware datetime in the machine's time zone ("today" in GET /usage)."""
    return datetime.now().astimezone()


def _candidate_count(top_n, rerank_enabled, retrieval_config):
    """How many RRF hits to keep: top_n, or max(top_n, RERANK_CANDIDATES) for the cross-encoder to choose from."""
    if not rerank_enabled:
        return top_n
    return max(top_n, retrieval_config.rerank_candidates)


def _checked_routing(routing, routable_kb_ids):
    """(kb_ids, reason, fallback) from a route() result; a result that breaks its contract is a logged 500.

    routable_kb_ids are the KBs offered to the router (the enabled ones, F12).
    At most MAX_ROUTED_KBS, except for a fallback, which searches every
    routable KB, however many there are (the 3+ KB fix, F12).
    """
    problem = None
    if not isinstance(routing, dict):
        problem = "not a dict"
    else:
        kb_ids, reason, fallback = routing.get("kb_ids"), routing.get("reason"), routing.get("fallback")
        if not isinstance(kb_ids, list) or not all(isinstance(kb_id, str) for kb_id in kb_ids):
            problem = "kb_ids is not a list of strings"
        elif not isinstance(reason, str):
            problem = "reason is not a string"
        elif not isinstance(fallback, bool):
            problem = "fallback is not a bool"
        elif len(set(kb_ids)) != len(kb_ids):
            problem = "kb_ids has duplicates"
        elif any(kb_id not in routable_kb_ids for kb_id in kb_ids):
            problem = "kb_ids names a KB that is not configured or is disabled"
        elif len(kb_ids) > MAX_ROUTED_KBS and not fallback:
            problem = "kb_ids has more than {0} entries".format(MAX_ROUTED_KBS)
    if problem is not None:
        LOGGER.error("route() broke its contract (%s): %r", problem, routing)
        raise ApiError(build_ingestion_error(ERROR_INTERNAL_FAILURE,
                                             details="route() returned an invalid result: " + problem))
    return list(kb_ids), reason, fallback


def _public_upload_response(response):
    """The upload service response without fields that expose local paths."""
    public = dict(response)
    public["files"] = [
        {key: value for key, value in entry.items() if key not in PRIVATE_FILE_FIELDS}
        for entry in response["files"]
    ]
    return public


STRUCTURE_FIELDS = ("page_count", "table_count", "table_char_share", "heading_density", "avg_line_length")


def _with_strategies(artifact_repository, documents):
    """Add the F8 applied strategy and the F9 recommendation to status dicts (null until processed).

    Fields: chunking_strategy, recommended_strategy, recommendation_reason,
    structure {page_count, table_count, table_char_share, heading_density,
    avg_line_length}, chunk_count, table_chunk_count.
    """
    stored = artifact_repository.get_document_strategies([document["document_id"] for document in documents])
    for document in documents:
        entry = stored.get(document["document_id"]) or {}
        analysis = entry.get("structure") or {}
        document["chunking_strategy"] = entry.get("chunking_strategy")
        document["recommended_strategy"] = analysis.get("recommended_strategy")
        document["recommendation_reason"] = analysis.get("reason")
        document["structure"] = (
            {field: analysis.get(field) for field in STRUCTURE_FIELDS}
            if any(field in analysis for field in STRUCTURE_FIELDS) else None
        )
        document["chunk_count"] = entry.get("chunk_count")
        document["table_chunk_count"] = entry.get("table_chunk_count")
    return documents


def _fail_interrupted_documents(status_repository, vector_index):
    """Mark documents left processing by a previous run failed and drop their vectors; return how many.

    The in-memory queue lost their jobs, and the lifecycle has no way back to
    queued. Re-uploading the file processes it again.
    """
    count = 0
    for record in status_repository.list_documents():
        if record["ingestion_status"] != INGESTION_STATUS_PROCESSING:
            continue
        status_repository.mark_failed(record["document_id"], INTERRUPTED_REASON, ERROR_INTERNAL_FAILURE)
        try:
            vector_index.delete_document(record["kb_id"], record["document_id"])
        except Exception:
            LOGGER.exception("Could not remove vectors of interrupted document %s", record["document_id"])
        count += 1
    return count


def _requeue_queued_documents(status_repository, job_queue):
    """Enqueue every document still queued in SQLite, oldest first; return how many."""
    count = 0
    for record in reversed(status_repository.list_documents()):
        if record["ingestion_status"] != INGESTION_STATUS_QUEUED:
            continue
        if not record.get("temp_file_path"):
            LOGGER.warning("Queued document %s has no stored file; not re-enqueued", record["document_id"])
            continue
        job_queue.enqueue(IngestionJob(record["document_id"], record["temp_file_path"], record["metadata"]))
        count += 1
    return count
