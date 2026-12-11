"""
Regression tests for Phase 2 functional and UI fixes.
"""

from datetime import datetime

from app.database import Practical


class TestMyPracticalsFixes:
    """Tests for Grid print URL, chronological data attributes, section labels, and count sync."""

    def test_grid_and_table_print_urls_are_valid(self, client):
        resp = client.post(
            "/api/practicals",
            json={
                "subject": "Algorithms",
                "practical_number": "01",
                "title": "Binary Search",
                "question": "Implement binary search",
                "language": "C++",
                "sections": {"aim": "Aim text", "viva_questions": "Q1: What is O(log n)?"},
            },
        )
        assert resp.status_code == 200
        pid = resp.json()["id"]

        page = client.get("/my-practicals")
        assert page.status_code == 200
        assert f"/practicals({pid})/print" not in page.text
        assert page.text.count(f'/practicals/{pid}/print') >= 2

        print_resp = client.get(f"/practicals/{pid}/print")
        assert print_resp.status_code == 200

    def test_section_mini_chips_use_readable_labels(self, client):
        resp = client.post(
            "/api/practicals",
            json={
                "subject": "DBMS",
                "practical_number": "02",
                "title": "SQL Joins",
                "question": "Write join queries",
                "language": "SQL",
                "sections": {
                    "aim": "Study joins",
                    "code": "SELECT 1;",
                    "viva_questions": "Q1: What is inner join?",
                },
            },
        )
        assert resp.status_code == 200

        page = client.get("/my-practicals")
        assert page.status_code == 200
        assert '<span class="section-mini-chip">Viva Questions</span>' in page.text
        assert '<span class="section-mini-chip">Source Code</span>' in page.text
        assert '<span class="section-mini-chip">viva_questions</span>' not in page.text

    def test_recently_updated_uses_iso_timestamps_and_chronological_sort(self, client):
        from app.main import app

        SessionLocal = app.state.db_session_factory
        with SessionLocal() as session:
            p_old = Practical(
                subject="OS",
                practical_number="01",
                title="Old Oct Practical",
                question="Old",
                language="C",
                sections_json='{"aim": "a"}',
                updated_at=datetime(2026, 10, 26, 10, 0, 0),
            )
            p_prev_year = Practical(
                subject="OS",
                practical_number="02",
                title="Prev Year Practical",
                question="Prev",
                language="C",
                sections_json='{"aim": "b"}',
                updated_at=datetime(2025, 12, 31, 23, 59, 0),
            )
            p_new = Practical(
                subject="OS",
                practical_number="03",
                title="New Dec Practical",
                question="New",
                language="C",
                sections_json='{"aim": "c"}',
                updated_at=datetime(2026, 12, 11, 9, 30, 0),
            )
            session.add_all([p_old, p_prev_year, p_new])
            session.commit()

        page = client.get("/my-practicals")
        assert page.status_code == 200
        assert 'data-updated="2026-12-11T09:30:00"' in page.text
        assert 'data-updated="2026-10-26T10:00:00"' in page.text
        assert 'data-updated="2025-12-31T23:59:00"' in page.text
        assert "parseTimestamp" in page.text

        # New Dec Practical should appear before Oct Practical and 2025 Practical
        assert page.text.index("New Dec Practical") < page.text.index("Old Oct Practical")
        assert page.text.index("Old Oct Practical") < page.text.index("Prev Year Practical")

    def test_delete_syncs_subjects_count_and_filter_pills(self, client):
        page = client.get("/my-practicals")
        assert page.status_code == 200
        assert "subjects-count-num" in page.text
        assert "remainingSubjects" in page.text
        assert "All Subjects (${total})" in page.text
        assert "pill.remove()" in page.text


class TestPracticalStudioEmptyState:
    """Tests for Practical Studio empty preview visibility."""

    def test_empty_studio_hides_preview_content(self, client):
        page = client.get("/practical-studio")
        assert page.status_code == 200
        assert 'id="preview-content" style="display: none;' in page.text
        assert "display:none; display: flex;" not in page.text

    def test_edit_studio_shows_preview_content(self, client):
        resp = client.post(
            "/api/practicals",
            json={
                "subject": "CN",
                "practical_number": "04",
                "title": "TCP Socket",
                "question": "Implement echo server",
                "language": "Python",
                "sections": {"aim": "Implement TCP echo"},
            },
        )
        assert resp.status_code == 200
        pid = resp.json()["id"]

        page = client.get(f"/practical-studio?edit_id={pid}")
        assert page.status_code == 200
        assert 'id="preview-content" style="display: flex;' in page.text
        assert "TCP Socket" in page.text


class TestSidebarAIStatus:
    """Tests for sidebar AI health-check behavior across non-dashboard pages."""

    def test_app_js_checks_health_for_sidebar_only_pages(self, client):
        js = client.get("/static/js/app.js")
        assert js.status_code == 200
        assert "hasSidebarStatus" in js.text
        assert "if (!hasDashboardCard && !hasSidebarStatus) return;" in js.text
        assert "if (!resp.ok)" in js.text
        assert "this.sidebarLabel.textContent = 'AI offline'" in js.text


class TestAccessibilityAndFavicon:
    """Tests for form labels and favicon assets."""

    def test_codelab_and_studio_have_accessible_form_labels(self, client):
        codelab = client.get("/code-lab")
        assert codelab.status_code == 200
        assert 'id="code-language" class="form-select" aria-label="Programming language"' in codelab.text
        assert 'id="code-input"' in codelab.text
        assert 'aria-label="Code editor input"' in codelab.text
        assert 'aria-label="Sample input for dry run"' in codelab.text
        assert 'for="input-error"' in codelab.text
        assert 'for="input-expected"' in codelab.text
        assert 'aria-label="Custom optimization goals or invariants"' in codelab.text

        studio = client.get("/practical-studio")
        assert studio.status_code == 200
        assert 'aria-labelledby="sections-group-label"' in studio.text
        assert 'aria-labelledby="depth-level-label"' in studio.text

        library = client.get("/my-practicals")
        assert library.status_code == 200
        assert 'aria-label="Search practicals"' in library.text
        assert 'aria-label="Filter by language"' in library.text
        assert 'aria-label="Sort practicals"' in library.text

    def test_favicon_routes_return_200(self, client):
        ico = client.get("/favicon.ico")
        assert ico.status_code == 200
        assert len(ico.content) > 0

        svg = client.get("/static/favicon.svg")
        assert svg.status_code == 200
        assert "<svg" in svg.text

        home = client.get("/")
        assert home.status_code == 200
        assert 'href="/static/favicon.svg"' in home.text
        assert 'href="/favicon.ico"' in home.text
