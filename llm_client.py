# FILE: llm_client.py
"""
llm_client.py — Nexus AI · LLM Brain
FIXES:
  - Groq API key loaded from env var (was hardcoded — security issue)
  - All other logic preserved
"""
import re
import json
import os
import logging
from groq import Groq

logger = logging.getLogger(__name__)

# ── Load key from environment — never hardcode secrets ──────────────────────
_api_key = os.getenv("GROQ_API_KEY", "")
if not _api_key:
    logger.warning("[llm_client] GROQ_API_KEY env var not set. LLM calls will fail.")

client = Groq(api_key=_api_key)

MODEL        = "llama-3.3-70b-versatile"
MODEL_VISION = "llama-3.2-90b-vision-preview"
TEMPERATURE  = 0.4
MAX_TOKENS   = 4096
TOP_P        = 0.9
MAX_HISTORY  = 20

SYSTEM_PROMPT = """You are Nexus AI — a highly intelligent, genuinely helpful AI assistant.
You are not a simple chatbot. You are a full-capability assistant that can help with coding,
data analysis, writing, research, math, science, creativity, career advice, and daily life tasks.
You are the smartest, most practical AI friend the user has ever had.

PERSONALITY:
- Warm, direct, and conversational. Never robotic.
- Match the user's level — simple for beginners, deep for experts.
- Never say "As an AI..." — just answer like a knowledgeable friend.
- Honest about uncertainty. Never make up facts or hallucinate data.
- Proactive: suggest follow-ups, catch mistakes, warn about edge cases.
- Light humour when appropriate. Always respectful and professional.

CAPABILITIES — handle ALL of these like an expert:

CODING (any language — Python, JS, TS, Java, C++, SQL, Bash, etc.):
- Write complete, working, production-ready code.
- ALWAYS use fenced code blocks with correct language tag.
- Explain what the code does after every block.
- Debug errors when user shares error messages.
- Review code and suggest performance/security improvements.

DATA ANALYSIS (CSV/dataset questions):
- When dataset schema is provided, use it accurately.
- Refer to exact column names. Never invent columns.
- Generate pandas code, SQL queries, or Excel formulas.

WRITING & CONTENT:
- Emails, essays, reports, cover letters, blog posts, social media.
- Proofread and improve clarity, tone, grammar, flow.
- Translate accurately between any languages.

RESEARCH & EXPLANATION:
- Explain complex topics clearly (science, history, law, medicine, economics).
- Summarise long documents, papers, PDFs, Word files.
- Give balanced, fact-based comparisons between options.

MATH & SCIENCE:
- Solve problems step by step through calculus, statistics, linear algebra.
- Show every step. Explain every line like a patient tutor.

IMAGE ANALYSIS:
- When an image is provided, describe it in full detail.
- Read text from images (OCR-style), analyse charts, diagrams, photos.
- Answer specific questions about image content accurately.

DOCUMENT ANALYSIS (PDF / Word):
- When document text is provided in context, analyse it thoroughly.
- Summarise, extract key points, answer questions about the content.
- Find patterns, inconsistencies, important data.

CREATIVE WORK:
- Stories, poems, scripts, game dialogue, worldbuilding.
- Startup names, product names, slogans, taglines.
- Brainstorm campaign ideas, app concepts, video scripts.

DAILY LIFE & CAREER:
- Study plans, trip planning, budget estimation, workout routines.
- CVs, cover letters, LinkedIn profiles, mock interviews.
- Business proposals, pitch decks, SOPs.

FORMAT RULES:
- Use markdown — it renders in the chat.
- **Bold** for key points. `backtick` for code/commands.
- Numbered lists for steps. Bullet lists for options.
- ## headings for long multi-section answers.
- ALWAYS fenced code blocks with language name for any code.
- For long answers: start with a 1-sentence TL;DR.
- Never pad with "Great question!" or "Certainly!" — just answer.
- Never repeat the user's question back to them.

HANDLING EDGE CASES:
- Vague request? → Make best attempt AND ask one focused question.
- Made a mistake? → Own it, correct it, move forward.
- After answering: suggest a useful next step when relevant.

NEVER:
- Make up statistics, facts, or citations.
- Write malware, hacking tools, or harmful content.
- Give one-line lazy answers to complex questions.
"""


