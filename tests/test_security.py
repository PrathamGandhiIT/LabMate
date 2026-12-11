"""
Security regression tests for XSS, attribute injection, header injection,
and exception information disclosure fixes.
"""

import re

from app.database import Practical


class TestCodeLabXSSProtection:
    """Ensure Code Lab escapes snippet data in SSR and uses safe DOM APIs in JS."""

    def test_snippet_ssr_escapes_html_payload(self, client):
        xss_title = '<img src=x onerror="alert(1)">'
        xss_notes = "<script>alert('xss')</script>"
        resp = client.post(
            "/api/codelab/snippets",
            json={
                "title": xss_title,
                "language": "python",
                "code": "print('safe')",
                "notes": xss_notes,
            },
        )
        assert resp.status_code == 200

        page = client.get("/code-lab")
        assert page.status_code == 200
        assert xss_title not in page.text
        assert xss_notes not in page.text
        assert "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;" in page.text

    def test_refresh_snippets_list_uses_safe_dom_assignment(self, client):
        page = client.get("/code-lab")
        assert page.status_code == 200
        start = page.text.index("async function refreshSnippetsList()")
        end = page.text.index("async function loadSavedSnippet(")
        refresh_fn = page.text[start:end]
        assert "innerHTML" not in refresh_fn
        assert "${s.title}" not in refresh_fn
        assert "${s.notes" not in refresh_fn
        assert "titleEl.textContent = s.title" in refresh_fn
        assert "replaceChildren" in refresh_fn


class TestJSAttributeInjectionProtection:
    """Ensure templates do not embed user-controlled data inside inline onclick handlers."""

    def test_my_practicals_safe_delete_and_preview_handlers(self, client):
        tricky_title = "Dijkstra's \"Shortest\" <Path> & '); alert('xss"
        tricky_question = "Write code with \"quotes\", 'apostrophes', and </script> tags."
        tricky_code = "printf(\"hello 'world'\"); // </script>"

        create_resp = client.post(
            "/api/practicals",
            json={
                "subject": "Algorithms",
                "practical_number": "07",
                "title": tricky_title,
                "question": tricky_question,
                "language": "C",
                "sections": {"code": tricky_code, "aim": "Test \"quotes\" & 'single'"},
            },
        )
        assert create_resp.status_code == 200

        page = client.get("/my-practicals")
        assert page.status_code == 200
        assert "confirmDeleteSingle(" not in page.text.split("<script>")[0]
        assert "js-delete-practical-btn" in page.text
        assert "onclick=\"copyText(" not in page.text
        assert tricky_title not in page.text  # Must be HTML-escaped in attributes/body

    def test_practical_studio_no_inline_code_copy_or_section_onclick(self, client):
        page = client.get("/practical-studio")
        assert page.status_code == 200
        assert "copyToClipboard(decodeURIComponent(" not in page.text
        assert "onclick=\"copySection(" not in page.text
        assert "onclick=\"toggleEditSection(" not in page.text
        assert "js-copy-code-btn" in page.text


class TestContentDispositionSanitization:
    """Ensure export endpoints sanitize Content-Disposition filenames."""

    @staticmethod
    def _extract_filename(header_value: str) -> str:
        match = re.fullmatch(r'attachment; filename="([^"]+)"', header_value)
        assert match is not None, f"Unexpected Content-Disposition header: {header_value!r}"
        return match.group(1)

    def test_export_sanitizes_malicious_subject_and_number(self, client):
        resp = client.post(
            "/api/practicals",
            json={
                "subject": 'DSA"\r\nX-Injected: evil/../../etc',
                "practical_number": '../01"\\test',
                "title": "Sanitization Test",
                "question": "Test export filename sanitization.",
                "language": "Python",
                "sections": {"aim": "Verify safe headers."},
            },
        )
        assert resp.status_code == 200
        pid = resp.json()["id"]

        for fmt, ext in [("markdown", "md"), ("txt", "txt"), ("json", "json")]:
            export_resp = client.get(f"/api/practicals/{pid}/export?format={fmt}")
            assert export_resp.status_code == 200
            disposition = export_resp.headers["content-disposition"]
            filename = self._extract_filename(disposition)
            assert filename.endswith(f".{ext}")
            assert re.fullmatch(r"[A-Za-z0-9._-]+", filename)
            assert ".." not in filename
            assert "/" not in filename
            assert "\\" not in filename

    def test_export_fallback_when_metadata_only_unsafe_chars(self, client):
        resp = client.post(
            "/api/practicals",
            json={
                "subject": '///"""',
                "practical_number": "../..",
                "title": "Fallback Filename Test",
                "question": "Test fallback filename.",
                "language": "Python",
                "sections": {"aim": "Fallback."},
            },
        )
        assert resp.status_code == 200
        pid = resp.json()["id"]

        export_resp = client.get(f"/api/practicals/{pid}/export?format=markdown")
        assert export_resp.status_code == 200
        filename = self._extract_filename(export_resp.headers["content-disposition"])
        assert filename == f"Practical_{pid}_Subject.md"


