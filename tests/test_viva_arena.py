"""
Comprehensive tests for Milestone 4: AI-Powered Viva Arena.

Covers database persistence, migrations, API validation, duplicate-submission
protection, mocked Gemini AI generation/evaluation/error-handling, summary
statistics accuracy, and XSS/DOM safety.
"""

import json

import pytest
from sqlalchemy.exc import IntegrityError

from app.database import Practical, VivaAnswer, VivaQuestion, VivaSession, init_db
from app.services.gemini_service import (
    GeminiService,
    GeminiTimeoutError,
    GeminiUnreachableError,
)


def _create_sample_practical(client, title="Binary Search Tree", subject="Data Structures"):
    resp = client.post(
        "/api/practicals",
        json={
            "subject": subject,
            "practical_number": "04",
            "title": title,
            "question": "Implement BST insertion and inorder traversal.",
            "language": "C++",
            "sections": {
                "aim": "To implement BST insertion and traversal in C++.",
                "algorithm": "Step 1: Compare key with root. Step 2: Recurse left or right.",
                "code": "struct Node { int val; Node *left, *right; };",
                "output": "Inorder: 10 20 30",
                "complexity": "Average O(log n), Worst O(n).",
            },
        },
    )
    assert resp.status_code == 200
    return resp.json()["id"]


def _make_mock_questions_json(count=5, topic="BST Insertion"):
    cats = ["conceptual", "implementation", "code", "output_prediction"]
    diffs = ["beginner", "intermediate", "advanced"]
    return json.dumps(
        {
            "questions": [
                {
                    "question": f"Viva question {i} about {topic} and BST nodes?",
                    "category": cats[(i - 1) % len(cats)],
                    "difficulty": diffs[(i - 1) % len(diffs)],
                    "topic_tag": f"Topic {((i - 1) % 2) + 1}",
                    "expected_key_points": [f"Point A for Q{i}", f"Point B for Q{i}"],
                    "ideal_answer": f"Ideal secret answer for question {i}.",
                }
                for i in range(1, count + 1)
            ]
        }
    )


class TestVivaDatabaseAndMigrations:
    """Database models, constraints, cascade behavior, and safe additive migrations."""

    def test_viva_persistence_and_cascade_and_practical_set_null(self, client):
        from app.main import app

        pid = _create_sample_practical(client)
        SessionLocal = app.state.db_session_factory

        with SessionLocal() as db:
            init_db(app.state.db_engine)  # Idempotent safe migration check

            sess = VivaSession(
                practical_id=pid,
                practical_title="Binary Search Tree",
                subject="Data Structures",
                language="C++",
                is_custom_topic=False,
                difficulty="mixed",
                categories_json='["conceptual"]',
                question_count=1,
                status="in_progress",
            )
            db.add(sess)
            db.flush()

            q = VivaQuestion(
                session_id=sess.id,
                order_index=1,
                question_text="What is the inorder traversal property of a BST?",
                category="conceptual",
                difficulty="beginner",
                topic_tag="Traversal",
                expected_key_points_json='["Sorted ascending output"]',
                ideal_answer="Inorder traversal visits nodes in sorted non-decreasing order.",
            )
            db.add(q)
            db.flush()

            ans = VivaAnswer(
                session_id=sess.id,
                question_id=q.id,
                student_answer="It prints elements in sorted order.",
                score=9.0,
                correctness="correct",
                what_was_right="Identified sorted traversal order.",
                missing_or_incorrect="None.",
                suggested_improvements="Mention left-root-right order.",
                ideal_answer=q.ideal_answer,
            )
            db.add(ans)
            db.commit()
            sid, qid = sess.id, q.id

        # Unique constraint prevents duplicate answer rows for the same question_id
        with SessionLocal() as db:
            dup_ans = VivaAnswer(
                session_id=sid,
                question_id=qid,
                student_answer="Duplicate",
                score=5.0,
                correctness="partially_correct",
            )
            db.add(dup_ans)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        # Deleting the source practical preserves the viva session (SET NULL)
        del_p = client.delete(f"/api/practicals/{pid}")
        assert del_p.status_code == 200

        with SessionLocal() as db:
            kept = db.get(VivaSession, sid)
            assert kept is not None
            assert kept.practical_id is None

        # Deleting the VivaSession cascades to questions and answers
        del_s = client.delete(f"/api/viva/sessions/{sid}")
        assert del_s.status_code == 200
        with SessionLocal() as db:
            assert db.get(VivaSession, sid) is None
            assert db.get(VivaQuestion, qid) is None

    def test_invalid_session_returns_404(self, client):
        assert client.get("/api/viva/sessions/99999").status_code == 404
        assert client.get("/api/viva/sessions/99999/questions").status_code == 404
        assert client.get("/api/viva/sessions/99999/summary").status_code == 404
        assert client.delete("/api/viva/sessions/99999").status_code == 404


