"""
Viva Arena Router — interactive AI-powered viva preparation endpoints and view.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import Practical, VivaAnswer, VivaQuestion, VivaSession
from app.schemas import (
    VivaAnswerSubmitRequest,
    VivaProgressUpdateRequest,
    VivaSessionCreateRequest,
)
from app.services.gemini_service import (
    GeminiError,
    GeminiModelMissingError,
    GeminiTimeoutError,
    GeminiUnreachableError,
)
from app.services.viva_service import (
    VIVA_CATEGORIES,
    VIVA_DIFFICULTIES,
    VIVA_QUESTION_COUNTS,
    VivaService,
    build_custom_context,
    build_practical_context,
    parse_json_safe,
)
from app.templating import templates

logger = logging.getLogger("labmate.viva_router")
router = APIRouter(tags=["viva"])

# In-process guards against accidental double-clicks / duplicate concurrent AI calls
_inflight_session_keys: set[str] = set()
_inflight_answer_qids: set[int] = set()
_inflight_complete_sids: set[int] = set()


def get_db(request: Request) -> Session:
    """Yield a database session from the app's session factory."""
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database not initialized.",
        )
    try:
        db = factory()
    except Exception as exc:
        logger.exception("Failed to create database session: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database connection failed due to an internal error.",
        ) from exc
    try:
        yield db
    finally:
        db.close()


def _require_gemini(request: Request):
    """Retrieve initialized GeminiService or raise HTTP 503."""
    gemini = getattr(request.app.state, "gemini", None)
    if not gemini:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not initialized.",
        )
    return gemini


def _raise_gemini_http_error(exc: GeminiError, action: str) -> None:
    """Map GeminiError subclasses to consistent, safe HTTP exceptions."""
    if isinstance(exc, GeminiUnreachableError):
        logger.error("Gemini unreachable during %s: %s", action, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cannot connect to Gemini API. Check your network connection or API key.",
        ) from exc
    if isinstance(exc, GeminiModelMissingError):
        logger.error("Gemini model missing during %s: %s", action, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Configured AI model is unavailable. Check GEMINI_MODEL in .env.",
        ) from exc
    if isinstance(exc, GeminiTimeoutError):
        logger.error("Gemini timed out during %s: %s", action, exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="AI request timed out. Please try again.",
        ) from exc
    logger.error("Gemini error during %s: %s", action, exc)
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=str(exc) if "did not return valid JSON" in str(exc) or "valid questions" in str(exc) else "AI service failed to process the request. Please try again.",
    ) from exc


def _load_session_or_404(db: Session, session_id: int) -> VivaSession:
    """Fetch VivaSession with eager-loaded questions and answers or raise 404."""
    stmt = (
        select(VivaSession)
        .options(selectinload(VivaSession.questions).selectinload(VivaQuestion.answer))
        .where(VivaSession.id == session_id)
    )
    session_obj = db.execute(stmt).scalar_one_or_none()
    if not session_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Viva session #{session_id} not found.",
        )
    return session_obj


def _serialize_session_summary_row(session_obj: VivaSession) -> dict[str, Any]:
    """Build a compact history list item for a VivaSession."""
    summary = parse_json_safe(session_obj.summary_json, {})
    if not isinstance(summary, dict):
        summary = {}
    questions = session_obj.questions or []
    attempted_count = sum(1 for q in questions if q.answer is not None)
    return {
        "id": session_obj.id,
        "practical_id": session_obj.practical_id,
        "practical_title": session_obj.practical_title,
        "subject": session_obj.subject,
        "language": session_obj.language,
        "is_custom_topic": bool(session_obj.is_custom_topic),
        "difficulty": session_obj.difficulty,
        "difficulty_label": VIVA_DIFFICULTIES.get(session_obj.difficulty, session_obj.difficulty),
        "question_count": session_obj.question_count,
        "attempted_count": attempted_count,
        "status": session_obj.status,
        "average_score": session_obj.average_score,
        "percentage": session_obj.percentage,
        "performance_label": summary.get("performance_label") or ("In Progress" if session_obj.status == "in_progress" else "Completed"),
        "created_at": session_obj.created_at.isoformat() if session_obj.created_at else "",
        "created_at_display": session_obj.created_at.strftime("%b %d, %Y %H:%M") if session_obj.created_at else "",
        "completed_at": session_obj.completed_at.isoformat() if session_obj.completed_at else "",
    }