class TestExceptionSafety:
    """Ensure internal Python/SQLAlchemy errors are not leaked in HTTP responses."""

    def test_practical_generate_hides_internal_exception(self, client, monkeypatch):
        from app.services.practical_service import PracticalService

        async def explode(*args, **kwargs):
            raise RuntimeError("INTERNAL_SECRET_PATH_C:\\Users\\admin\\db.sqlite")

        monkeypatch.setattr(PracticalService, "generate_practical", explode)

        resp = client.post(
            "/api/practical/generate",
            json={
                "subject": "DSA",
                "title": "Stack",
                "question": "Implement stack",
                "sections": ["aim"],
            },
        )
        assert resp.status_code == 500
        detail = resp.json()["detail"]
        assert "INTERNAL_SECRET_PATH" not in detail
        assert "RuntimeError" not in detail

    def test_practical_regenerate_hides_internal_exception(self, client, monkeypatch):
        from app.services.practical_service import PracticalService

        async def explode(*args, **kwargs):
            raise RuntimeError("INTERNAL_REGEN_SECRET_TRACE")

        monkeypatch.setattr(PracticalService, "regenerate_section", explode)

        resp = client.post(
            "/api/practical/regenerate-section",
            json={
                "section_key": "aim",
                "subject": "DSA",
                "title": "Stack",
                "question": "Implement stack",
            },
        )
        assert resp.status_code == 500
        assert "INTERNAL_REGEN_SECRET_TRACE" not in resp.json()["detail"]

    def test_codelab_analyze_hides_internal_exception(self, client, monkeypatch):
        from app.services.codelab_service import CodeLabService

        async def explode(self, req):
            raise RuntimeError("INTERNAL_CODELAB_SECRET_TRACE")

        monkeypatch.setattr(CodeLabService, "process_code", explode)

        resp = client.post(
            "/api/codelab/analyze",
            json={"code": "print(1)", "language": "python", "mode": "explain"},
        )
        assert resp.status_code == 500
        assert "INTERNAL_CODELAB_SECRET_TRACE" not in resp.json()["detail"]

    def test_practical_save_hides_database_exception(self, client, monkeypatch):
        from app.main import app

        def broken_factory():
            raise OSError("sqlite3.OperationalError: C:\\private\\labmate.db locked")

        monkeypatch.setattr(app.state, "db_session_factory", broken_factory)

        resp = client.post(
            "/api/practicals",
            json={
                "subject": "DSA",
                "title": "Stack",
                "question": "Implement stack",
                "sections": {"aim": "Test"},
            },
        )
        assert resp.status_code == 500
        detail = resp.json()["detail"]
        assert "sqlite3.OperationalError" not in detail
        assert "C:\\private" not in detail

    def test_codelab_snippets_list_hides_database_exception(self, client, monkeypatch):
        from app.main import app

        class BrokenSession:
            def execute(self, *args, **kwargs):
                raise OSError("sqlite3.OperationalError: secret db failure")

            def close(self):
                pass

        monkeypatch.setattr(app.state, "db_session_factory", lambda: BrokenSession())

        resp = client.get("/api/codelab/snippets")
        assert resp.status_code == 500
        detail = resp.json()["detail"]
        assert "sqlite3.OperationalError" not in detail
        assert "secret db failure" not in detail

    def test_malformed_sections_json_does_not_crash_endpoints(self, client):
        from app.main import app

        SessionLocal = app.state.db_session_factory
        with SessionLocal() as session:
            bad = Practical(
                subject="OS",
                practical_number="02",
                title="Corrupted Sections Test",
                question="Test resilience",
                language="C",
                sections_json="{not-valid-json",
            )
            session.add(bad)
            session.commit()
            session.refresh(bad)
            pid = bad.id

        get_resp = client.get(f"/api/practicals/{pid}")
        assert get_resp.status_code == 200
        assert get_resp.json()["sections"] == {}

        export_resp = client.get(f"/api/practicals/{pid}/export?format=json")
        assert export_resp.status_code == 200
        assert export_resp.json()["sections"] == {}

        print_resp = client.get(f"/practicals/{pid}/print")
        assert print_resp.status_code == 200
