"""
Viva Arena Service — AI question generation, conceptual evaluation, and summary analytics.
"""

import json
import logging
from collections import defaultdict
from typing import Any

from app.database import Practical, VivaAnswer, VivaQuestion, VivaSession
from app.services.gemini_service import (
    GeminiError,
    GeminiGenerationError,
    GeminiService,
)

logger = logging.getLogger("labmate.viva")

VIVA_DIFFICULTIES: dict[str, str] = {
    "beginner": "Beginner",
    "intermediate": "Intermediate",
    "advanced": "Advanced",
    "mixed": "Mixed",
}

VIVA_CATEGORIES: dict[str, str] = {
    "conceptual": "Conceptual Questions",
    "implementation": "Practical Implementation",
    "code": "Programming & Code",
    "output_prediction": "Output Prediction",
    "debugging": "Debugging",
    "application": "Application-Based",
    "tricky": "Tricky Examiner Questions",
}

VIVA_QUESTION_COUNTS: list[int] = [5, 10, 15, 20]

_QUESTION_SYSTEM_PROMPT = """You are a senior engineering laboratory examiner conducting an authentic university practical viva voce examination.
Your task is to generate rigorous, non-repetitive, practical-grounded viva questions in strict JSON format.

Rules:
1. Ground every question strictly in the provided practical / topic context (aim, theory, algorithm, source code, output, complexity, or language).
2. Never invent unrelated libraries, code, or details not present in the practical context.
3. Match the requested difficulty (when "mixed", distribute questions across beginner, intermediate, and advanced levels).
4. Cover only the requested question categories, distributing questions sensibly across them.
5. Make every question clear, self-contained, and distinct (no duplicate or reworded repeats).
6. For "output_prediction" or "debugging" questions, include the exact short code snippet or scenario inside the question text so the student can answer without guessing.
7. Output ONLY valid JSON matching the exact schema requested—no markdown prose outside JSON."""

_EVAL_SYSTEM_PROMPT = """You are a fair, knowledgeable engineering professor evaluating a student's oral viva answer.
Evaluate conceptual understanding, technical accuracy, completeness, relevance, and clarity.

Grading Principles:
1. Do NOT grade by exact keyword matching. Accept technically accurate answers written in the student's own words.
2. Do NOT penalize harmless differences in phrasing or formatting.
3. Do NOT reward factually incorrect claims, hand-waving, or unrelated filler.
4. Score fairly from 0.0 to 10.0:
   - 7.5 to 10.0 -> "correct" (accurate, solid understanding; minor details may be noted)
   - 4.0 to 7.4 -> "partially_correct" (core idea present but incomplete or has minor inaccuracies)
   - 0.0 to 3.9 -> "incorrect" (fundamentally wrong, off-topic, or critically incomplete)
5. Keep feedback educational, constructive, and clear.
6. Output ONLY valid JSON matching the exact requested schema."""

_SUMMARY_SYSTEM_PROMPT = """You are an academic mentor summarizing a student's completed viva voce exam performance.
Produce concise, actionable, honest revision guidance based strictly on the provided per-question results.
Output ONLY valid JSON."""