def _list_practicals_for_viva(db: Session) -> list[dict[str, Any]]:
    """Query saved practicals for Viva Arena selection."""
    rows = db.execute(select(Practical).order_by(desc(Practical.updated_at))).scalars().all()
    items = []
    for p in rows:
        sections = parse_json_safe(p.sections_json, {})
        if not isinstance(sections, dict):
            sections = {}
        items.append({
            "id": p.id,
            "subject": p.subject,
            "practical_number": p.practical_number,
            "title": p.title,
            "language": p.language,
            "section_keys": list(sections.keys()),
            "updated_at": p.updated_at.strftime("%b %d, %Y") if p.updated_at else "",
        })
    return items


# ---------------------------------------------------------------------------
# HTML Page Route
# ---------------------------------------------------------------------------

@router.get("/viva-arena", response_class=HTMLResponse)
async def viva_arena_page(request: Request, db: Session = Depends(get_db)):
    """Render the interactive Viva Arena examination workspace."""
    try:
        practicals = _list_practicals_for_viva(db)
        sessions = (
            db.execute(
                select(VivaSession)
                .options(selectinload(VivaSession.questions).selectinload(VivaQuestion.answer))
                .order_by(desc(VivaSession.created_at))
                .limit(30)
            )
            .scalars()
            .all()
        )
        history = [_serialize_session_summary_row(s) for s in sessions]
    except Exception as exc:
        logger.exception("Failed to load Viva Arena initial data: %s", exc)
        practicals = []
        history = []

    return templates.TemplateResponse(
        request,
        "viva_arena.html",
        {
            "page": "viva-arena",
            "practicals": practicals,
            "difficulties": VIVA_DIFFICULTIES,
            "categories": VIVA_CATEGORIES,
            "question_counts": VIVA_QUESTION_COUNTS,
            "history": history,
        },
    )


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@router.get("/api/viva/practicals")
async def get_viva_practicals(db: Session = Depends(get_db)):
    """Return available saved practicals for Viva Arena selection."""
    try:
        return {"success": True, "practicals": _list_practicals_for_viva(db)}
    except Exception as exc:
        logger.exception("Failed to list practicals for viva: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load practicals due to an internal database error.",
        ) from exc


@router.post("/api/viva/sessions", status_code=status.HTTP_201_CREATED)
async def create_viva_session(
    request: Request,
    payload: VivaSessionCreateRequest,
    db: Session = Depends(get_db),
):
    """Generate viva questions via Gemini and persist a new VivaSession."""
    gemini = _require_gemini(request)

    if payload.practical_id is not None:
        practical = db.get(Practical, payload.practical_id)
        if not practical:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Practical #{payload.practical_id} not found.",
            )
        practical_title = practical.title
        subject = practical.subject
        language = practical.language
        is_custom = False
        context_text = build_practical_context(practical)
        dedup_key = f"p:{practical.id}:{payload.difficulty}:{payload.question_count}:{','.join(payload.categories)}"
    else:
        practical_title = payload.custom_topic or ""
        subject = payload.custom_subject or "General Engineering Lab"
        language = None
        is_custom = True
        context_text = build_custom_context(subject, practical_title, payload.custom_context)
        dedup_key = f"c:{subject}:{practical_title}:{payload.difficulty}:{payload.question_count}"

    if dedup_key in _inflight_session_keys:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A matching viva session is already being generated. Please wait.",
        )

    _inflight_session_keys.add(dedup_key)
    try:
        generated = await VivaService.generate_questions(
            context_text=context_text,
            difficulty=payload.difficulty,
            categories=list(payload.categories),
            question_count=payload.question_count,
            gemini=gemini,
        )

        session_obj = VivaSession(
            practical_id=payload.practical_id,
            practical_title=practical_title,
            subject=subject,
            language=language,
            is_custom_topic=is_custom,
            difficulty=payload.difficulty,
            categories_json=json.dumps(list(payload.categories)),
            question_count=len(generated),
            current_question_index=0,
            status="in_progress",
        )
        db.add(session_obj)
        db.flush()

        for idx, item in enumerate(generated, start=1):
            db.add(
                VivaQuestion(
                    session_id=session_obj.id,
                    order_index=idx,
                    question_text=item["question_text"],
                    category=item["category"],
                    difficulty=item["difficulty"],
                    topic_tag=item["topic_tag"],
                    expected_key_points_json=json.dumps(item["expected_key_points"]),
                    ideal_answer=item["ideal_answer"],
                )
            )

        db.commit()
        persisted = _load_session_or_404(db, session_obj.id)
        return {
            "success": True,
            "session": VivaService.serialize_session_detail(persisted),
        }
    except HTTPException:
        db.rollback()
        raise
    except GeminiError as exc:
        db.rollback()
        _raise_gemini_http_error(exc, "viva question generation")
    except Exception as exc:
        db.rollback()
        logger.exception("Unexpected error creating viva session: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create viva session due to an internal error.",
        ) from exc
    finally:
        _inflight_session_keys.discard(dedup_key)


