/**
 * Viva Arena Controller
 *
 * Manages practical/topic selection, AI session generation, interactive exam
 * navigation, answer submission & conceptual evaluation, summaries, and history.
 * Uses strictly safe DOM APIs (createElement + textContent) for all dynamic data.
 */

'use strict';

(() => {
  const state = {
    sourceMode: 'practical',
    activeSession: null,
    currentIndex: 0,
    history: [],
    pendingDeleteSessionId: null,
    isGenerating: false,
    isSubmittingAnswer: false,
    isCompleting: false,
  };

  function el(tag, className, textContent) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (textContent !== undefined && textContent !== null) {
      node.textContent = String(textContent);
    }
    return node;
  }

  function showError(bannerId, message) {
    const banner = document.getElementById(bannerId);
    if (!banner) return;
    if (message) {
      banner.textContent = message;
      banner.style.display = 'block';
    } else {
      banner.textContent = '';
      banner.style.display = 'none';
    }
  }

  function switchView(viewName) {
    const views = {
      setup: document.getElementById('viva-setup-view'),
      loading: document.getElementById('viva-loading-view'),
      exam: document.getElementById('viva-exam-view'),
      summary: document.getElementById('viva-summary-view'),
      history: document.getElementById('viva-history-view'),
    };
    Object.entries(views).forEach(([key, node]) => {
      if (node) node.style.display = key === viewName ? 'block' : 'none';
    });

    const tabSetup = document.getElementById('tab-viva-setup');
    const tabExam = document.getElementById('tab-viva-exam');
    const tabHistory = document.getElementById('tab-viva-history');

    if (tabSetup) {
      const active = viewName === 'setup' || viewName === 'loading';
      tabSetup.classList.toggle('active', active);
      tabSetup.setAttribute('aria-selected', String(active));
    }
    if (tabExam) {
      const hasInProgress = Boolean(state.activeSession && state.activeSession.status === 'in_progress');
      tabExam.style.display = hasInProgress ? 'inline-flex' : 'none';
      const active = viewName === 'exam';
      tabExam.classList.toggle('active', active);
      tabExam.setAttribute('aria-selected', String(active));
    }
    if (tabHistory) {
      const active = viewName === 'history' || viewName === 'summary';
      tabHistory.classList.toggle('active', active);
      tabHistory.setAttribute('aria-selected', String(active));
    }
  }

  function renderFormattedQuestion(container, rawText) {
    container.replaceChildren();
    const text = String(rawText || '');
    const fenceRegex = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;
    let lastIndex = 0;
    let match;

    while ((match = fenceRegex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        const before = text.slice(lastIndex, match.index).trim();
        if (before) {
          container.appendChild(el('p', null, before));
        }
      }
      const pre = el('pre', 'viva-question-code');
      const code = el('code', null, match[2].replace(/\s+$/, ''));
      pre.appendChild(code);
      container.appendChild(pre);
      lastIndex = fenceRegex.lastIndex;
    }

    if (lastIndex < text.length) {
      const tail = text.slice(lastIndex).trim();
      if (tail) {
        container.appendChild(el('p', null, tail));
      }
    }

    if (!container.hasChildNodes()) {
      container.appendChild(el('p', null, text));
    }
  }

  function setSourceMode(mode) {
    state.sourceMode = mode;
    const pracPanel = document.getElementById('viva-source-practical');
    const customPanel = document.getElementById('viva-source-custom');
    const btnPrac = document.getElementById('src-btn-practical');
    const btnCustom = document.getElementById('src-btn-custom');

    if (pracPanel) pracPanel.style.display = mode === 'practical' ? 'block' : 'none';
    if (customPanel) customPanel.style.display = mode === 'custom' ? 'block' : 'none';
    if (btnPrac) btnPrac.classList.toggle('active', mode === 'practical');
    if (btnCustom) btnCustom.classList.toggle('active', mode === 'custom');
    showError('viva-setup-error', '');
  }

  function initSetupControls() {
    const selectedIdInput = document.getElementById('selected-practical-id');
    const hasPracticals = Boolean(selectedIdInput && selectedIdInput.value);
    setSourceMode(hasPracticals ? 'practical' : 'custom');

    document.getElementById('src-btn-practical')?.addEventListener('click', () => setSourceMode('practical'));
    document.getElementById('src-btn-custom')?.addEventListener('click', () => setSourceMode('custom'));
    document.getElementById('btn-switch-custom')?.addEventListener('click', () => setSourceMode('custom'));

    const practicalList = document.getElementById('viva-practical-list');
    if (practicalList) {
      practicalList.addEventListener('click', (e) => {
        const option = e.target.closest('.viva-practical-option');
        if (!option) return;
        practicalList.querySelectorAll('.viva-practical-option').forEach(btn => {
          btn.classList.remove('selected');
          btn.setAttribute('aria-selected', 'false');
        });
        option.classList.add('selected');
        option.setAttribute('aria-selected', 'true');
        if (selectedIdInput) selectedIdInput.value = option.dataset.practicalId || '';
      });
    }

    const practicalSearch = document.getElementById('viva-practical-search');
    if (practicalSearch && practicalList) {
      practicalSearch.addEventListener('input', (e) => {
        const term = e.target.value.trim().toLowerCase();
        practicalList.querySelectorAll('.viva-practical-option').forEach(opt => {
          const hay = opt.dataset.search || '';
          opt.style.display = !term || hay.includes(term) ? '' : 'none';
        });
      });
    }

    const diffGroup = document.getElementById('viva-difficulty-group');
    const diffInput = document.getElementById('viva-difficulty-value');
    if (diffGroup && diffInput) {
      diffGroup.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-difficulty]');
        if (!btn) return;
        diffInput.value = btn.dataset.difficulty;
        diffGroup.querySelectorAll('[data-difficulty]').forEach(opt => {
          const active = opt === btn;
          opt.classList.toggle('active', active);
          opt.setAttribute('aria-checked', String(active));
        });
      });
    }

    const countGroup = document.getElementById('viva-count-group');
    const countInput = document.getElementById('viva-count-value');
    if (countGroup && countInput) {
      countGroup.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-count]');
        if (!btn) return;
        countInput.value = btn.dataset.count;
        countGroup.querySelectorAll('[data-count]').forEach(opt => {
          const active = opt === btn;
          opt.classList.toggle('active', active);
          opt.setAttribute('aria-checked', String(active));
        });
      });
    }

    const catGroup = document.getElementById('viva-categories-group');
    if (catGroup) {
      catGroup.addEventListener('change', (e) => {
        if (e.target.name === 'viva_categories') {
          e.target.closest('.checkbox-pill')?.classList.toggle('checked', e.target.checked);
        }
      });
    }

    document.getElementById('btn-cats-all')?.addEventListener('click', () => {
      document.querySelectorAll('input[name="viva_categories"]').forEach(cb => {
        cb.checked = true;
        cb.closest('.checkbox-pill')?.classList.add('checked');
      });
    });

    document.getElementById('btn-cats-clear')?.addEventListener('click', () => {
      document.querySelectorAll('input[name="viva_categories"]').forEach(cb => {
        cb.checked = false;
        cb.closest('.checkbox-pill')?.classList.remove('checked');
      });
    });

    document.getElementById('viva-start-btn')?.addEventListener('click', startVivaSession);
  }

  async function startVivaSession() {
    if (state.isGenerating) return;
    showError('viva-setup-error', '');

    const categories = Array.from(
      document.querySelectorAll('input[name="viva_categories"]:checked')
    ).map(cb => cb.value);

    if (categories.length === 0) {
      showError('viva-setup-error', 'Please select at least one question category.');
      return;
    }

    const difficulty = document.getElementById('viva-difficulty-value')?.value || 'mixed';
    const questionCount = parseInt(document.getElementById('viva-count-value')?.value || '5', 10);

    const payload = {
      difficulty,
      categories,
      question_count: questionCount,
    };

    if (state.sourceMode === 'practical') {
      const pid = parseInt(document.getElementById('selected-practical-id')?.value || '0', 10);
      if (!pid) {
        showError('viva-setup-error', 'Please select a saved practical or switch to Custom Topic.');
        return;
      }
      payload.practical_id = pid;
    } else {
      const customSubject = (document.getElementById('viva-custom-subject')?.value || '').trim();
      const customTopic = (document.getElementById('viva-custom-topic')?.value || '').trim();
      const customContext = (document.getElementById('viva-custom-context')?.value || '').trim();
      if (!customTopic) {
        showError('viva-setup-error', 'Please enter a topic name for your custom viva.');
        document.getElementById('viva-custom-topic')?.focus();
        return;
      }
      payload.custom_subject = customSubject || 'General Engineering Lab';
      payload.custom_topic = customTopic;
      payload.custom_context = customContext || null;
    }

    state.isGenerating = true;
    const startBtn = document.getElementById('viva-start-btn');
    if (startBtn) setLoading(startBtn, true, '🎯 Start Viva Examination');
    switchView('loading');

    try {
      const resp = await fetch('/api/viva/sessions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || 'Failed to generate viva session.');
      }

      state.activeSession = data.session;
      state.currentIndex = data.session.current_question_index || 0;
      renderExamView();
      switchView('exam');
      refreshHistoryList();
      Toast.success(`Generated ${data.session.question_count} viva questions.`);
    } catch (err) {
      switchView('setup');
      showError('viva-setup-error', err.message || 'Could not start viva session.');
      Toast.error(err.message || 'Failed to generate viva questions');
    } finally {
      state.isGenerating = false;
      if (startBtn) setLoading(startBtn, false, '🎯 Start Viva Examination');
    }
  }

  function renderExamView() {
    const session = state.activeSession;
    if (!session || !Array.isArray(session.questions) || session.questions.length === 0) return;

    const total = session.questions.length;
    if (state.currentIndex < 0) state.currentIndex = 0;
    if (state.currentIndex >= total) state.currentIndex = total - 1;

    const q = session.questions[state.currentIndex];
    const answeredCount = session.questions.filter(item => item.is_answered).length;
    const pct = Math.round((answeredCount / total) * 100);

    document.getElementById('exam-badge-subject').textContent = session.subject;
    document.getElementById('exam-badge-difficulty').textContent = session.difficulty_label;
    document.getElementById('exam-badge-progress-pill').textContent = `${answeredCount}/${total} Answered`;
    document.getElementById('exam-session-title').textContent = session.practical_title;
    document.getElementById('exam-question-counter').textContent = `Question ${state.currentIndex + 1} of ${total}`;
    document.getElementById('exam-answered-counter').textContent = `${answeredCount} of ${total} answered`;

    const progressFill = document.getElementById('exam-progress-fill');
    const progressBar = document.getElementById('exam-progress-bar');
    if (progressFill) progressFill.style.width = `${pct}%`;
    if (progressBar) progressBar.setAttribute('aria-valuenow', String(pct));

    // Question navigation dots
    const nav = document.getElementById('exam-question-nav');
    if (nav) {
      nav.replaceChildren();
      session.questions.forEach((item, idx) => {
        const dotBtn = el('button', 'viva-q-dot', String(idx + 1));
        dotBtn.type = 'button';
        dotBtn.title = `Question ${idx + 1}${item.is_answered ? ' (Answered)' : ''}`;
        dotBtn.setAttribute('aria-label', `Go to question ${idx + 1}`);
        if (item.is_answered) dotBtn.classList.add('answered');
        if (idx === state.currentIndex) dotBtn.classList.add('current');
        dotBtn.addEventListener('click', () => navigateToQuestion(idx));
        nav.appendChild(dotBtn);
      });
    }

    document.getElementById('q-badge-number').textContent = `Question ${q.order_index}`;
    document.getElementById('q-badge-category').textContent = q.category_label || q.category;
    document.getElementById('q-badge-difficulty').textContent = q.difficulty_label || q.difficulty;
    document.getElementById('q-badge-topic').textContent = q.topic_tag || session.subject;

    const qTextEl = document.getElementById('exam-question-text');
    renderFormattedQuestion(qTextEl, q.question_text);
    showError('viva-exam-error', '');

    const answerForm = document.getElementById('exam-answer-form');
    const fbPanel = document.getElementById('exam-feedback-panel');
    const answerInput = document.getElementById('viva-answer-input');

    const prevBtn = document.getElementById('viva-prev-btn');
    const nextBtn = document.getElementById('viva-next-btn');
    const fbPrevBtn = document.getElementById('viva-fb-prev-btn');
    const fbNextBtn = document.getElementById('viva-fb-next-btn');
    const fbFinishBtn = document.getElementById('viva-fb-finish-btn');

    if (q.is_answered && q.answer) {
      if (answerForm) answerForm.style.display = 'none';
      if (fbPanel) fbPanel.style.display = 'flex';

      const ans = q.answer;
      const pill = document.getElementById('fb-score-pill');
      const corrMap = {
        correct: { label: 'Correct', cls: 'viva-score-pill--correct' },
        partially_correct: { label: 'Partially Correct', cls: 'viva-score-pill--partial' },
        incorrect: { label: 'Incorrect', cls: 'viva-score-pill--incorrect' },
      };
      const meta = corrMap[ans.correctness] || corrMap.partially_correct;
      if (pill) {
        pill.className = `viva-score-pill ${meta.cls}`;
        pill.textContent = `${ans.score} / 10 · ${meta.label}`;
      }

      document.getElementById('fb-student-answer').textContent = ans.student_answer;
      document.getElementById('fb-right').textContent = ans.what_was_right;
      document.getElementById('fb-missing').textContent = ans.missing_or_incorrect;
      document.getElementById('fb-improvements').textContent = ans.suggested_improvements;
      document.getElementById('fb-ideal').textContent = ans.ideal_answer;

      const followWrap = document.getElementById('fb-followup-wrap');
      const followBody = document.getElementById('fb-followup');
      if (ans.follow_up_question && followWrap && followBody) {
        followBody.textContent = ans.follow_up_question;
        followWrap.style.display = 'block';
      } else if (followWrap) {
        followWrap.style.display = 'none';
      }

      if (fbPrevBtn) fbPrevBtn.disabled = state.currentIndex === 0;
      const isLast = state.currentIndex === total - 1;
      if (fbNextBtn) fbNextBtn.style.display = isLast ? 'none' : 'inline-flex';
      if (fbFinishBtn) fbFinishBtn.style.display = isLast ? 'inline-flex' : 'none';
    } else {
      if (answerForm) answerForm.style.display = 'block';
      if (fbPanel) fbPanel.style.display = 'none';
      if (answerInput) answerInput.value = '';
      if (prevBtn) prevBtn.disabled = state.currentIndex === 0;
      if (nextBtn) nextBtn.disabled = state.currentIndex === total - 1;
    }
  }

  async function navigateToQuestion(newIndex) {
    const session = state.activeSession;
    if (!session || newIndex < 0 || newIndex >= session.questions.length) return;
    state.currentIndex = newIndex;
    renderExamView();

    if (session.status === 'in_progress') {
      try {
        await fetch(`/api/viva/sessions/${session.id}/progress`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ current_question_index: newIndex }),
        });
      } catch {
        // Non-blocking progress sync
      }
    }
  }

  async function submitCurrentAnswer() {
    if (state.isSubmittingAnswer) return;
    const session = state.activeSession;
    if (!session) return;
    const q = session.questions[state.currentIndex];
    if (!q || q.is_answered) return;

    const answerInput = document.getElementById('viva-answer-input');
    const answerText = (answerInput?.value || '').trim();
    showError('viva-exam-error', '');

    if (!answerText) {
      showError('viva-exam-error', 'Please type your answer before submitting.');
      answerInput?.focus();
      return;
    }

    state.isSubmittingAnswer = true;
    const submitBtn = document.getElementById('viva-submit-answer-btn');
    if (submitBtn) setLoading(submitBtn, true, 'Submit Answer');

    try {
      const resp = await fetch(`/api/viva/sessions/${session.id}/questions/${q.id}/answer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answer: answerText }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || 'Failed to evaluate answer.');
      }

      session.questions[state.currentIndex] = data.question;
      renderExamView();
      refreshHistoryList();
      Toast.success(`Evaluated: ${data.question.answer.score} / 10`);
    } catch (err) {
      showError('viva-exam-error', err.message || 'Evaluation failed. Your answer was preserved—please try again.');
      Toast.error(err.message || 'Evaluation failed');
    } finally {
      state.isSubmittingAnswer = false;
      if (submitBtn) setLoading(submitBtn, false, 'Submit Answer');
    }
  }

  function promptEndSession() {
    const session = state.activeSession;
    if (!session) return;
    const total = session.questions.length;
    const answered = session.questions.filter(q => q.is_answered).length;
    const unanswered = total - answered;

    const textEl = document.getElementById('viva-end-modal-text');
    if (textEl) {
      textEl.textContent = unanswered > 0
        ? `You have answered ${answered} of ${total} questions (${unanswered} unanswered). Unanswered questions will count as 0 in your final score. End session and generate your summary?`
        : `All ${total} questions have been answered. Generate your final performance summary now?`;
    }
    document.getElementById('viva-end-modal')?.classList.add('open');
  }

  async function confirmEndSession() {
    if (state.isCompleting) return;
    const session = state.activeSession;
    if (!session) return;

    state.isCompleting = true;
    const confirmBtn = document.getElementById('viva-end-confirm-btn');
    if (confirmBtn) setLoading(confirmBtn, true, 'End & Generate Summary');

    try {
      const resp = await fetch(`/api/viva/sessions/${session.id}/complete`, {
        method: 'POST',
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || 'Failed to complete viva session.');
      }

      document.getElementById('viva-end-modal')?.classList.remove('open');
      state.activeSession = data.session;
      renderSummaryView(data.session);
      switchView('summary');
      refreshHistoryList();
      Toast.success('Viva session completed!');
    } catch (err) {
      Toast.error(err.message || 'Could not complete session');
    } finally {
      state.isCompleting = false;
      if (confirmBtn) setLoading(confirmBtn, false, 'End & Generate Summary');
    }
  }

  function renderListBlock(container, items, emptyFallback) {
    container.replaceChildren();
    if (!items || items.length === 0) {
      container.textContent = emptyFallback;
      return;
    }
    const ul = el('ul');
    ul.style.paddingLeft = '18px';
    ul.style.margin = '0';
    items.forEach(item => {
      ul.appendChild(el('li', null, item));
    });
    container.appendChild(ul);
  }

  function renderSummaryView(session) {
    const summary = session.summary || {};
    document.getElementById('summary-badge-subject').textContent = session.subject;
    document.getElementById('summary-badge-difficulty').textContent = session.difficulty_label;
    document.getElementById('summary-badge-result').textContent = summary.performance_label || 'Completed';
    document.getElementById('summary-title').textContent = session.practical_title;
    document.getElementById('summary-date').textContent = session.completed_at
      ? `Completed on ${new Date(session.completed_at).toLocaleString()}`
      : 'Completed session';

    const avgScore = summary.average_score ?? session.average_score ?? 0;
    const attemptedAvg = summary.attempted_average_score ?? 0;
    const pct = summary.percentage ?? session.percentage ?? 0;
    const attempted = summary.attempted_count ?? session.attempted_count ?? 0;
    const total = summary.total_questions ?? session.question_count ?? 0;
    const unanswered = summary.unanswered_count ?? (total - attempted);

    document.getElementById('summary-avg-score').textContent = `${avgScore} / 10`;
    document.getElementById('summary-attempted-avg').textContent = `Attempted avg: ${attemptedAvg} / 10`;
    document.getElementById('summary-percentage').textContent = `${pct}%`;
    document.getElementById('summary-perf-label').textContent = summary.performance_label || 'Completed';
    document.getElementById('summary-attempted').textContent = `${attempted} / ${total}`;
    document.getElementById('summary-unanswered-note').textContent = `${unanswered} unanswered`;
    document.getElementById('summary-correct-count').textContent = `${summary.correct_count ?? 0} Correct`;
    document.getElementById('summary-breakdown-sub').textContent =
      `${summary.partial_count ?? 0} Partial · ${summary.incorrect_count ?? 0} Incorrect`;

    document.getElementById('summary-overview').textContent = summary.overview || '';

    renderListBlock(
      document.getElementById('summary-strongest'),
      summary.strongest_topics,
      'No topics scored 7.0+ yet.'
    );
    renderListBlock(
      document.getElementById('summary-weakest'),
      summary.weakest_topics,
      'No weak topics flagged.'
    );
    renderListBlock(
      document.getElementById('summary-revise'),
      summary.concepts_to_revise,
      'All covered concepts were answered solidly.'
    );
    renderListBlock(
      document.getElementById('summary-suggestions'),
      summary.improvement_suggestions,
      'Keep practicing concise technical explanations.'
    );

    const reviewWrap = document.getElementById('summary-questions-review');
    reviewWrap.replaceChildren();

    (session.questions || []).forEach(q => {
      const card = el('div', 'viva-review-item');

      const topRow = el('div', 'flex items-center justify-between flex-wrap gap-sm mb-sm');
      const badges = el('div', 'flex items-center gap-xs flex-wrap');
      badges.appendChild(el('span', 'badge badge--lime', `Q${q.order_index}`));
      badges.appendChild(el('span', 'badge badge--violet', q.category_label || q.category));
      badges.appendChild(el('span', 'badge badge--orange', q.difficulty_label || q.difficulty));
      if (q.topic_tag) badges.appendChild(el('span', 'badge badge--muted', q.topic_tag));
      topRow.appendChild(badges);

      if (q.is_answered && q.answer) {
        const cls = q.answer.correctness === 'correct'
          ? 'viva-score-pill--correct'
          : q.answer.correctness === 'partially_correct'
            ? 'viva-score-pill--partial'
            : 'viva-score-pill--incorrect';
        topRow.appendChild(el('span', `viva-score-pill ${cls}`, `${q.answer.score} / 10`));
      } else {
        topRow.appendChild(el('span', 'badge badge--muted', 'Unanswered (0 / 10)'));
      }
      card.appendChild(topRow);

      const qBody = el('div', 'viva-question-text');
      qBody.style.margin = '8px 0 12px';
      renderFormattedQuestion(qBody, q.question_text);
      card.appendChild(qBody);

      const grid = el('div', 'viva-feedback-grid');

      const ansBox = el('div', 'viva-feedback-box');
      ansBox.appendChild(el('div', 'viva-feedback-box__title', 'Your Answer'));
      ansBox.appendChild(
        el(
          'div',
          'viva-feedback-box__body',
          q.is_answered && q.answer ? q.answer.student_answer : 'Not answered.'
        )
      );
      grid.appendChild(ansBox);

      const idealBox = el('div', 'viva-feedback-box');
      idealBox.appendChild(el('div', 'viva-feedback-box__title', 'Ideal Answer'));
      idealBox.appendChild(
        el(
          'div',
          'viva-feedback-box__body',
          (q.answer && q.answer.ideal_answer) || q.ideal_answer || ''
        )
      );
      grid.appendChild(idealBox);

      if (q.is_answered && q.answer) {
        const rightBox = el('div', 'viva-feedback-box');
        rightBox.appendChild(el('div', 'viva-feedback-box__title', 'What Was Right'));
        rightBox.appendChild(el('div', 'viva-feedback-box__body', q.answer.what_was_right));
        grid.appendChild(rightBox);

        const gapBox = el('div', 'viva-feedback-box');
        gapBox.appendChild(el('div', 'viva-feedback-box__title', 'Missing / Improvements'));
        gapBox.appendChild(
          el(
            'div',
            'viva-feedback-box__body',
            `${q.answer.missing_or_incorrect}\n\nTip: ${q.answer.suggested_improvements}`
          )
        );
        grid.appendChild(gapBox);
      }

      card.appendChild(grid);
      reviewWrap.appendChild(card);
    });
  }

  function renderHistoryList(sessions) {
    state.history = sessions || [];
    const countEl = document.getElementById('viva-history-count');
    if (countEl) countEl.textContent = String(state.history.length);

    const completed = state.history.filter(s => s.status === 'completed');
    const avgPct = completed.length > 0
      ? (completed.reduce((acc, s) => acc + (Number(s.percentage) || 0), 0) / completed.length).toFixed(1)
      : null;
    const totalAttempted = state.history.reduce((acc, s) => acc + (Number(s.attempted_count) || 0), 0);

    document.getElementById('hist-total-sessions').textContent = String(state.history.length);
    document.getElementById('hist-completed-sessions').textContent = String(completed.length);
    document.getElementById('hist-avg-pct').textContent = avgPct !== null ? `${avgPct}%` : '—';
    document.getElementById('hist-total-attempted').textContent = String(totalAttempted);

    const container = document.getElementById('viva-history-container');
    if (!container) return;

    if (state.history.length === 0) {
      const emptyCard = el('div', 'card');
      const emptyState = el('div', 'empty-state');
      emptyState.appendChild(el('div', 'empty-state__icon', '🎯'));
      emptyState.appendChild(el('div', 'empty-state__title', 'No Viva Sessions Yet'));
      emptyState.appendChild(
        el(
          'div',
          'empty-state__text',
          'Start a viva examination from New Viva Setup to track your scores and review feedback.'
        )
      );
      const startBtn = el('button', 'btn btn--primary btn--sm mt-md', 'Create First Viva');
      startBtn.type = 'button';
      startBtn.addEventListener('click', () => switchView('setup'));
      emptyState.appendChild(startBtn);
      emptyCard.appendChild(emptyState);
      container.replaceChildren(emptyCard);
      return;
    }

    const fragment = document.createDocumentFragment();
    state.history.forEach(item => {
      const row = el('div', 'viva-history-row');

      const info = el('div', 'viva-history-row__info');
      info.appendChild(el('div', 'viva-history-row__title', item.practical_title));

      const meta = el('div', 'viva-history-row__meta');
      meta.appendChild(el('span', 'badge badge--orange', item.subject));
      meta.appendChild(el('span', 'badge badge--violet', item.difficulty_label));
      meta.appendChild(el('span', null, `${item.attempted_count}/${item.question_count} answered`));
      if (item.created_at_display) meta.appendChild(el('span', null, `• ${item.created_at_display}`));
      if (item.status === 'completed' && item.average_score !== null) {
        meta.appendChild(
          el('span', 'badge badge--lime', `${item.average_score}/10 (${item.percentage}%) · ${item.performance_label}`)
        );
      } else {
        meta.appendChild(el('span', 'badge badge--muted', 'In Progress'));
      }
      info.appendChild(meta);

      const actions = el('div', 'viva-history-row__actions');
      const openBtn = el(
        'button',
        item.status === 'completed' ? 'btn btn--secondary btn--sm' : 'btn btn--primary btn--sm',
        item.status === 'completed' ? 'Review Session' : 'Resume Session'
      );
      openBtn.type = 'button';
      openBtn.addEventListener('click', () => openHistoricalSession(item.id));

      const delBtn = el('button', 'btn btn--danger btn--sm', 'Delete');
      delBtn.type = 'button';
      delBtn.addEventListener('click', () => promptDeleteSession(item.id, item.practical_title));

      actions.appendChild(openBtn);
      actions.appendChild(delBtn);

      row.appendChild(info);
      row.appendChild(actions);
      fragment.appendChild(row);
    });

    container.replaceChildren(fragment);
  }

  async function refreshHistoryList() {
    try {
      const resp = await fetch('/api/viva/sessions');
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.success && Array.isArray(data.sessions)) {
        renderHistoryList(data.sessions);
      }
    } catch {
      // Keep existing history if transient fetch error occurs
    }
  }

  async function openHistoricalSession(sessionId) {
    try {
      const resp = await fetch(`/api/viva/sessions/${sessionId}`);
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || 'Could not load session');
      }
      const session = data.session;
      state.activeSession = session;
      if (session.status === 'completed') {
        renderSummaryView(session);
        switchView('summary');
      } else {
        state.currentIndex = session.current_question_index || 0;
        renderExamView();
        switchView('exam');
      }
    } catch (err) {
      Toast.error(err.message || 'Failed to load session');
    }
  }

  function promptDeleteSession(sessionId, title) {
    state.pendingDeleteSessionId = sessionId;
    const textEl = document.getElementById('viva-delete-modal-text');
    if (textEl) {
      textEl.textContent = `Delete the viva session "${title}"? This will permanently remove its questions, answers, and feedback.`;
    }
    document.getElementById('viva-delete-modal')?.classList.add('open');
  }

  async function confirmDeleteSession() {
    const sid = state.pendingDeleteSessionId;
    if (!sid) return;
    const btn = document.getElementById('viva-delete-confirm-btn');
    if (btn) btn.disabled = true;

    try {
      const resp = await fetch(`/api/viva/sessions/${sid}`, { method: 'DELETE' });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || 'Failed to delete session');
      }
      if (state.activeSession && state.activeSession.id === sid) {
        state.activeSession = null;
      }
      document.getElementById('viva-delete-modal')?.classList.remove('open');
      state.pendingDeleteSessionId = null;
      await refreshHistoryList();
      Toast.success('Viva session deleted');
    } catch (err) {
      Toast.error(err.message || 'Could not delete session');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function initExamAndNavigationControls() {
    document.getElementById('tab-viva-setup')?.addEventListener('click', () => switchView('setup'));
    document.getElementById('tab-viva-exam')?.addEventListener('click', () => {
      if (state.activeSession && state.activeSession.status === 'in_progress') {
        renderExamView();
        switchView('exam');
      }
    });
    document.getElementById('tab-viva-history')?.addEventListener('click', () => {
      refreshHistoryList();
      switchView('history');
    });

    document.getElementById('viva-prev-btn')?.addEventListener('click', () => navigateToQuestion(state.currentIndex - 1));
    document.getElementById('viva-next-btn')?.addEventListener('click', () => navigateToQuestion(state.currentIndex + 1));
    document.getElementById('viva-fb-prev-btn')?.addEventListener('click', () => navigateToQuestion(state.currentIndex - 1));
    document.getElementById('viva-fb-next-btn')?.addEventListener('click', () => navigateToQuestion(state.currentIndex + 1));
    document.getElementById('viva-fb-finish-btn')?.addEventListener('click', promptEndSession);

    document.getElementById('viva-submit-answer-btn')?.addEventListener('click', submitCurrentAnswer);
    document.getElementById('viva-end-session-btn')?.addEventListener('click', promptEndSession);

    document.getElementById('viva-end-cancel-btn')?.addEventListener('click', () => {
      document.getElementById('viva-end-modal')?.classList.remove('open');
    });
    document.getElementById('viva-end-confirm-btn')?.addEventListener('click', confirmEndSession);

    document.getElementById('viva-delete-cancel-btn')?.addEventListener('click', () => {
      state.pendingDeleteSessionId = null;
      document.getElementById('viva-delete-modal')?.classList.remove('open');
    });
    document.getElementById('viva-delete-confirm-btn')?.addEventListener('click', confirmDeleteSession);

    document.getElementById('summary-back-history-btn')?.addEventListener('click', () => {
      refreshHistoryList();
      switchView('history');
    });
    document.getElementById('summary-new-viva-btn')?.addEventListener('click', () => {
      state.activeSession = null;
      switchView('setup');
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        document.getElementById('viva-end-modal')?.classList.remove('open');
        document.getElementById('viva-delete-modal')?.classList.remove('open');
      }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initSetupControls();
    initExamAndNavigationControls();

    const initialScript = document.getElementById('viva-initial-history');
    if (initialScript) {
      try {
        const parsed = JSON.parse(initialScript.textContent || '[]');
        renderHistoryList(Array.isArray(parsed) ? parsed : []);
      } catch {
        renderHistoryList([]);
      }
    }
  });
})();