class TestVivaAPIAndWorkflow:
    """End-to-end API workflow: setup, generation, navigation, evaluation, summary, history."""

    def test_viva_page_and_practicals_list_load(self, client):
        pid = _create_sample_practical(client, title="Quick Sort <Pivot> & 'Test'")
        page = client.get("/viva-arena")
        assert page.status_code == 200
        assert "Viva Arena" in page.text
        assert "viva_arena.js?v=" in page.text
        assert "Quick Sort &lt;Pivot&gt; &amp; &#39;Test&#39;" in page.text

        api_resp = client.get("/api/viva/practicals")
        assert api_resp.status_code == 200
        items = api_resp.json()["practicals"]
        assert any(item["id"] == pid for item in items)

    def test_validation_rejects_invalid_configs(self, client):
        # Missing practical and empty custom topic
        r1 = client.post(
            "/api/viva/sessions",
            json={"difficulty": "mixed", "categories": ["conceptual"], "question_count": 5},
        )
        assert r1.status_code == 422

        # Non-existent practical ID
        r2 = client.post(
            "/api/viva/sessions",
            json={
                "practical_id": 88888,
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert r2.status_code == 404

        # Invalid difficulty
        r3 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Graphs",
                "difficulty": "impossible",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert r3.status_code == 422

        # Invalid question count
        r4 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Graphs",
                "difficulty": "mixed",
                "categories": ["conceptual"],
                "question_count": 7,
            },
        )
        assert r4.status_code == 422

        # Empty categories
        r5 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Graphs",
                "difficulty": "mixed",
                "categories": [],
                "question_count": 5,
            },
        )
        assert r5.status_code == 422

    def test_full_viva_lifecycle_hides_answers_blocks_duplicates_and_tracks_summary(
        self, client, monkeypatch
    ):
        pid = _create_sample_practical(client)
        captured_prompts = []

        async def mock_chat(self, messages, **kwargs):
            prompt = messages[0]["content"]
            captured_prompts.append(prompt)
            if "Generate exactly 5 unique viva" in prompt:
                return _make_mock_questions_json(5, "Binary Search Tree")
            if "Evaluate the student's viva answer" in prompt:
                if "Ideal secret answer for question 1" in prompt:
                    return json.dumps(
                        {
                            "score": 8.5,
                            "correctness": "correct",
                            "what_was_right": "Accurately explained sorted traversal.",
                            "missing_or_incorrect": "Minor omission of recursive call stack.",
                            "suggested_improvements": "Mention O(h) auxiliary space.",
                            "follow_up_question": "What happens if the tree is skewed?",
                        }
                    )
                return json.dumps(
                    {
                        "score": 5.0,
                        "correctness": "partially_correct",
                        "what_was_right": "Identified base concept.",
                        "missing_or_incorrect": "Missed pointer update details.",
                        "suggested_improvements": "Trace leaf insertion step by step.",
                        "follow_up_question": "",
                    }
                )
            return json.dumps(
                {
                    "overview": "Solid start on BST concepts; complete remaining questions.",
                    "concepts_to_revise": ["Skewed BST worst-case complexity"],
                    "improvement_suggestions": ["Practice tracing recursive insertions"],
                }
            )

        monkeypatch.setattr(GeminiService, "chat", mock_chat)

        # 1. Create session from saved practical
        create_resp = client.post(
            "/api/viva/sessions",
            json={
                "practical_id": pid,
                "difficulty": "mixed",
                "categories": ["conceptual", "code"],
                "question_count": 5,
            },
        )
        assert create_resp.status_code == 201
        session = create_resp.json()["session"]
        sid = session["id"]
        assert session["question_count"] == 5
        assert session["status"] == "in_progress"
        assert "struct Node" in captured_prompts[0]  # Grounded in practical source code!

        # 2. Verify ideal answers are NOT leaked prior to submission
        for q in session["questions"]:
            assert "ideal_answer" not in q
            assert "expected_key_points" not in q
            assert q["is_answered"] is False

        q_list_resp = client.get(f"/api/viva/sessions/{sid}/questions")
        assert q_list_resp.status_code == 200
        for q in q_list_resp.json()["questions"]:
            assert "ideal_answer" not in q

        q1_id = session["questions"][0]["id"]
        q2_id = session["questions"][1]["id"]

        # 3. Empty/whitespace answer rejected
        empty_ans = client.post(
            f"/api/viva/sessions/{sid}/questions/{q1_id}/answer",
            json={"answer": "   "},
        )
        assert empty_ans.status_code == 422

        # 4. Submit valid answer for Q1 -> reveals feedback & ideal_answer
        ans1 = client.post(
            f"/api/viva/sessions/{sid}/questions/{q1_id}/answer",
            json={"answer": "Inorder traversal prints BST keys in sorted ascending order."},
        )
        assert ans1.status_code == 200
        q1_data = ans1.json()["question"]
        assert q1_data["is_answered"] is True
        assert q1_data["answer"]["score"] == 8.5
        assert q1_data["answer"]["correctness"] == "correct"
        assert "Ideal secret answer for question 1" in q1_data["answer"]["ideal_answer"]
        assert q1_data["answer"]["follow_up_question"] == "What happens if the tree is skewed?"

        # 5. Duplicate submission for Q1 blocked with 409 without calling Gemini again
        calls_before_dup = len(captured_prompts)
        dup_ans = client.post(
            f"/api/viva/sessions/{sid}/questions/{q1_id}/answer",
            json={"answer": "Trying to overwrite answer"},
        )
        assert dup_ans.status_code == 409
        assert len(captured_prompts) == calls_before_dup

        # 6. Navigate progress & reject out-of-bounds index
        nav_ok = client.patch(f"/api/viva/sessions/{sid}/progress", json={"current_question_index": 1})
        assert nav_ok.status_code == 200
        assert nav_ok.json()["current_question_index"] == 1
        assert client.patch(f"/api/viva/sessions/{sid}/progress", json={"current_question_index": 9}).status_code == 400

        # 7. Submit answer for Q2 (leave Q3-Q5 unanswered)
        ans2 = client.post(
            f"/api/viva/sessions/{sid}/questions/{q2_id}/answer",
            json={"answer": "Compare key and recurse."},
        )
        assert ans2.status_code == 200
        assert ans2.json()["question"]["answer"]["score"] == 5.0

        # Summary cannot be fetched while still in progress
        assert client.get(f"/api/viva/sessions/{sid}/summary").status_code == 400

        # 8. Complete session -> verifies honest stats (unanswered count as 0!)
        comp_resp = client.post(f"/api/viva/sessions/{sid}/complete")
        assert comp_resp.status_code == 200
        completed = comp_resp.json()["session"]
        assert completed["status"] == "completed"
        summary = completed["summary"]
        assert summary["total_questions"] == 5
        assert summary["attempted_count"] == 2
        assert summary["unanswered_count"] == 3
        # Total score = 8.5 + 5.0 = 13.5 across 5 questions -> avg 2.7, pct 27.0%
        assert summary["average_score"] == 2.7
        assert summary["percentage"] == 27.0
        assert summary["attempted_average_score"] == 6.75

        # Submitting after completion is rejected
        after_comp = client.post(
            f"/api/viva/sessions/{sid}/questions/{session['questions'][2]['id']}/answer",
            json={"answer": "Late answer"},
        )
        assert after_comp.status_code == 400

        # Summary endpoint and history endpoint work
        sum_resp = client.get(f"/api/viva/sessions/{sid}/summary")
        assert sum_resp.status_code == 200
        assert sum_resp.json()["summary"]["attempted_count"] == 2

        hist_resp = client.get("/api/viva/sessions")
        assert hist_resp.status_code == 200
        assert any(s["id"] == sid and s["status"] == "completed" for s in hist_resp.json()["sessions"])

    def test_custom_topic_session_creation(self, client, monkeypatch):
        async def mock_chat(self, messages, **kwargs):
            return _make_mock_questions_json(5, "OS Deadlock")

        monkeypatch.setattr(GeminiService, "chat", mock_chat)

        resp = client.post(
            "/api/viva/sessions",
            json={
                "custom_subject": "Operating Systems",
                "custom_topic": "Banker's Algorithm & Deadlocks",
                "custom_context": "Safety sequence check",
                "difficulty": "intermediate",
                "categories": ["conceptual", "tricky"],
                "question_count": 5,
            },
        )
        assert resp.status_code == 201
        sess = resp.json()["session"]
        assert sess["is_custom_topic"] is True
        assert sess["practical_id"] is None
        assert sess["subject"] == "Operating Systems"
        assert sess["practical_title"] == "Banker's Algorithm & Deadlocks"