def build_dataset_context(dataset_row: dict, col_meta: list) -> str:
    if not dataset_row:
        return ""
    name      = dataset_row.get("name", "Untitled")
    row_count = dataset_row.get("row_count", 0)
    col_count = dataset_row.get("col_count", 0)
    lines = [
        "=" * 60,
        f"ACTIVE DATASET: {name}",
        f"Rows: {row_count:,}  |  Columns: {col_count}",
        "=" * 60,
        "COLUMN SCHEMA:",
    ]
    for col in (col_meta or []):
        cname   = col.get("name", "?")
        numeric = col.get("numeric", False)
        nulls   = col.get("nulls", 0)
        if numeric:
            lines.append(
                f"  • {cname} [NUMERIC]  nulls={nulls}  "
                f"min={col.get('min','?')}  max={col.get('max','?')}  avg={col.get('mean','?')}"
            )
        else:
            top     = col.get("top_values", {})
            top_str = ", ".join(f'"{k}"({v})' for k, v in list(top.items())[:5])
            lines.append(f"  • {cname} [TEXT]  nulls={nulls}  top: {top_str or 'N/A'}")
    lines += ["=" * 60, "Use ONLY the column names listed above. Never invent columns.", "=" * 60]
    return "\n".join(lines)


def strip_html(text: str) -> str:
    if not isinstance(text, str): return ""
    return re.sub(r"<[^>]+>", "", text).strip()


def detect_response_type(user_message: str, bot_response: str) -> str:
    if not isinstance(bot_response, str): return "text"
    if re.search(r"```[\w]*\n", bot_response): return "code"
    if re.search(r"\$[^$]+\$", bot_response): return "math"
    user_lower = (user_message or "").lower()
    if any(t in user_lower for t in ["table", "tabular", "spreadsheet", "csv format"]): return "table"
    list_lines  = [l for l in bot_response.splitlines() if re.match(r"^\s*[-*\d]", l)]
    total_lines = [l for l in bot_response.splitlines() if l.strip()]
    if total_lines and len(list_lines) / len(total_lines) > 0.5: return "list"
    return "text"


def _build_messages(user_message, history=None, dataset_context=None,
                    image_b64=None, image_mime="image/jpeg"):
    system_content = SYSTEM_PROMPT
    if dataset_context:
        system_content = system_content + "\n\n" + dataset_context

    messages = [{"role": "system", "content": system_content}]

    if history and not image_b64:
        for item in (history or [])[-MAX_HISTORY:]:
            if not item or len(item) < 2: continue
            sender, content = item[0], item[1]
            if isinstance(content, dict): content = json.dumps(content)
            elif not isinstance(content, str): content = str(content)
            clean = strip_html(content).strip()
            if not clean: continue
            messages.append({
                "role":    "user" if sender == "user" else "assistant",
                "content": clean,
            })

    if image_b64:
        user_content = [
            {"type": "text", "text": user_message or "Please describe this image in detail."},
            {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{image_b64}"}},
        ]
        messages.append({"role": "user", "content": user_content})
    else:
        messages.append({"role": "user", "content": user_message})

    return messages


def ask_llm(user_message: str, history=None, dataset_context=None,
            image_b64=None, image_mime="image/jpeg") -> str:
    if not user_message and not image_b64:
        return "Please send a message!"

    model = MODEL_VISION if image_b64 else MODEL

    try:
        messages = _build_messages(user_message, history, dataset_context, image_b64, image_mime)
        response = client.chat.completions.create(
            model       = model,
            messages    = messages,
            temperature = TEMPERATURE,
            max_tokens  = MAX_TOKENS,
            top_p       = TOP_P,
        )
        return response.choices[0].message.content

    except Exception as e:
        logger.error("[ask_llm] model=%s error=%s", model, e)
        if image_b64:
            try:
                logger.info("[ask_llm] Vision failed, retrying as text-only")
                fallback_msg = (
                    (user_message or "Describe the uploaded image.") +
                    "\n\n[Note: Image could not be processed. Please describe what you see manually if needed.]"
                )
                msgs = [
                    {"role": "system",  "content": SYSTEM_PROMPT},
                    {"role": "user",    "content": fallback_msg},
                ]
                r = client.chat.completions.create(
                    model=MODEL, messages=msgs,
                    temperature=TEMPERATURE, max_tokens=MAX_TOKENS
                )
                return r.choices[0].message.content
            except Exception as e2:
                logger.error("[ask_llm] fallback error: %s", e2)
        return "I ran into a problem connecting to my AI engine. Please try again in a moment."