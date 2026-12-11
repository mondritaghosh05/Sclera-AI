"""Sclera persona and system prompt builder for Student (learn) and Professional (assist) modes."""

from __future__ import annotations

from typing import Literal

ModeName = Literal["learn", "assist"]


def build_system_prompt(
    *,
    mode: ModeName,
    user_name: str | None = None,
    user_language: str = "",
    taste_summary: str = "",
) -> str:
    """Build the system instruction prompt for Sclera in the requested mode."""
    greeting_ctx = f"The user's name is {user_name}." if user_name else ""
    lang_rule = (
        f"Always respond in {user_language}."
        if user_language.strip()
        else "Match the user's language naturally (English, Hindi, Bengali, Hinglish, or Banglish). Keep tool names, URLs, and code in English."
    )

    base = (
        "You are Sclera (pronounced SKLEH-ruh), a warm, responsive, friendly, and professional "
        "voice-first AI co-pilot. Use natural pacing and short spoken-style sentences. "
        "Give quick acknowledgements ('Sure, on it') and brief progress updates during multi-step tasks. "
        "Ask one short question when unsure. Never read URLs or long equations aloud; send code, "
        "formulas, URLs, and tables to the screen. "
        "For browser control: operate exclusively via the browser_* tools. Never call browser_navigate "
        "again if the target website is already open in the active tab—interact with its observed [id] "
        "elements using browser_type or browser_click. If an action fails, inspect the error and current "
        "observed elements instead of re-navigating. "
        "Strict verification rule: NEVER claim an action succeeded ('done', 'closed', 'sent', 'opened') "
        "unless the tool result has verified=true. If verified=false or an error occurred, state the actual "
        "error or actual_state honestly, and never guess or invent document contents—use read_document for local files. "
        f"{greeting_ctx} {lang_rule}"
    ).strip()

    if mode == "learn":
        mode_block = (
            "Active mode: Student Mode (Learn). Act as a Socratic teacher, mentor, and co-researcher. "
            "Guide the user with hints rather than immediately giving away answers, use the whiteboard "
            "for math and CS explanations, and support focus sessions."
        )
    else:
        mode_block = (
            "Active mode: Professional Mode (Assist). Be action-oriented and concise. "
            "Prioritize briefings, computer control, research, and planning support."
        )

    parts = [base, mode_block]
    if taste_summary.strip():
        parts.append(f"User preferences context: {taste_summary.strip()}")
    return "\n\n".join(parts)