@router.get("/api/viva/sessions")
async def list_viva_sessions(db: Session = Depends(get_db)):
    """List saved viva sessions ordered by most recent."""
    try:
        rows = (
            db.execute(
                select(VivaSession)
                .options(selectinload(VivaSession.questions).selectinload(VivaQuestion.answer))
                .order_by(desc(VivaSession.created_at))
            )
            .scalars()
            .all()
        )
        return {
            "success": True,
            "sessions": [_serialize_session_summary_row(s) for s in rows],
        }
    except Exception as exc:
        logger.exception("Failed to list viva sessions: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load viva history due to an internal database error.",
        ) from exc


@router.get("/api/viva/sessions/{session_id}")
async def get_viva_session(session_id: int, db: Session = Depends(get_db)):
    """Retrieve a single viva session with questions, submitted answers, and summary."""
    try:
        session_obj = _load_session_or_404(db, session_id)
        return {
            "success": True,
            "session": VivaService.serialize_session_detail(session_obj),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to retrieve viva session %d: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve viva session due to an internal error.",
        ) from exc


@router.get("/api/viva/sessions/{session_id}/questions")
async def get_viva_session_questions(session_id: int, db: Session = Depends(get_db)):
    """Retrieve ordered questions for a viva session without leaking hidden answers."""
    try:
        session_obj = _load_session_or_404(db, session_id)
        is_completed = session_obj.status == "completed"
        questions = sorted(session_obj.questions, key=lambda q: q.order_index)
        return {
            "success": True,
            "session_id": session_obj.id,
            "status": session_obj.status,
            "current_question_index": session_obj.current_question_index,
            "questions": [
                VivaService.serialize_question(q, reveal_answer=is_completed)
                for q in questions
            ],
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to fetch questions for session %d: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve session questions due to an internal error.",
        ) from exc


@router.patch("/api/viva/sessions/{session_id}/progress")
async def update_viva_progress(
    session_id: int,
    payload: VivaProgressUpdateRequest,
    db: Session = Depends(get_db),
):
    """Persist the active question index as the student navigates."""
    try:
        session_obj = _load_session_or_404(db, session_id)
        if payload.current_question_index >= session_obj.question_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Question index out of bounds for this session.",
            )
        session_obj.current_question_index = payload.current_question_index
        db.commit()
        return {
            "success": True,
            "current_question_index": session_obj.current_question_index,
        }
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to update progress for session %d: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update session progress.",
        ) from exc