def parse_json_safe(raw: str | None, default: Any) -> Any:
    """Safely parse a JSON string, falling back to default on error."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def build_practical_context(practical: Practical) -> str:
    """Assemble grounded context from a saved Practical ORM record."""
    sections = parse_json_safe(practical.sections_json, {})
    if not isinstance(sections, dict):
        sections = {}

    parts = [
        f"Subject: {practical.subject}",
        f"Title: {practical.title}",
    ]
    if practical.practical_number:
        parts.append(f"Practical Number: {practical.practical_number}")
    if practical.language:
        parts.append(f"Language / Tool: {practical.language}")
    if practical.question:
        parts.append(f"Problem Statement / Description:\n{practical.question[:2000]}")

    ordered_keys = [
        ("aim", "Aim / Objective"),
        ("theory", "Theory / Concepts"),
        ("algorithm", "Algorithm / Procedure"),
        ("code", "Source Code"),
        ("output", "Expected Output"),
        ("complexity", "Complexity Analysis"),
        ("precautions", "Precautions & Edge Cases"),
    ]
    for key, label in ordered_keys:
        val = sections.get(key)
        if isinstance(val, str) and val.strip():
            limit = 3500 if key == "code" else 1800
            parts.append(f"{label}:\n{val.strip()[:limit]}")

    return "\n\n".join(parts)


def build_custom_context(subject: str, topic: str, extra_context: str | None) -> str:
    """Assemble grounded context for a custom viva topic."""
    parts = [
        f"Subject: {subject}",
        f"Practical / Topic: {topic}",
    ]
    if extra_context:
        parts.append(f"Additional Context / Notes:\n{extra_context[:3500]}")
    return "\n\n".join(parts)


def _normalize_category(raw_cat: str | None, allowed: list[str], index: int) -> str:
    """Map an AI-returned category string to a valid configured category."""
    if raw_cat:
        cleaned = str(raw_cat).strip().lower().replace("-", "_").replace(" ", "_")
        if cleaned in allowed:
            return cleaned
        for cat in allowed:
            if cat in cleaned or cleaned in cat:
                return cat
    return allowed[index % len(allowed)]


def _normalize_difficulty(raw_diff: str | None, requested: str, index: int) -> str:
    """Map an AI-returned difficulty string to beginner, intermediate, or advanced."""
    levels = ("beginner", "intermediate", "advanced")
    if requested != "mixed":
        return requested
    if raw_diff:
        cleaned = str(raw_diff).strip().lower()
        if cleaned in levels:
            return cleaned
    return levels[index % len(levels)]


def _derive_correctness(score: float, raw_correctness: str | None) -> str:
    """Normalize correctness label consistently with numeric score."""
    valid = {"correct", "partially_correct", "incorrect"}
    if raw_correctness:
        cleaned = str(raw_correctness).strip().lower().replace(" ", "_")
        if cleaned in valid:
            # Keep consistency when score clearly contradicts label
            if score >= 7.5 and cleaned == "incorrect":
                return "correct"
            if score < 4.0 and cleaned == "correct":
                return "incorrect"
            return cleaned
    if score >= 7.5:
        return "correct"
    if score >= 4.0:
        return "partially_correct"
    return "incorrect"


class VivaService:
    """Business logic for Viva Arena question generation, evaluation, and summaries."""

    @staticmethod
    async def generate_questions(
        *,
        context_text: str,
        difficulty: str,
        categories: list[str],
        question_count: int,
        gemini: GeminiService,
    ) -> list[dict[str, Any]]:
        """
        Generate and validate structured viva questions grounded in context_text.
        """
        category_desc = ", ".join(
            f"{cat} ({VIVA_CATEGORIES.get(cat, cat)})" for cat in categories
        )
        difficulty_desc = (
            "mixed across beginner, intermediate, and advanced"
            if difficulty == "mixed"
            else difficulty
        )

        user_prompt = (
            f"Generate exactly {question_count} unique viva voce questions based strictly on this practical:\n\n"
            f"--- PRACTICAL CONTEXT ---\n{context_text}\n--- END CONTEXT ---\n\n"
            f"Configuration:\n"
            f"- Difficulty: {difficulty_desc}\n"
            f"- Allowed Categories: {category_desc}\n"
            f"- Total Questions Required: {question_count}\n\n"
            f"Return JSON with this exact structure:\n"
            f'{{\n'
            f'  "questions": [\n'
            f'    {{\n'
            f'      "question": "Clear viva question text",\n'
            f'      "category": "one of: {", ".join(categories)}",\n'
            f'      "difficulty": "beginner | intermediate | advanced",\n'
            f'      "topic_tag": "Specific sub-topic from the practical (2-5 words)",\n'
            f'      "expected_key_points": ["key point 1", "key point 2", "key point 3"],\n'
            f'      "ideal_answer": "Concise, technically accurate model viva answer"\n'
            f'    }}\n'
            f'  ]\n'
            f'}}'
        )

        max_tokens = min(8192, max(2500, question_count * 450))
        payload = await gemini.chat_json(
            messages=[{"role": "user", "content": user_prompt}],
            temperature=0.45,
            max_tokens=max_tokens,
            system_prompt=_QUESTION_SYSTEM_PROMPT,
        )

        raw_items = payload.get("questions") if isinstance(payload, dict) else payload
        if not isinstance(raw_items, list) or not raw_items:
            raise GeminiGenerationError(
                "AI did not return a valid list of viva questions. Please try again."
            )

        validated: list[dict[str, Any]] = []
        seen_questions: set[str] = set()

        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            q_text = str(item.get("question") or "").strip()
            ideal = str(item.get("ideal_answer") or "").strip()
            if not q_text or not ideal:
                continue

            norm_q = " ".join(q_text.lower().split())
            if norm_q in seen_questions:
                continue
            seen_questions.add(norm_q)

            raw_points = item.get("expected_key_points")
            key_points = (
                [str(p).strip() for p in raw_points if str(p).strip()][:6]
                if isinstance(raw_points, list)
                else []
            )
            if not key_points:
                key_points = [ideal[:200]]

            topic_tag = str(item.get("topic_tag") or "").strip()[:150] or "Core Concept"

            validated.append(
                {
                    "question_text": q_text,
                    "category": _normalize_category(item.get("category"), categories, idx),
                    "difficulty": _normalize_difficulty(item.get("difficulty"), difficulty, idx),
                    "topic_tag": topic_tag,
                    "expected_key_points": key_points,
                    "ideal_answer": ideal,
                }
            )
            if len(validated) == question_count:
                break

        if len(validated) < question_count:
            logger.warning(
                "Viva generation returned %d valid questions, expected %d",
                len(validated),
                question_count,
            )
            raise GeminiGenerationError(
                f"AI generated {len(validated)} valid questions instead of {question_count}. "
                "Please try generating again."
            )

        return validated

    @staticmethod
    async def evaluate_answer(
        *,
        session: VivaSession,
        question: VivaQuestion,
        student_answer: str,
        gemini: GeminiService,
        practical_context: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate a student's answer using Gemini and validate the response."""
        key_points = parse_json_safe(question.expected_key_points_json, [])
        key_points_text = (
            "\n".join(f"- {pt}" for pt in key_points)
            if isinstance(key_points, list) and key_points
            else f"- {question.ideal_answer}"
        )

        context_block = (
            f"\nPractical Context:\n{practical_context[:2500]}\n"
            if practical_context
            else f"\nSubject: {session.subject}\nTopic: {session.practical_title}\n"
        )

        user_prompt = (
            f"Evaluate the student's viva answer.\n"
            f"{context_block}\n"
            f"Question ({VIVA_CATEGORIES.get(question.category, question.category)} — {question.difficulty}):\n"
            f"{question.question_text}\n\n"
            f"Expected Key Points:\n{key_points_text}\n\n"
            f"Reference Ideal Answer:\n{question.ideal_answer}\n\n"
            f"Student's Submitted Answer:\n{student_answer}\n\n"
            f"Return valid JSON with this exact schema:\n"
            f'{{\n'
            f'  "score": 0.0,\n'
            f'  "correctness": "correct | partially_correct | incorrect",\n'
            f'  "what_was_right": "Points the student explained accurately (or \'None identified\' if incorrect)",\n'
            f'  "missing_or_incorrect": "Key missing details or technical inaccuracies",\n'
            f'  "suggested_improvements": "Actionable advice to make the viva answer stronger",\n'
            f'  "follow_up_question": "One short, natural examiner follow-up question (optional, can be empty string)"\n'
            f'}}'
        )

        raw = await gemini.chat_json(
            messages=[{"role": "user", "content": user_prompt}],
            temperature=0.2,
            max_tokens=1600,
            system_prompt=_EVAL_SYSTEM_PROMPT,
        )

        if not isinstance(raw, dict) or "score" not in raw:
            raise GeminiGenerationError(
                "AI evaluation returned an invalid format. Please submit again."
            )

        try:
            score = float(raw["score"])
        except (TypeError, ValueError) as exc:
            raise GeminiGenerationError(
                "AI evaluation returned an invalid score. Please submit again."
            ) from exc

        score = round(max(0.0, min(10.0, score)), 1)
        correctness = _derive_correctness(score, raw.get("correctness"))

        what_right = str(raw.get("what_was_right") or "").strip()
        missing = str(raw.get("missing_or_incorrect") or "").strip()
        improvements = str(raw.get("suggested_improvements") or "").strip()
        follow_up = str(raw.get("follow_up_question") or "").strip() or None

        if not what_right and not missing and not improvements:
            raise GeminiGenerationError(
                "AI evaluation returned empty feedback. Please submit again."
            )

        return {
            "score": score,
            "correctness": correctness,
            "what_was_right": what_right or "No specific accurate points noted.",
            "missing_or_incorrect": missing or "No major inaccuracies noted.",
            "suggested_improvements": improvements or "Keep explanations concise and precise.",
            "ideal_answer": question.ideal_answer,
            "follow_up_question": follow_up,
        }

    @staticmethod
    async def build_session_summary(
        *,
        session: VivaSession,
        questions: list[VivaQuestion],
        gemini: GeminiService | None = None,
    ) -> dict[str, Any]:
        """
        Compute authoritative numeric summary from persisted answers and optionally
        enrich personalized improvement suggestions via Gemini.
        """
        total_questions = len(questions)
        answered_questions = [q for q in questions if q.answer is not None]
        attempted_count = len(answered_questions)
        unanswered_count = total_questions - attempted_count

        correct_count = sum(1 for q in answered_questions if q.answer.correctness == "correct")
        partial_count = sum(
            1 for q in answered_questions if q.answer.correctness == "partially_correct"
        )
        incorrect_count = sum(1 for q in answered_questions if q.answer.correctness == "incorrect")

        total_score = sum(float(q.answer.score) for q in answered_questions)
        average_score = round(total_score / total_questions, 2) if total_questions else 0.0
        attempted_average = round(total_score / attempted_count, 2) if attempted_count else 0.0
        percentage = round((total_score / (total_questions * 10.0)) * 100.0, 1) if total_questions else 0.0

        # Topic performance aggregation (unanswered counts as 0 so skipped areas are flagged honestly)
        topic_scores: dict[str, list[float]] = defaultdict(list)
        concepts_to_revise: list[str] = []

        for q in questions:
            topic = (q.topic_tag or VIVA_CATEGORIES.get(q.category, q.category)).strip()
            if q.answer is not None:
                topic_scores[topic].append(float(q.answer.score))
                if q.answer.score < 7.0:
                    concepts_to_revise.append(f"{topic}: {q.question_text[:120]}")
            else:
                topic_scores[topic].append(0.0)
                concepts_to_revise.append(f"{topic} (unanswered): {q.question_text[:120]}")

        topic_averages = [
            (topic, round(sum(scores) / len(scores), 1))
            for topic, scores in topic_scores.items()
        ]
        strongest_topics = [
            t for t, avg in sorted(topic_averages, key=lambda x: (-x[1], x[0])) if avg >= 7.0
        ][:4]
        weakest_topics = [
            t for t, avg in sorted(topic_averages, key=lambda x: (x[1], x[0])) if avg < 7.0
        ][:4]

        if attempted_count == 0:
            performance_label = "Not Attempted"
        elif percentage >= 80:
            performance_label = "Excellent"
        elif percentage >= 65:
            performance_label = "Good"
        elif percentage >= 45:
            performance_label = "Needs Revision"
        else:
            performance_label = "Needs Significant Practice"

        overview = (
            f"Attempted {attempted_count} of {total_questions} questions "
            f"({correct_count} correct, {partial_count} partially correct, "
            f"{incorrect_count} incorrect, {unanswered_count} unanswered). "
            f"Overall score: {average_score}/10 ({percentage}%)."
        )
        suggestions: list[str] = []
        if unanswered_count > 0:
            suggestions.append(
                f"Complete all {unanswered_count} unanswered question(s) in a follow-up session before exam day."
            )
        if weakest_topics:
            suggestions.append(
                f"Review weak areas first: {', '.join(weakest_topics)}."
            )
        if not suggestions:
            suggestions.append(
                "Strong performance—practice explaining edge cases and time/space trade-offs concisely aloud."
            )

        # Optionally enrich narrative overview & suggestions with Gemini when >= 1 answer exists
        if gemini is not None and attempted_count > 0:
            try:
                per_q_digest = "\n".join(
                    f"- Q{q.order_index} [{q.topic_tag or q.category}]: "
                    + (
                        f"score={q.answer.score}/10 ({q.answer.correctness}); gap={q.answer.missing_or_incorrect[:150]}"
                        if q.answer is not None
                        else "UNANSWERED"
                    )
                    for q in questions
                )
                summary_prompt = (
                    f"Summarize viva performance for {session.subject} — {session.practical_title}.\n"
                    f"Metrics: attempted={attempted_count}/{total_questions}, "
                    f"overall_avg={average_score}/10 ({percentage}%).\n"
                    f"Breakdown:\n{per_q_digest}\n\n"
                    f'Return JSON: {{"overview": "2-3 sentence assessment", '
                    f'"concepts_to_revise": ["concept 1", "concept 2"], '
                    f'"improvement_suggestions": ["suggestion 1", "suggestion 2", "suggestion 3"]}}'
                )
                ai_summary = await gemini.chat_json(
                    messages=[{"role": "user", "content": summary_prompt}],
                    temperature=0.3,
                    max_tokens=900,
                    system_prompt=_SUMMARY_SYSTEM_PROMPT,
                )
                if isinstance(ai_summary, dict):
                    ai_overview = str(ai_summary.get("overview") or "").strip()
                    if ai_overview:
                        overview = ai_overview
                    ai_concepts = ai_summary.get("concepts_to_revise")
                    if isinstance(ai_concepts, list):
                        cleaned_concepts = [str(c).strip() for c in ai_concepts if str(c).strip()]
                        if cleaned_concepts:
                            concepts_to_revise = cleaned_concepts[:6]
                    ai_suggestions = ai_summary.get("improvement_suggestions")
                    if isinstance(ai_suggestions, list):
                        cleaned_sugg = [str(s).strip() for s in ai_suggestions if str(s).strip()]
                        if cleaned_sugg:
                            suggestions = cleaned_sugg[:5]
            except GeminiError as exc:
                logger.warning("Optional AI summary enrichment skipped: %s", exc)
            except Exception as exc:
                logger.warning("Unexpected error in optional AI summary enrichment: %s", exc)

        return {
            "total_questions": total_questions,
            "attempted_count": attempted_count,
            "unanswered_count": unanswered_count,
            "correct_count": correct_count,
            "partial_count": partial_count,
            "incorrect_count": incorrect_count,
            "average_score": average_score,
            "attempted_average_score": attempted_average,
            "percentage": percentage,
            "performance_label": performance_label,
            "strongest_topics": strongest_topics,
            "weakest_topics": weakest_topics,
            "concepts_to_revise": concepts_to_revise[:6],
            "improvement_suggestions": suggestions,
            "overview": overview,
        }

    @staticmethod
    def serialize_question(question: VivaQuestion, *, reveal_answer: bool) -> dict[str, Any]:
        """
        Serialize a VivaQuestion without leaking ideal_answer prior to submission.
        """
        ans = question.answer
        is_answered = ans is not None
        should_reveal = is_answered or reveal_answer

        data: dict[str, Any] = {
            "id": question.id,
            "order_index": question.order_index,
            "question_text": question.question_text,
            "category": question.category,
            "category_label": VIVA_CATEGORIES.get(question.category, question.category),
            "difficulty": question.difficulty,
            "difficulty_label": VIVA_DIFFICULTIES.get(question.difficulty, question.difficulty),
            "topic_tag": question.topic_tag or "",
            "is_answered": is_answered,
            "answer": None,
        }
        if is_answered and ans is not None:
            data["answer"] = {
                "id": ans.id,
                "student_answer": ans.student_answer,
                "score": ans.score,
                "correctness": ans.correctness,
                "what_was_right": ans.what_was_right,
                "missing_or_incorrect": ans.missing_or_incorrect,
                "suggested_improvements": ans.suggested_improvements,
                "ideal_answer": ans.ideal_answer or question.ideal_answer,
                "follow_up_question": ans.follow_up_question,
                "created_at": ans.created_at.isoformat() if ans.created_at else "",
            }
        elif should_reveal:
            data["ideal_answer"] = question.ideal_answer

        return data

    @staticmethod
    def serialize_session_detail(session: VivaSession) -> dict[str, Any]:
        """Serialize a full VivaSession with questions, answers, and summary."""
        is_completed = session.status == "completed"
        questions = sorted(session.questions, key=lambda q: q.order_index)
        attempted_count = sum(1 for q in questions if q.answer is not None)
        categories = parse_json_safe(session.categories_json, [])
        summary = parse_json_safe(session.summary_json, None) if is_completed else None

        return {
            "id": session.id,
            "practical_id": session.practical_id,
            "practical_title": session.practical_title,
            "subject": session.subject,
            "language": session.language,
            "is_custom_topic": bool(session.is_custom_topic),
            "difficulty": session.difficulty,
            "difficulty_label": VIVA_DIFFICULTIES.get(session.difficulty, session.difficulty),
            "categories": categories if isinstance(categories, list) else [],
            "question_count": session.question_count,
            "attempted_count": attempted_count,
            "current_question_index": session.current_question_index,
            "status": session.status,
            "average_score": session.average_score,
            "percentage": session.percentage,
            "summary": summary,
            "created_at": session.created_at.isoformat() if session.created_at else "",
            "completed_at": session.completed_at.isoformat() if session.completed_at else "",
            "questions": [
                VivaService.serialize_question(q, reveal_answer=is_completed)
                for q in questions
            ],
        }
