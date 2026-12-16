"""Markdown-документы 2.5.5.2: отправка юридических документов отдельными .md-файлами."""
import base64
from types import SimpleNamespace
import unittest

from archive_media import multipart
from bot_22_experimental import Store
from journal_runtime import Metrics, Runtime
from journal_transport import document_upload


class MarkdownDocuments2552(unittest.TestCase):
    def test_multipart_supports_safe_markdown_filename_and_mime(self):
        data, content_type = multipart(
            {"chat_id": 11, "caption": "Политика"},
            ("document", "md", b"# doc", "story-insights-privacy-policy-v1.0.md"),
        )
        self.assertIn(b'filename="story-insights-privacy-policy-v1.0.md"', data)
        self.assertIn(b"Content-Type: text/markdown; charset=utf-8", data)
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        old, _ = multipart({}, ("document", "mp4", b"x"))
        self.assertIn(b'filename="journal.mp4"', old)
        self.assertIn(b"Content-Type: application/octet-stream", old)
        unsafe, _ = multipart({}, ("document", "md", b"x", "../bad.md"))
        self.assertIn(b'filename="journal.md"', unsafe)

    def test_document_upload_decodes_and_validates_queue_marker(self):
        encoded = base64.b64encode("Привет, документ".encode("utf-8")).decode("ascii")
        payload = {
            "chat_id": 11,
            "caption": "Согласие",
            "_journal_document": {"filename": "story-insights-consent-v1.0.md", "content": encoded},
        }
        upload = document_upload(payload)
        self.assertEqual(upload, ("document", "md", "Привет, документ".encode("utf-8"),
                                  "story-insights-consent-v1.0.md"))
        bad_cases = [
            {},
            {"_journal_document": None},
            {"_journal_document": {"filename": "doc.txt", "content": encoded}},
            {"_journal_document": {"filename": "../doc.md", "content": encoded}},
            {"_journal_document": {"filename": "doc.md", "content": "not base64!"}},
            {"_journal_document": {"filename": "doc.md", "content": ""}},
        ]
        for bad in bad_cases:
            self.assertIsNone(document_upload(bad), bad)

    def test_runtime_build_and_sync_send_job_use_document_upload(self):
        encoded = base64.b64encode("# Политика".encode("utf-8")).decode("ascii")
        payload = {
            "chat_id": 11,
            "caption": "Политика · версия 1.0",
            "_journal_document": {"filename": "story-insights-privacy-policy-v1.0.md", "content": encoded},
        }
        runtime = object.__new__(Runtime)
        runtime.metrics = Metrics()
        account = SimpleNamespace(store=SimpleNamespace(archive=None))
        item = (1, b"blob", 1, 0.0, "sendDocument", payload, False)
        method, params, upload = Runtime.build(runtime, account, item)
        self.assertEqual(method, "sendDocument")
        self.assertEqual(params, {"chat_id": 11, "caption": "Политика · версия 1.0"})
        self.assertEqual(upload[0:2], ("document", "md"))
        self.assertEqual(upload[2], "# Политика".encode("utf-8"))
        self.assertEqual(upload[3], "story-insights-privacy-policy-v1.0.md")
        calls = []
        Store.send_job(SimpleNamespace(), lambda method, **kw: calls.append((method, kw)),
                       1, "sendDocument", payload)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "sendDocument")
        self.assertEqual(calls[0][1]["_upload"], upload)
        self.assertEqual(calls[0][1]["chat_id"], 11)
        self.assertEqual(calls[0][1]["caption"], "Политика · версия 1.0")


if __name__ == "__main__":
    unittest.main()
