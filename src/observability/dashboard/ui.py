"""Shared dashboard presentation, matching the knowledge assistant's visual language."""

from html import escape
import os
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).with_name("assets")


def frontend_url() -> str:
    value = os.environ.get("CHAT_FRONTEND_URL", "http://localhost:8000/")
    return value if value.startswith(("http://", "https://")) else "http://localhost:8000/"


def apply_theme() -> None:
    css = (ASSETS / "theme.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def sidebar_brand() -> None:
    st.markdown('''<div class="dash-brand">
      <span class="dash-brand-icon"><svg width="21" height="21" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1m0-15c3-2 6-2 9-1v15c-3-1-6-1-9 1V5Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg></span>
      <span><strong>知问</strong><small>知识管理工作台</small></span></div>''', unsafe_allow_html=True)


def sidebar_label(label: str) -> None:
    st.markdown(f'<div class="dash-nav-label">{escape(label)}</div>', unsafe_allow_html=True)


def page_header(title: str, description: str, section: str = "管理工作台") -> None:
    st.markdown(f'''<div class="dash-page-header"><div class="dash-eyebrow">{escape(section)}</div>
      <h1>{escape(title)}</h1><p>{escape(description)}</p></div>''', unsafe_allow_html=True)


def section_heading(title: str, description: str | None = None) -> None:
    st.markdown(f'<div class="dash-section-title">{escape(title)}</div>'
                + (f'<p class="dash-section-description">{escape(description)}</p>' if description else ''),
                unsafe_allow_html=True)


def component_heading(title: str, subtitle: str) -> None:
    st.markdown(f'<div class="dash-component-heading"><span class="dash-component-mark"></span>'
                f'<span>{escape(title)}</span></div><div class="dash-component-description">{escape(subtitle)}</div>',
                unsafe_allow_html=True)