class TestVivaAIIntegrationEdgeCases:
    """Malformed AI output, empty response, API failures, and graceful summary fallback."""

    def test_malformed_and_empty_ai_question_generation_leaves_no_partial_session(
        self, client, monkeypatch
    ):
        async def mock_malformed(self, messages, **kwargs):
            return "Here are some questions without valid JSON {broken"

        monkeypatch.setattr(GeminiService, "chat", mock_malformed)
        resp1 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Hashing",
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert resp1.status_code == 502

        async def mock_empty(self, messages, **kwargs):
            return "   "

        monkeypatch.setattr(GeminiService, "chat", mock_empty)
        resp2 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Hashing",
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert resp2.status_code == 502

        # Insufficient / duplicate questions rejected
        async def mock_too_few(self, messages, **kwargs):
            return _make_mock_questions_json(2, "Hashing")

        monkeypatch.setattr(GeminiService, "chat", mock_too_few)
        resp3 = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Hashing",
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert resp3.status_code == 502
        assert "2 valid questions" in resp3.json()["detail"]

        # Confirm zero broken sessions were persisted
        hist = client.get("/api/viva/sessions").json()["sessions"]
        assert len(hist) == 0

    def test_gemini_unreachable_and_timeout_errors(self, client, monkeypatch):
        async def mock_down(self, messages, **kwargs):
            raise GeminiUnreachableError("Invalid Gemini API key: AIzaSecretShouldNeverLeak")

        monkeypatch.setattr(GeminiService, "chat", mock_down)
        r_down = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Stacks",
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert r_down.status_code == 503
        assert "AIzaSecretShouldNeverLeak" not in r_down.json()["detail"]

        async def mock_timeout(self, messages, **kwargs):
            raise GeminiTimeoutError("Timed out")

        monkeypatch.setattr(GeminiService, "chat", mock_timeout)
        r_timeout = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "Stacks",
                "difficulty": "beginner",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        )
        assert r_timeout.status_code == 504

    def test_malformed_evaluation_does_not_persist_answer_and_summary_fallback_works(
        self, client, monkeypatch
    ):
        mode = {"step": "gen"}

        async def mock_chat(self, messages, **kwargs):
            if mode["step"] == "gen":
                return _make_mock_questions_json(5, "AVL Trees")
            if mode["step"] == "bad_eval":
                return '{"score": "not-a-number"}'
            if mode["step"] == "good_eval":
                return json.dumps(
                    {
                        "score": 8.0,
                        "correctness": "correct",
                        "what_was_right": "Clear explanation of rotations.",
                        "missing_or_incorrect": "None.",
                        "suggested_improvements": "Mention balance factor range.",
                        "follow_up_question": "",
                    }
                )
            raise GeminiUnreachableError("Transient network drop during summary")

        monkeypatch.setattr(GeminiService, "chat", mock_chat)

        sess = client.post(
            "/api/viva/sessions",
            json={
                "custom_topic": "AVL Trees",
                "difficulty": "intermediate",
                "categories": ["conceptual"],
                "question_count": 5,
            },
        ).json()["session"]
        sid = sess["id"]
        qid = sess["questions"][0]["id"]

        # Malformed evaluation fails cleanly without marking question answered
        mode["step"] = "bad_eval"
        bad_resp = client.post(
            f"/api/viva/sessions/{sid}/questions/{qid}/answer",
            json={"answer": "AVL maintains height balance."},
        )
        assert bad_resp.status_code == 502

        # Retry succeeds
        mode["step"] = "good_eval"
        ok_resp = client.post(
            f"/api/viva/sessions/{sid}/questions/{qid}/answer",
            json={"answer": "AVL maintains height balance."},
        )
        assert ok_resp.status_code == 200

        # Completion still succeeds via deterministic fallback even if optional summary AI fails
        mode["step"] = "summary_fail"
        comp_resp = client.post(f"/api/viva/sessions/{sid}/complete")
        assert comp_resp.status_code == 200
        completed = comp_resp.json()["session"]
        assert completed["status"] == "completed"
        assert completed["summary"]["attempted_count"] == 1
        assert completed["summary"]["average_score"] == 1.6

    def test_viva_arena_js_uses_safe_dom_without_innerhtml(self, client):
        js = client.get("/static/js/viva_arena.js")
        assert js.status_code == 200
        assert "innerHTML" not in js.text
        assert "textContent" in js.text

    def test_viva_arena_css_dark_segmented_controls_and_nowrap_tabs(self, client):
        css = client.get("/static/css/style.css")
        assert css.status_code == 200
        assert "background: transparent;" in css.text
        assert "border: 1px solid transparent;" in css.text
        assert "white-space: nowrap;" in css.text