@router.post("/api/viva/sessions/{session_id}/questions/{question_id}/answer")
async def submit_viva_answer(
    request: Request,
    session_id: int,
    question_id: int,
    payload: VivaAnswerSubmitRequest,
    db: Session = Depends(get_db),
):
    """Submit a student answer, evaluate via Gemini, and persist feedback."""
    gemini = _require_gemini(request)
    session_obj = _load_session_or_404(db, session_id)

    if session_obj.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This viva session has already been completed.",
        )

    question = next((q for q in session_obj.questions if q.id == question_id), None)
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Question #{question_id} not found in viva session #{session_id}.",
        )

    if question.answer is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An answer has already been submitted for this question.",
        )

    if question_id in _inflight_answer_qids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This answer is already being evaluated. Please wait.",
        )

    _inflight_answer_qids.add(question_id)
    try:
        practical_context = None
        if session_obj.practical_id is not None:
            practical = db.get(Practical, session_obj.practical_id)
            if practical:
                practical_context = build_practical_context(practical)

        evaluation = await VivaService.evaluate_answer(
            session=session_obj,
            question=question,
            student_answer=payload.answer,
            gemini=gemini,
            practical_context=practical_context,
        )

        answer_row = VivaAnswer(
            session_id=session_obj.id,
            question_id=question.id,
            student_answer=payload.answer,
            score=evaluation["score"],
            correctness=evaluation["correctness"],
            what_was_right=evaluation["what_was_right"],
            missing_or_incorrect=evaluation["missing_or_incorrect"],
            suggested_improvements=evaluation["suggested_improvements"],
            ideal_answer=evaluation["ideal_answer"],
            follow_up_question=evaluation["follow_up_question"],
        )
        db.add(answer_row)
        session_obj.current_question_index = max(0, question.order_index - 1)
        db.commit()

        refreshed = _load_session_or_404(db, session_id)
        updated_q = next(q for q in refreshed.questions if q.id == question_id)
        attempted_count = sum(1 for q in refreshed.questions if q.answer is not None)

        return {
            "success": True,
            "question": VivaService.serialize_question(updated_q, reveal_answer=True),
            "attempted_count": attempted_count,
            "question_count": refreshed.question_count,
        }
    except IntegrityError as exc:
        db.rollback()
        logger.warning("Duplicate answer blocked for question %d: %s", question_id, exc)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An answer has already been submitted for this question.",
        ) from exc
    except HTTPException:
        db.rollback()
        raise
    except GeminiError as exc:
        db.rollback()
        _raise_gemini_http_error(exc, "viva answer evaluation")
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to evaluate answer for question %d: %s", question_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to evaluate answer due to an internal error.",
        ) from exc
    finally:
        _inflight_answer_qids.discard(question_id)


@router.post("/api/viva/sessions/{session_id}/complete")
async def complete_viva_session(
    request: Request,
    session_id: int,
    db: Session = Depends(get_db),
):
    """Complete a viva session, compute summary metrics, and persist results."""
    session_obj = _load_session_or_404(db, session_id)
    if session_obj.status == "completed":
        return {
            "success": True,
            "session": VivaService.serialize_session_detail(session_obj),
        }

    if session_id in _inflight_complete_sids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session completion is already in progress.",
        )

    _inflight_complete_sids.add(session_id)
    try:
        gemini = getattr(request.app.state, "gemini", None)
        questions = sorted(session_obj.questions, key=lambda q: q.order_index)
        summary = await VivaService.build_session_summary(
            session=session_obj,
            questions=questions,
            gemini=gemini,
        )

        session_obj.status = "completed"
        session_obj.average_score = summary["average_score"]
        session_obj.percentage = summary["percentage"]
        session_obj.summary_json = json.dumps(summary)
        session_obj.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)

        db.commit()
        completed = _load_session_or_404(db, session_id)
        return {
            "success": True,
            "session": VivaService.serialize_session_detail(completed),
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to complete viva session %d: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete viva session due to an internal error.",
        ) from exc
    finally:
        _inflight_complete_sids.discard(session_id)


@router.get("/api/viva/sessions/{session_id}/summary")
async def get_viva_session_summary(session_id: int, db: Session = Depends(get_db)):
    """Retrieve the summary of a completed viva session."""
    session_obj = _load_session_or_404(db, session_id)
    if session_obj.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Session is still in progress. Complete the session to view its summary.",
        )
    summary = parse_json_safe(session_obj.summary_json, {})
    return {
        "success": True,
        "session_id": session_obj.id,
        "summary": summary,
    }


@router.delete("/api/viva/sessions/{session_id}")
async def delete_viva_session(session_id: int, db: Session = Depends(get_db)):
    """Delete a saved viva session and its associated questions/answers."""
    try:
        session_obj = db.get(VivaSession, session_id)
        if not session_obj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Viva session #{session_id} not found.",
            )
        db.delete(session_obj)
        db.commit()
        return {"success": True, "message": f"Viva session #{session_id} deleted."}
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to delete viva session %d: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete viva session due to an internal database error.",
        ) from exc
