"""ApiClient against httpx.MockTransport: success paths and every failure kind."""

import json
import os
import sys
import unittest

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui_api_client import (
    KIND_API,
    KIND_BUSY,
    KIND_CONNECTION,
    KIND_TIMEOUT,
    ApiClient,
    ApiClientError,
)

BASE_URL = "http://api.test"


def client_with(handler):
    return ApiClient(BASE_URL + "/", transport=httpx.MockTransport(handler))


def canonical(status_code, code, message, details=None, headers=None):
    body = {"code": code, "message": message, "details": details}
    return httpx.Response(status_code, json=body, headers=headers)


class ApiClientSuccessTest(unittest.TestCase):
    def test_list_kbs_returns_the_kbs_list(self):
        seen = []

        def handler(request):
            seen.append((request.method, str(request.url)))
            return httpx.Response(200, json={"kbs": [{"kb_id": "it_policies"}]})

        self.assertEqual(client_with(handler).list_kbs(), [{"kb_id": "it_policies"}])
        self.assertEqual(seen, [("GET", BASE_URL + "/kbs")])

    def test_list_documents_filters_by_kb(self):
        seen = []

        def handler(request):
            seen.append(request.url.params.get("kb_id"))
            return httpx.Response(200, json={"documents": []})

        self.assertEqual(client_with(handler).list_documents("hw_datasheets"), [])
        self.assertEqual(seen, ["hw_datasheets"])

    def test_document_statuses_repeats_document_id(self):
        seen = []

        def handler(request):
            seen.append((request.url.path, request.url.params.get_list("document_id")))
            return httpx.Response(200, json={"documents": [], "is_complete": True})

        self.assertTrue(client_with(handler).document_statuses(["a", "b"])["is_complete"])
        self.assertEqual(seen, [("/documents/status", ["a", "b"])])

    def test_upload_sends_kb_id_and_every_file_as_multipart(self):
        bodies = []

        def handler(request):
            bodies.append((request.headers["content-type"], request.read()))
            return httpx.Response(202, json={"files": [], "errors": []})

        client_with(handler).upload("it_policies", [("a.txt", b"alpha", "text/plain"), ("b.md", b"beta", None)])
        content_type, body = bodies[0]
        self.assertTrue(content_type.startswith("multipart/form-data"))
        self.assertIn(b'name="kb_id"', body)
        self.assertIn(b"it_policies", body)
        self.assertEqual(body.count(b'name="files"'), 2)
        self.assertIn(b'filename="a.txt"', body)
        self.assertIn(b'filename="b.md"', body)
        self.assertIn(b"alpha", body)

    def test_delete_document_sends_delete_to_the_kb_document_path(self):
        seen = []

        def handler(request):
            seen.append((request.method, request.url.path))
            return httpx.Response(200, json={"document_id": "doc-1", "kb_id": "it_policies", "deleted": True})

        result = client_with(handler).delete_document("it_policies", "doc-1")
        self.assertEqual(seen, [("DELETE", "/kbs/it_policies/documents/doc-1")])
        self.assertTrue(result["deleted"])

    def test_delete_document_conflict_and_missing_keep_their_codes(self):
        for status_code, code in ((409, "document_busy"), (404, "not_found")):
            with self.subTest(code=code):
                api = client_with(lambda request: canonical(status_code, code, "msg"))
                with self.assertRaises(ApiClientError) as caught:
                    api.delete_document("it_policies", "doc-1")
                self.assertEqual((caught.exception.kind, caught.exception.code, caught.exception.status_code),
                                 (KIND_API, code, status_code))

    def test_ask_posts_the_question_as_json(self):
        bodies = []

        def handler(request):
            bodies.append(json.loads(request.read()))
            return httpx.Response(200, json={"answer": "42"})

        self.assertEqual(client_with(handler).ask("why?"), {"answer": "42"})
        self.assertEqual(bodies, [{"question": "why?"}])

    def test_search_sends_only_the_given_fields(self):
        requests = []

        def handler(request):
            requests.append((request.url.path, json.loads(request.read())))
            return httpx.Response(200, json={"merged": []})

        api = client_with(handler)
        self.assertEqual(api.search("gpio"), {"merged": []})
        api.search("gpio", kb_ids=["hw_datasheets"], top_n=5, rerank=False)
        self.assertEqual(requests, [
            ("/search", {"query": "gpio"}),
            ("/search", {"query": "gpio", "kb_ids": ["hw_datasheets"], "top_n": 5, "rerank": False}),
        ])

    def test_evaluate_answer_sends_only_the_judge_fields(self):
        requests = []

        def handler(request):
            requests.append((request.url.path, json.loads(request.read())))
            return httpx.Response(200, json={"faithfulness": 5})

        source = {"number": 2, "chunk_id": "c2", "cited": True, "snippet": "long text", "document": "a.pdf"}
        api = client_with(handler)
        self.assertEqual(api.evaluate_answer("q?", "a [2].", [source]), {"faithfulness": 5})
        api.evaluate_answer("q?", "a.", [], expected_answer="ref")
        self.assertEqual(requests, [
            ("/evaluate/answer", {"question": "q?", "answer": "a [2].",
                                  "sources": [{"number": 2, "chunk_id": "c2", "cited": True}]}),
            ("/evaluate/answer", {"question": "q?", "answer": "a.", "sources": [], "expected_answer": "ref"}),
        ])

    def test_evaluate_answer_sends_the_query_id_when_given(self):
        requests = []

        def handler(request):
            requests.append(json.loads(request.read()))
            return httpx.Response(200, json={"faithfulness": 5, "query_id": 7})

        client_with(handler).evaluate_answer("q?", "a.", [], query_id=7)
        self.assertEqual(requests, [{"question": "q?", "answer": "a.", "sources": [], "query_id": 7}])

    def test_set_kb_enabled_patches_the_kb_and_usage_gets_the_report(self):
        requests = []

        def handler(request):
            body = json.loads(request.read()) if request.method == "PATCH" else None
            requests.append((request.method, request.url.raw_path.decode(), body))
            if request.method == "PATCH":
                return httpx.Response(200, json={"kb_id": "hw datasheets", "enabled": False})
            return httpx.Response(200, json={"all_time": {"queries": 3}})

        api = client_with(handler)
        self.assertEqual(api.set_kb_enabled("hw datasheets", False), {"kb_id": "hw datasheets", "enabled": False})
        self.assertEqual(api.usage(), {"all_time": {"queries": 3}})
        self.assertEqual(requests, [("PATCH", "/kbs/hw%20datasheets", {"enabled": False}), ("GET", "/usage", None)])


