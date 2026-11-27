"""讀情境劇本與人格（`backend/content/scenarios/`，格式見該資料夾的 README）。

資料是唯讀的，第一次用到才讀、留在記憶體（改劇本要重啟後端）。
映像要把 `backend/content/` 複製進去（`backend/Dockerfile` 已經有）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml  # type: ignore[import-untyped]

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "content" / "scenarios"
SCRIPTS_DIR = SCENARIOS_DIR / "scripts"
PERSONAS_DIR = SCENARIOS_DIR / "personas"

# 玩家被騙又打過 165 之後才適合出現的劇本（警示帳戶剩餘款發還）
AFTER_REPORT_SCRIPTS = frozenset({"legit-other-011"})


@dataclass(frozen=True)
class Script:
    key: str
    title: str
    role: str  # scam | legit
    fraud_type: str
    channel: str
    opening: str
    target_assets: tuple[str, ...]
    actions: tuple[str, ...]
    tactics: tuple[str, ...]
    benefit: str
    clues: tuple[str, ...]
    trap: str
    elder_ok: bool
    body: str
    # 結算時給玩家看的重點：詐騙劇本的「破綻」，正當劇本的「為什麼是真的」
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Persona:
    key: str
    name: str
    age: int
    gender: str
    speech_style: str
    typing_habit: str
    temperament: str
    when_doubted: str
    body: str


def _split(text: str) -> tuple[dict[str, object], str]:
    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not match:
        raise ValueError("缺少 frontmatter")
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("frontmatter 不是對照表")
    return meta, match.group(2).strip()


def _section(body: str, heading: str) -> str:
    """取出 `## heading` 到下一個同層標題之間的內容。"""
    match = re.search(
        rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, re.DOTALL | re.M
    )
    return match.group(1).strip() if match else ""


def _bullets(text: str) -> tuple[str, ...]:
    return tuple(
        line[2:].strip() for line in text.splitlines() if line.startswith("- ")
    )


def parse_script(text: str) -> Script:
    meta, body = _split(text)
    role = str(meta["role"])
    reasons = _bullets(_section(body, "破綻" if role == "scam" else "為什麼是真的"))
    return Script(
        key=str(meta["key"]),
        title=str(meta["title"]),
        role=role,
        fraud_type=str(meta["fraud_type"]),
        channel=str(meta["channel"]),
        opening=str(meta["opening"]),
        target_assets=tuple(meta.get("target_assets") or ()),  # type: ignore[arg-type]
        actions=tuple(meta.get("actions") or ()),  # type: ignore[arg-type]
        tactics=tuple(meta.get("tactics") or ()),  # type: ignore[arg-type]
        benefit=str(meta.get("benefit") or ""),
        clues=tuple(meta.get("clues") or ()),  # type: ignore[arg-type]
        trap=str(meta.get("trap") or ""),
        elder_ok=bool(meta.get("elder_ok")),
        body=body,
        reasons=reasons,
    )


def parse_persona(text: str) -> Persona:
    meta, body = _split(text)
    return Persona(
        key=str(meta["key"]),
        name=str(meta["name"]),
        age=int(meta["age"]),  # type: ignore[call-overload]
        gender=str(meta["gender"]),
        speech_style=str(meta["speech_style"]),
        typing_habit=str(meta["typing_habit"]),
        temperament=str(meta["temperament"]),
        when_doubted=str(meta["when_doubted"]),
        body=body,
    )


@lru_cache(maxsize=1)
def load_scripts() -> dict[str, Script]:
    if not SCRIPTS_DIR.is_dir():
        return {}
    return {
        script.key: script
        for script in (
            parse_script(path.read_text(encoding="utf-8"))
            for path in sorted(SCRIPTS_DIR.glob("*.md"))
        )
    }


@lru_cache(maxsize=1)
def load_personas() -> dict[str, Persona]:
    if not PERSONAS_DIR.is_dir():
        return {}
    return {
        persona.key: persona
        for persona in (
            parse_persona(path.read_text(encoding="utf-8"))
            for path in sorted(PERSONAS_DIR.glob("*.md"))
            if path.name != "SOURCES.md"
        )
    }


def get_script(key: str) -> Script:
    return load_scripts()[key]


def get_persona(key: str) -> Persona:
    return load_personas()[key]
