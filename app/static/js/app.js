/**
 * AI LabMate — Core JavaScript
 *
 * Provides:
 * - AI status polling (Gemini API)
 * - Toast notifications
 * - Sidebar mobile toggle
 * - Copy-to-clipboard
 * - Utility helpers
 *
 * No frameworks — plain vanilla JS.
 */

'use strict';

// =====================================================================
// Toast Notification System
// =====================================================================

const Toast = {
  container: null,

  init() {
    this.container = document.getElementById('toast-container');
    if (!this.container) {
      this.container = document.createElement('div');
      this.container.id = 'toast-container';
      this.container.className = 'toast-container';
      document.body.appendChild(this.container);
    }
  },

  show(message, type = 'info', duration = 4000) {
    if (!this.container) this.init();

    const toast = document.createElement('div');
    toast.className = `toast toast--${type}`;

    const icons = {
      success: '✓',
      error: '✕',
      warning: '⚠',
      info: 'ℹ',
    };

    toast.innerHTML = '';
    const iconSpan = document.createElement('span');
    iconSpan.textContent = icons[type] || icons.info;
    const msgSpan = document.createElement('span');
    msgSpan.textContent = message;
    toast.appendChild(iconSpan);
    toast.appendChild(msgSpan);

    this.container.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateX(100%)';
      toast.style.transition = 'all 300ms ease';
      setTimeout(() => toast.remove(), 300);
    }, duration);
  },

  success(msg) { this.show(msg, 'success'); },
  error(msg) { this.show(msg, 'error', 6000); },
  warning(msg) { this.show(msg, 'warning', 5000); },
};


// =====================================================================
// AI Status Checker (Gemini API)
// =====================================================================

const AIStatus = {
  dot: null,
  label: null,
  modelLabel: null,
  retryBtn: null,
  sidebarDot: null,
  sidebarLabel: null,

  init() {
    this.dot = document.getElementById('ai-status-dot');
    this.label = document.getElementById('ai-status-label');
    this.modelLabel = document.getElementById('ai-model-label');
    this.retryBtn = document.getElementById('ai-retry-btn');
    this.sidebarDot = document.getElementById('sidebar-status-dot');
    this.sidebarLabel = document.getElementById('sidebar-status-label');

    if (this.retryBtn) {
      this.retryBtn.addEventListener('click', () => this.check());
    }

    // Auto-check on page load
    this.check();
  },

  async check() {
    const hasDashboardCard = Boolean(this.dot && this.label);
    const hasSidebarStatus = Boolean(this.sidebarDot && this.sidebarLabel);
    if (!hasDashboardCard && !hasSidebarStatus) return;

    // Set checking state
    if (hasDashboardCard) {
      this.dot.className = 'status-dot checking';
      this.label.textContent = 'Checking AI connection...';
    }
    if (hasSidebarStatus) {
      this.sidebarDot.className = 'status-dot checking';
      this.sidebarLabel.textContent = 'Checking AI...';
    }
    if (this.retryBtn) this.retryBtn.disabled = true;

    try {
      const resp = await fetch('/api/health');
      if (!resp.ok) {
        throw new Error(`Health check failed (${resp.status})`);
      }
      const data = await resp.json();

      if (hasDashboardCard) {
        if (data.model_available) {
          this.dot.className = 'status-dot connected';
          this.label.textContent = 'AI Connected';
          if (this.modelLabel) {
            this.modelLabel.textContent = data.model_name || '';
          }
        } else if (data.api_reachable && !data.model_available) {
          this.dot.className = 'status-dot warning';
          this.label.textContent = 'Model unavailable';
          if (this.modelLabel) {
            this.modelLabel.textContent = data.model_name || '';
          }
          Toast.warning(data.error || 'Model not available');
        } else {
          this.dot.className = 'status-dot error';
          this.label.textContent = 'AI Disconnected';
          if (this.modelLabel) {
            this.modelLabel.textContent = '';
          }
          Toast.error(data.error || 'Cannot reach Gemini API');
        }
      }

      // Update sidebar status across all pages
      this.updateSidebarStatus(data);

    } catch (err) {
      if (hasDashboardCard) {
        this.dot.className = 'status-dot error';
        this.label.textContent = 'Connection error';
      }
      if (hasSidebarStatus) {
        this.sidebarDot.className = 'status-dot error';
        this.sidebarLabel.textContent = 'AI offline';
      }
    } finally {
      if (this.retryBtn) this.retryBtn.disabled = false;
    }
  },

  updateSidebarStatus(data) {
    const sidebarDot = this.sidebarDot || document.getElementById('sidebar-status-dot');
    const sidebarLabel = this.sidebarLabel || document.getElementById('sidebar-status-label');
    if (!sidebarDot) return;

    if (data && data.model_available) {
      sidebarDot.className = 'status-dot connected';
      if (sidebarLabel) sidebarLabel.textContent = `${data.model_name} ready`;
    } else if (data && data.api_reachable) {
      sidebarDot.className = 'status-dot warning';
      if (sidebarLabel) sidebarLabel.textContent = 'Model unavailable';
    } else {
      sidebarDot.className = 'status-dot error';
      if (sidebarLabel) sidebarLabel.textContent = 'AI offline';
    }
  }
};


// =====================================================================
// Sidebar (Mobile Toggle)
// =====================================================================

const Sidebar = {
  init() {
    const toggle = document.getElementById('mobile-menu-btn');
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebar-overlay');

    if (!toggle || !sidebar) return;

    toggle.addEventListener('click', () => {
      sidebar.classList.toggle('open');
      if (overlay) {
        overlay.classList.toggle('active');
        overlay.style.display = sidebar.classList.contains('open') ? 'block' : 'none';
      }
    });

    if (overlay) {
      overlay.addEventListener('click', () => {
        sidebar.classList.remove('open');
        overlay.classList.remove('active');
        overlay.style.display = 'none';
      });
    }

    // Close on Escape
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && sidebar.classList.contains('open')) {
        sidebar.classList.remove('open');
        if (overlay) {
          overlay.classList.remove('active');
          overlay.style.display = 'none';
        }
      }
    });
  }
};


// =====================================================================
// Clipboard
// =====================================================================

async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    Toast.success('Copied to clipboard');
  } catch {
    // Fallback for older browsers or non-HTTPS
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    try {
      document.execCommand('copy');
      Toast.success('Copied to clipboard');
    } catch {
      Toast.error('Failed to copy — please copy manually');
    }
    document.body.removeChild(textarea);
  }
}


// =====================================================================
// Loading state helpers
// =====================================================================

function setLoading(button, isLoading, originalText) {
  if (isLoading) {
    button.disabled = true;
    button.dataset.originalText = button.textContent;
    button.innerHTML = '';
    const spinner = document.createElement('span');
    spinner.className = 'spinner';
    button.appendChild(spinner);
    const text = document.createTextNode(' Generating...');
    button.appendChild(text);
  } else {
    button.disabled = false;
    button.textContent = originalText || button.dataset.originalText || 'Submit';
  }
}


// =====================================================================
// Safe text setting (never use innerHTML with untrusted content)
// =====================================================================

function safeSetText(element, text) {
  if (element) {
    element.textContent = text;
  }
}


// =====================================================================
// Initialize on DOM ready
// =====================================================================

document.addEventListener('DOMContentLoaded', () => {
  Toast.init();
  Sidebar.init();
  AIStatus.init();
});