class ApiClientFailureTest(unittest.TestCase):
    def assert_raises_kind(self, handler, kind, call=lambda client: client.list_kbs()):
        with self.assertRaises(ApiClientError) as caught:
            call(client_with(handler))
        self.assertEqual(caught.exception.kind, kind)
        return caught.exception

    def test_llm_unavailable_is_busy_with_retry_after(self):
        def handler(request):
            return canonical(503, "llm_unavailable", "busy", headers={"Retry-After": "30"})

        error = self.assert_raises_kind(handler, KIND_BUSY, call=lambda client: client.ask("q"))
        self.assertEqual(error.retry_after, 30)
        self.assertEqual(error.status_code, 503)

    def test_unparseable_retry_after_is_none(self):
        def handler(request):
            return canonical(503, "llm_unavailable", "busy", headers={"Retry-After": "soon"})

        self.assertIsNone(self.assert_raises_kind(handler, KIND_BUSY).retry_after)

    def test_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        error = self.assert_raises_kind(handler, KIND_CONNECTION)
        self.assertIn(BASE_URL, error.message)

    def test_timeout(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)

        self.assert_raises_kind(handler, KIND_TIMEOUT, call=lambda client: client.ask("q"))

    def test_canonical_errors_are_parsed(self):
        for status_code, code in ((400, "unknown_kb"), (413, "file_too_large"), (500, "internal_failure")):
            with self.subTest(code=code):
                def handler(request, status_code=status_code, code=code):
                    return canonical(status_code, code, "msg " + code, details="detail")

                error = self.assert_raises_kind(handler, KIND_API)
                self.assertEqual((error.code, error.message, error.details, error.status_code),
                                 (code, "msg " + code, "detail", status_code))

    def test_non_json_error_body_falls_back(self):
        def handler(request):
            return httpx.Response(502, text="Bad Gateway")

        error = self.assert_raises_kind(handler, KIND_API)
        self.assertIsNone(error.code)
        self.assertIn("502", error.message)

    def test_non_json_success_body_is_an_error(self):
        def handler(request):
            return httpx.Response(200, text="<html>")

        self.assert_raises_kind(handler, KIND_API)


if __name__ == "__main__":
    unittest.main()
