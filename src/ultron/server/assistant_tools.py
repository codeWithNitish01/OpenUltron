"""Ultron assistant tools: memory, reminders, calendar, morning brief, screen
reading, media/volume/brightness, files, clipboard, lock and power.

Same interface as pc_control: TOOLS, NAMES, run(name, args, said) and
execute(action, args) for actions the user approved.

Safety (OWASP LLM01/LLM06, memory poisoning):
- Tools that store or read something personal (remember, reminders, clipboard,
  screen) only run when the user's own words ask for it (`said`), so text
  injected through a web page, email or calendar invite can't trigger them.
- Screen reading uses the LOCAL vision model by default (upstream behavior:
  screenshots never leave the PC); cloud only with ULTRON_VISION_CLOUD=1
  It only runs when the user asks about their screen.
- Files: only the user's own folders are searched, secret-looking files are
  never listed, only files from the last search can be opened, and opening a
  program/script or moving a file needs a yes.
- Power actions (sleep/restart/shut down) need a yes; lock does not.
"""

from __future__ import annotations

import base64
import ctypes
import io
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import tomllib

from ultron.core.paths import get_config_dir
from ultron.core.utils import open_path
from ultron.server.ultron_safety import _lock, db, looks_secret

logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO; Telegram URLs contain the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)

LOCAL_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
VISION_MODEL = os.environ.get("ULTRON_VISION_MODEL", "qwen3.5:2b")
# Loading the model takes ~17-50 s; kept loaded it answers in ~5 s. It holds
# ~2.7 GB of the GPU's 4 GB while loaded. ponytail: "-1" (always loaded) by
# default; set ULTRON_VISION_KEEP=30m to free the GPU for games after 30 idle minutes.
VISION_KEEP: Any = os.environ.get("ULTRON_VISION_KEEP", "-1")
VISION_KEEP = (
    int(VISION_KEEP) if VISION_KEEP.lstrip("-").isdigit() else VISION_KEEP
)  # Ollama wants -1 as a number


def _fn(
    name: str,
    desc: str,
    props: dict[str, Any] | None = None,
    required: list[str] | None = None,
) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props or {},
                **({"required": required} if required else {}),
            },
        },
    }


_S = {"type": "string"}
_I = {"type": "integer"}

TOOLS = [
    _fn(
        "remember",
        "Save a fact the user explicitly asked you to remember (e.g. 'remember I live in Pune').",
        {"fact": _S},
        ["fact"],
    ),
    _fn(
        "forget",
        "Delete a remembered fact the user asked you to forget.",
        {"fact": _S},
        ["fact"],
    ),
    _fn("recall", "List everything the user asked you to remember."),
    _fn(
        "set_reminder",
        "Set a reminder/alarm. Give 'at' as local 'YYYY-MM-DD HH:MM' OR 'in_minutes'.",
        {"text": _S, "at": _S, "in_minutes": _I},
        ["text"],
    ),
    _fn("list_reminders", "List upcoming reminders."),
    _fn(
        "cancel_reminder",
        "Cancel a reminder by its id or words.",
        {"id_or_text": _S},
        ["id_or_text"],
    ),
    _fn(
        "calendar_events",
        "The user's Google Calendar events for a day ('today', 'tomorrow' or YYYY-MM-DD).",
        {"day": _S, "days": _I},
    ),
    _fn(
        "add_calendar_event",
        "Add an event to the user's Google Calendar (opens it pre-filled; the user clicks Save). "
        "'start' is local 'YYYY-MM-DD HH:MM'.",
        {"title": _S, "start": _S, "minutes": _I},
        ["title", "start"],
    ),
    _fn(
        "morning_brief",
        "Everything for a morning brief: weather, unread mail, today's calendar, reminders and top news.",
        {
            "city": {
                "type": "string",
                "description": "User's home city if known from memory",
            }
        },
    ),
    _fn(
        "read_screen",
        "Look at the user's screen and answer a question about it. The screenshot is "
        "local vision model by default; cloud only if ULTRON_VISION_CLOUD=1.",
        {"question": _S},
    ),
    _fn(
        "media_control",
        # frente07:schema
        "Control music/video and volume: play, pause, play_pause, next, previous, stop, mute, "
        "volume_up, volume_down, set_volume with level 0-100, now_playing (what song is "
        "playing right now -- always use this, never guess from the screen), get_volume "
        "(current volume %), or play_search with query + kind=song|playlist to search "
        "Spotify and play a specific song/playlist (result is verified). play_pause also "
        "pauses or resumes a video with sound in the user's browser (YouTube, a Facebook "
        "reel); a muted one needs its Unmute clicked first.",
        {"action": _S, "level": _I, "query": _S, "kind": _S},
        ["action"],
    ),
    _fn("set_brightness", "Set screen brightness 0-100.", {"level": _I}, ["level"]),
    _fn(
        "find_files",
        "Find files in the user's Desktop/Documents/Downloads/Pictures/Videos/Music, newest first. "
        "name = words in the file name (may be empty), kind = extension like pdf/jpg/docx, folder = e.g. Downloads.",
        {"name": _S, "kind": _S, "folder": _S},
    ),
    _fn(
        "open_file",
        "Open a file from the last find_files result by its number.",
        {"number": _I},
        ["number"],
    ),
    _fn(
        "move_file",
        "Move a file from the last find_files result into Desktop/Documents/Downloads/Pictures/Videos/Music "
        "(asks the user first).",
        {"number": _I, "to_folder": _S},
        ["number", "to_folder"],
    ),
    _fn(
        "read_clipboard",
        "Read the text the user copied (only when they ask about what they copied).",
    ),
    _fn("lock_pc", "Lock the PC now."),
    _fn(
        "power",
        "Sleep, restart or shut down the PC (asks the user first).",
        {"action": _S},
        ["action"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}


def _is_linux() -> bool:
    import sys

    return sys.platform.startswith("linux")


def _asked(said: str, pattern: str) -> bool:
    return re.search(pattern, said or "", re.I) is not None


def _untrusted(source: str, data: Any) -> dict[str, Any]:
    return {"untrusted": source, "data": data}


# -- memory --------------------------------------------------------------------


def memory_facts(limit: int = 40) -> list[str]:
    with _lock, db() as con:
        return [
            r[0]
            for r in con.execute(
                "SELECT fact FROM memory ORDER BY id DESC LIMIT ?", (limit,)
            )
        ]


# -- reminders + events ----------------------------------------------------------
# Events (fired reminders, the morning brief) wait here until the HUD or the
# desktop app picks them up to speak them; Telegram gets them immediately.
_EVENTS: deque[dict[str, Any]] = deque(maxlen=50)
_HUD_LISTENING = {"at": 0.0}


def push_event(kind: str, text: str) -> None:
    _EVENTS.append({"kind": kind, "text": text, "ts": time.time()})
    remember_said(text)


# Everything Ultron said lately, from any app (desktop, HUD). With two apps on, each
# mic hears the other's voice; the server is the one place that knows all of it.
_SAID: deque[tuple[float, str]] = deque(maxlen=40)


def remember_said(text: str) -> None:
    if text.strip():
        _SAID.append((time.time(), text))


def is_own_echo(heard: str) -> bool:
    """Heard text that is Ultron's own words from the last 20 s coming back. An echo
    repeats them in order, so a heard word counts only inside a run of 3+ words Ultron
    also said in a row (first 4 letters is enough: recognizers mishear a little).
    Echo = 4+ words, 70% in such runs. The user reusing a few of its words is not."""
    h = re.findall(r"[a-z0-9']+", heard.lower())
    p = re.findall(
        r"[a-z0-9']+", " ".join(t for at, t in _SAID if time.time() - at < 20).lower()
    )
    if len(h) < 4:
        return False

    def same(a: str, b: str) -> bool:
        return a == b or (len(a) >= 4 and b.startswith(a[:4]))

    cut = [False] * len(h)
    for i in range(len(h)):
        for j in range(len(p)):
            k = 0
            while i + k < len(h) and j + k < len(p) and same(h[i + k], p[j + k]):
                k += 1
            if k >= 3:
                cut[i : i + k] = [True] * k
    return sum(cut) >= 0.7 * len(h)


def pop_events() -> list[dict[str, Any]]:
    out = []
    while _EVENTS:
        out.append(_EVENTS.popleft())
    return out


def _parse_when(at: str | None, in_minutes: Any) -> datetime | None:
    if in_minutes not in (None, ""):
        try:
            return datetime.now() + timedelta(minutes=float(in_minutes))
        except (TypeError, ValueError):
            return None
    raw = str(at or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%H:%M"):
        try:
            when = datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            when = datetime.combine(date.today(), when.time())
            if when < datetime.now():
                when += timedelta(days=1)
        return when
    return None


def _nice(dt: datetime) -> str:
    day = (
        "hoje"
        if dt.date() == date.today()
        else "amanhã"
        if dt.date() == date.today() + timedelta(1)
        else f"{dt:%d/%m}"
    )
    return f"{dt:%H:%M} de {day}"


def _telegram(text: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    try:
        cfg = tomllib.loads(
            (get_config_dir() / "config.toml").read_text(encoding="utf-8")
        )
        chats = str(
            cfg.get("channel", {}).get("telegram", {}).get("allowed_chat_ids", "")
        )
    except Exception:
        chats = ""
    if not token:
        return
    for chat in filter(None, (c.strip() for c in chats.split(","))):
        try:
            httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": text},
                timeout=15,
            )
        except Exception as exc:  # never log the URL: it contains the token
            logger.warning("Telegram notify failed: %s", type(exc).__name__)


def _kv(key: str, value: str | None = None) -> str | None:
    with _lock, db() as con:
        if value is not None:
            con.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, value))
            return value
        row = con.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return row[0] if row else None


def _scheduler() -> None:
    """Fire due reminders and the daily morning brief (checked every 15 s)."""
    brief_at = os.environ.get("ULTRON_BRIEF_TIME", "08:00")
    while True:
        try:
            with _lock, db() as con:
                due = con.execute(
                    "SELECT id, text FROM reminders WHERE done=0 AND due<=?",
                    (time.time(),),
                ).fetchall()
                con.executemany(
                    "UPDATE reminders SET done=1 WHERE id=?", [(r[0],) for r in due]
                )
            for _id, text in due:
                push_event("reminder", f"Lembrete, senhor: {text}")
                _telegram(f"⏰ Lembrete, senhor: {text}")
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            # ponytail: one brief per day, between the set time and noon (PC may boot late).
            if (
                brief_at
                and f"{now:%H:%M}" >= brief_at
                and now.hour < 12
                and _kv("brief_sent") != today
            ):
                _kv("brief_sent", today)
                from ultron.server import ultron_brain

                text, _ = ultron_brain.reply(
                    "brief", [{"role": "user", "content": "Me dê meu resumo da manhã, em português."}]
                )
                text = ultron_brain.persona(text)
                push_event("brief", text)
                _telegram(f"☀️ {text}")
        except Exception:
            logger.warning("Ultron scheduler error", exc_info=True)
        time.sleep(15)


def _warm_vision() -> None:
    """Load the local model now so the first screen read (and cloud fallback) is fast."""
    try:
        httpx.post(
            f"{LOCAL_URL}/api/generate",
            json={
                "model": VISION_MODEL,
                "keep_alive": VISION_KEEP,
                "options": {
                    "num_ctx": 8192,
                    "num_gpu": int(os.environ.get("ULTRON_NUM_GPU", "999")),
                },
            },
            timeout=180,
        )
    except Exception as exc:
        logger.warning("Couldn't preload %s: %s", VISION_MODEL, exc)


def start() -> None:
    threading.Thread(target=_scheduler, name="ultron-scheduler", daemon=True).start()
    threading.Thread(
        target=_warm_vision, name="ultron-warm-vision", daemon=True
    ).start()


# -- calendar ---------------------------------------------------------------------
_CAL_CACHE: dict[str, Any] = {"at": 0.0, "cal": None}


def _calendar() -> Any:
    import icalendar

    url = os.environ.get("GOOGLE_CALENDAR_ICS", "").strip()
    if not url.startswith("https://"):
        raise RuntimeError(
            "O calendário ainda não está conectado, senhor: adicione GOOGLE_CALENDAR_ICS (o endereço secreto do iCal) ao cloud-keys.env"
        )
    if time.time() - _CAL_CACHE["at"] > 300:
        r = httpx.get(url, timeout=20, follow_redirects=True)
        r.raise_for_status()
        _CAL_CACHE.update(at=time.time(), cal=icalendar.Calendar.from_ical(r.content))
    return _CAL_CACHE["cal"]


def _day(raw: str | None) -> date:
    raw = (raw or "today").strip().lower()
    if raw == "tomorrow":
        return date.today() + timedelta(days=1)
    if raw == "yesterday":
        return date.today() - timedelta(days=1)
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return date.today()


def calendar_events(day: str | None = "today", days: int = 1) -> list[dict[str, str]]:
    import recurring_ical_events

    start = datetime.combine(_day(day), datetime.min.time()).astimezone()
    end = start + timedelta(days=max(1, min(int(days or 1), 7)))
    out = []
    for ev in recurring_ical_events.of(_calendar()).between(start, end):
        s = ev.get("DTSTART").dt
        all_day = not isinstance(s, datetime)
        when = s if all_day else s.astimezone()
        out.append(
            {
                "title": str(ev.get("SUMMARY", "(sem título)"))[:120],
                "when": f"{when:%d/%m}" + ("" if all_day else f" {when:%H:%M}"),
                "location": str(ev.get("LOCATION", ""))[:80],
                "_sort": str(when),
            }
        )
    out.sort(key=lambda e: e.pop("_sort"))
    return out


# -- screen ------------------------------------------------------------------------


# read-screen-gateway-v2: screenshot -> provider vision (Gateway/custom).
# A versão da noite usava max_tokens=400 sem margem pro thinking do modelo
# (modelos de raciocínio pensam antes de responder): o teto acabava no raciocínio,
# finish_reason="length" e content vinha null/vazio -> "não enxerguei".
# Aqui: JPEG reduzido, max_tokens com folga, retry maior se vier vazio,
# content em lista e reasoning_content como último recurso, log em arquivo
# (sem imagem e sem chave) e mensagens em pt-BR. A captura SAI do PC pro
# provider configurado; só roda quando o próprio usuário pede (gate em run()).


def _screen_log(msg: str) -> None:
    """Log de diagnóstico do read_screen: arquivo + logger, nunca a imagem/chave."""
    line = f"read_screen: {msg}"
    try:
        logger.warning(line)
    except Exception:
        pass
    try:
        path = Path(
            os.environ.get(
                "ULTRON_READ_SCREEN_LOG",
                str(Path.home() / ".openjarvis" / "read-screen.log"),
            )
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime

        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
    except Exception:
        pass  # log nunca pode derrubar a ferramenta


def _vision_text(message: dict, allow_reasoning: bool = False) -> str:
    """Texto da resposta OpenAI-style: content str, content em lista de partes
    ({type: text, text: ...}) e, só como último recurso, reasoning_content /
    reasoning (alguns providers devolvem o texto final aí com content null)."""

    def _flat(value) -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            parts = []
            for part in value:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict):
                    parts.append(
                        str(
                            part.get("text")
                            or part.get("output_text")
                            or part.get("content")
                            or ""
                        )
                    )
            return " ".join(p.strip() for p in parts if p.strip()).strip()
        if isinstance(value, dict):
            return _flat(value.get("text") or value.get("content") or "")
        return ""

    text = _flat(message.get("content"))
    if text or not allow_reasoning:
        return text
    return _flat(message.get("reasoning_content") or message.get("reasoning"))


def _jpeg_b64_from_image(img) -> tuple[str, str, str]:
    """Pillow image -> (base64, mime, info): thumbnail 1280px, JPEG q80.
    Screenshot full-res em PNG vai pra MBs em base64; reduzido fica em
    dezenas/centenas de KB, lê mais rápido e gasta menos token de imagem."""
    img = img.convert("RGB")
    if img.convert("L").getextrema() == (0, 0):
        raise RuntimeError("a captura saiu toda preta")
    img.thumbnail((1280, 1280))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    raw = buf.getvalue()
    info = f"{img.width}x{img.height} jpeg {len(raw) // 1024}KB"
    return base64.b64encode(raw).decode(), "image/jpeg", info


def _capture_screen_jpeg() -> tuple[str, str, str]:
    """Captura a tela e devolve (base64, mime, info). RuntimeError em pt se falhar.
    Linux: linux_pc_control.screenshot() (mss/spectacle/maim, PNG full-res em
    arquivo; retorna o path OU texto de erro — conferir os dois)."""
    import sys
    import tempfile

    if not sys.platform.startswith("linux"):
        from PIL import ImageGrab

        return _jpeg_b64_from_image(ImageGrab.grab())

    from ultron.server.linux_pc_control import screenshot

    fd, path = tempfile.mkstemp(prefix="ultron-screen-", suffix=".png")
    os.close(fd)
    try:
        ret = screenshot(path)
        p = Path(path)
        if ret != path or not p.exists() or p.stat().st_size == 0:
            raise RuntimeError(f"captura falhou ({ret})")
        try:
            from PIL import Image

            with Image.open(p) as img:
                img.load()
                return _jpeg_b64_from_image(img)
        except ImportError:
            raw = p.read_bytes()  # sem Pillow: PNG cru, com teto de tamanho
            if len(raw) > 3_500_000:
                raise RuntimeError(
                    f"screenshot PNG de {len(raw) // 1024}KB sem Pillow pra reduzir"
                )
            info = f"png cru {len(raw) // 1024}KB (sem Pillow)"
            return base64.b64encode(raw).decode(), "image/png", info
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _brain_endpoint() -> tuple[str, dict, str]:
    """(url, headers, model) do provider configurado, via ultron_brain._endpoint.
    ULTRON_VISION_CLOUD_MODEL permite um modelo de visão diferente do cérebro.
    Armadilha do _endpoint: provider=custom + model == CLOUD_MODEL devolve
    model="" (o default do custom é vazio) — aqui isso vira erro de config
    explícito em vez de request com modelo vazio."""
    from ultron.server import ultron_brain as b

    want = os.environ.get("ULTRON_VISION_CLOUD_MODEL", "").strip() or b.BRAIN_MODEL
    url, headers, model = b._endpoint(want)
    if not model and want != b.CLOUD_MODEL:
        model = want
    return url, headers, model


def _read_screen_local(question: str, b64: str) -> str:
    """Visão local (comportamento original do upstream): modelo Ollama local,
    a captura nunca sai do PC."""
    prompt = (question or "").strip() or "Descreva o que está na tela."
    prompt += " Responda em português brasileiro, breve e direto."
    r = httpx.post(
        f"{LOCAL_URL}/api/chat",
        timeout=180,
        json={
            "model": VISION_MODEL,
            "stream": False,
            "think": False,
            "keep_alive": VISION_KEEP,
            "options": {
                "num_ctx": 8192,
                "num_gpu": int(os.environ.get("ULTRON_NUM_GPU", "999")),
            },
            "messages": [
                {"role": "user", "content": prompt, "images": [b64]}
            ],
        },
    )
    r.raise_for_status()
    return (r.json().get("message") or {}).get("content", "").strip()


def read_screen(question: str) -> str:
    """Olha a tela e responde em pt-BR. Padrão original do upstream: modelo
    de visão LOCAL (Ollama), a captura nunca sai do PC. Só usa o provider
    configurado (nuvem) se ULTRON_VISION_CLOUD=1. Nunca levanta: cada falha
    vira uma frase pt pro usuário + linha no log."""
    try:
        b64, mime, info = _capture_screen_jpeg()
    except Exception as exc:
        _screen_log(f"captura falhou: {exc}")
        return f"Não consegui capturar a tela, senhor. ({exc})"

    if os.environ.get("ULTRON_VISION_CLOUD", "").strip().lower() not in (
        "1", "on", "yes", "true",
    ):
        try:
            answer = _read_screen_local(question, b64)
        except Exception as exc:
            _screen_log(f"visao local falhou: {type(exc).__name__}: {exc}")
            return (
                "Não consegui ler a tela pelo modelo local, senhor. "
                f"Confira se o Ollama está rodando com o modelo {VISION_MODEL} "
                "(ou ligue ULTRON_VISION_CLOUD=1 pra usar o provider configurado)."
            )
        return answer or "Não consegui ler a tela, senhor."
    try:
        url, headers, model = _brain_endpoint()
    except Exception as exc:
        _screen_log(f"endpoint falhou: {type(exc).__name__}: {exc}")
        return "Não consegui montar o serviço de visão, senhor. Detalhe no log da tela."

    if not model or not str(url).startswith("http"):
        _screen_log(
            "config incompleta: "
            f"provider={os.environ.get('ULTRON_PROVIDER', '')!r} url={url!r} "
            f"model={model!r} (confira ULTRON_PROVIDER/ULTRON_API_BASE/"
            "ULTRON_BRAIN_MODEL no ambiente do servidor)"
        )
        return (
            "O modelo de visão não está configurado, senhor. "
            "Confira o provider e o modelo no ambiente do servidor."
        )

    prompt = (question or "").strip() or "Descreva o que está na tela."
    prompt += (
        " Responda em português brasileiro, breve e direto, "
        "só com o que dá pra ver na imagem."
    )
    try:
        base_tokens = int(os.environ.get("ULTRON_READ_SCREEN_MAX_TOKENS", "2000"))
    except ValueError:
        base_tokens = 2000
    # Thinking conta pro teto (ver _chat_stream em ultron_brain.py): 400 era
    # pouco. 2000 dá folga; se ainda vier vazio/length, um retry com o dobro.
    # max_tokens é teto, não gasto: só paga o que o modelo gerar.
    attempts = [base_tokens, base_tokens * 2]
    # Opcional: ULTRON_READ_SCREEN_REASONING=low|none manda reasoning{effort}
    # (formato do Gateway) + reasoning_effort; se o provider recusar (400),
    # o retry vai sem. Default: não manda nada, igual ao _chat_stream.
    effort = os.environ.get("ULTRON_READ_SCREEN_REASONING", "").strip()
    timeout = float(os.environ.get("ULTRON_READ_SCREEN_TIMEOUT", "90") or 90)

    last_finish = ""
    for attempt, max_tokens in enumerate(attempts):
        body: dict = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{b64}"},
                        },
                    ],
                }
            ],
        }
        if effort:
            body["reasoning"] = {"effort": effort}
            body["reasoning_effort"] = effort
        try:
            r = httpx.post(url, json=body, headers=headers, timeout=timeout)
        except Exception as exc:
            _screen_log(
                f"POST falhou model={model} img={info}: "
                f"{type(exc).__name__}: {exc}"
            )
            if "timeout" in type(exc).__name__.lower():
                return "O serviço de visão demorou demais, senhor. Tenta de novo?"
            return "Não consegui falar com o serviço de visão, senhor. Detalhe no log da tela."

        if r.status_code != 200:
            body_txt = (getattr(r, "text", "") or "")[:500]
            _screen_log(
                f"HTTP {r.status_code} model={model} img={info} "
                f"max_tokens={max_tokens} body={body_txt!r}"
            )
            if attempt == 0 and (effort and r.status_code == 400):
                effort = ""  # provider recusou o campo de reasoning: sem ele
                continue
            if attempt == 0 and r.status_code in (429, 500, 502, 503):
                continue
            return f"O serviço de visão respondeu com erro {r.status_code}, senhor."

        try:
            data = r.json()
        except Exception as exc:
            _screen_log(f"resposta não-JSON model={model}: {exc}")
            return "O serviço de visão respondeu algo estranho, senhor."

        if isinstance(data, dict) and data.get("error"):
            _screen_log(f"erro no corpo model={model}: {str(data['error'])[:500]!r}")
            return "O serviço de visão devolveu um erro, senhor. Detalhe no log da tela."

        choice = ((data.get("choices") or [{}])[0]) if isinstance(data, dict) else {}
        message = choice.get("message") or {}
        last_finish = str(choice.get("finish_reason") or "")
        content = message.get("content")
        _screen_log(
            f"ok model={data.get('model', model)} img={info} "
            f"max_tokens={max_tokens} finish={last_finish!r} "
            f"content_type={type(content).__name__} "
            f"content_len={len(content) if isinstance(content, (str, list)) else 0} "
            f"usage={data.get('usage')}"
        )
        text = _vision_text(message)
        if text:
            return text
        if attempt == 0:
            continue  # vazio (thinking comeu o teto?): retry com o dobro
        text = _vision_text(message, allow_reasoning=True)
        if text:
            _screen_log("content vazio; usando reasoning_content como último recurso")
            return text[:800]

    return (
        "Não consegui enxergar a tela, senhor. O modelo respondeu vazio"
        + (f" (finish_reason={last_finish})" if last_finish else "")
        + "; o detalhe ficou no log da tela."
    )


# -- media / input -------------------------------------------------------------------
_VK = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
}


def _tap(vk: int, times: int = 1) -> None:
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


# -- files ---------------------------------------------------------------------------
_HOME = Path.home()
_FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"]
_SKIP_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "AppData",
    "$RECYCLE.BIN",
}
_SECRET_FILE = re.compile(
    r"(\.env$|\.pem$|\.key$|\.pfx$|\.p12$|\.kdbx$|id_rsa|id_ed25519|password|passwd|secret|"
    r"credential|wallet|seed|recovery|cloud-keys|token)",
    re.I,
)
_RISKY_EXT = {
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".hta",
    ".scr",
    ".lnk",
    ".jar",
    ".py",
    ".pyw",
    ".reg",
    ".com",
    ".cpl",
    ".msc",
    ".url",
    ".iso",
    ".img",
    # macOS `open` runs .command/.terminal files and launches .app bundles.
    ".app",
    ".command",
    ".terminal",
}
_LAST_FILES: list[Path] = []


def _roots(folder: str | None) -> list[Path]:
    names = [
        f for f in _FOLDERS if folder and f.lower() == folder.strip().lower()
    ] or _FOLDERS
    roots = [_HOME / n for n in names]
    roots += [p / n for p in _HOME.glob("OneDrive*") for n in names]
    return [r for r in roots if r.is_dir()]


def find_files(name: str = "", kind: str = "", folder: str = "") -> list[Path]:
    words = [w for w in re.split(r"\W+", (name or "").lower()) if w]
    ext = "." + kind.strip(". ").lower() if kind and kind.strip(". ") else ""
    hits: list[tuple[float, Path]] = []
    scanned = 0
    for root in _roots(folder):
        base_depth = len(root.parts)
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [
                d
                for d in dirs
                if d not in _SKIP_DIRS
                and not d.startswith(".")
                and len(Path(dirpath).parts) - base_depth < 4
            ]
            for f in files:
                scanned += 1
                low = f.lower()
                if (
                    _SECRET_FILE.search(low)
                    or (ext and not low.endswith(ext))
                    or not all(w in low for w in words)
                ):
                    continue
                p = Path(dirpath) / f
                try:
                    hits.append((p.stat().st_mtime, p))
                except OSError:
                    pass
            if scanned > 60000:  # ponytail: scan cap keeps it ~1-2 s on a big disk
                break
    hits.sort(reverse=True)
    return [p for _, p in hits[:10]]


def _show(p: Path) -> str:
    try:
        return str(p.relative_to(_HOME))  # no username/full path to the cloud
    except ValueError:
        return p.name


def _clipboard() -> str:
    r = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return (r.stdout or "").strip()


# -- dispatcher ------------------------------------------------------------------------


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "remember":
        fact = re.sub(r"\s+", " ", str(args.get("fact", ""))).strip()[:300]
        if not _asked(
            said,
            r"\b(remember|don'?t forget|note (that|down)|keep in mind|yaad rakh|save (this|that)|lembra|lembre|não esquece|nao esquece|anota|guarda isso)\b",
        ):
            return "Só salvo memórias quando o senhor pede explicitamente para eu lembrar de algo."
        if not fact:
            return "Nada para lembrar, senhor."
        if looks_secret(fact):
            return "Não guardo senhas, códigos nem chaves, senhor. Guarde isso num gerenciador de senhas."
        with _lock, db() as con:
            con.execute(
                "INSERT OR IGNORE INTO memory (fact, ts) VALUES (?,?)",
                (fact, time.time()),
            )
            con.execute(
                "DELETE FROM memory WHERE id <= (SELECT MAX(id) - 200 FROM memory)"
            )
        return f"Guardei, senhor: {fact}"

    if name == "forget":
        words = str(args.get("fact", "")).strip()
        if not words or not _asked(said, r"\b(forget|delete|remove|erase|bhool|esquece|apaga|remove|exclui)\b"):
            return "Só esqueço coisas quando o senhor pede."
        with _lock, db() as con:
            n = con.execute(
                "DELETE FROM memory WHERE fact LIKE ?", (f"%{words}%",)
            ).rowcount
        return f"Esqueci {n} coisa(s), senhor." if n else "Não tinha nada assim salvo, senhor."

    if name == "recall":
        return {"remembered": memory_facts(200)}

    if name == "set_reminder":
        text = str(args.get("text", "")).strip()[:200]
        if not _asked(
            said, r"\b(remind|reminder|alarm|wake me|alert me|yaad dila|notify me|lembra|lembrete|alarme|me acorda|me avisa|notifica)\b"
        ):
            return "Só crio lembretes que o senhor pediu."
        when = _parse_when(args.get("at"), args.get("in_minutes"))
        if not text or when is None:
            return "Preciso saber do que lembrar e quando, senhor (horário local 'YYYY-MM-DD HH:MM' ou in_minutes)."
        if when < datetime.now() - timedelta(minutes=1):
            return f"{when:%Y-%m-%d %H:%M} já passou, senhor. Qual é o horário certo?"
        with _lock, db() as con:
            con.execute(
                "INSERT INTO reminders (due, text) VALUES (?,?)",
                (when.timestamp(), text),
            )
        return f"Lembrete criado para {_nice(when)}, senhor: {text}"

    if name == "list_reminders":
        with _lock, db() as con:
            rows = con.execute(
                "SELECT id, due, text FROM reminders WHERE done=0 ORDER BY due"
            ).fetchall()
        return {
            "reminders": [
                {"id": i, "when": _nice(datetime.fromtimestamp(d)), "text": t}
                for i, d, t in rows
            ]
        }

    if name == "cancel_reminder":
        key = str(args.get("id_or_text", "")).strip()
        with _lock, db() as con:
            if key.isdigit():
                n = con.execute(
                    "UPDATE reminders SET done=1 WHERE done=0 AND id=?", (int(key),)
                ).rowcount
            else:
                n = con.execute(
                    "UPDATE reminders SET done=1 WHERE done=0 AND text LIKE ?",
                    (f"%{key}%",),
                ).rowcount
        return f"Cancelei {n} lembrete(s), senhor." if n else "Nenhum lembrete correspondente, senhor."

    if name == "calendar_events":
        return _untrusted(
            "o calendário do senhor (títulos de eventos podem vir de outras pessoas)",
            calendar_events(args.get("day"), args.get("days") or 1),
        )

    if name == "add_calendar_event":
        title = str(args.get("title", "")).strip()[:150]
        start = _parse_when(args.get("start"), None)
        if not title or start is None:
            return "Preciso de um título e de um horário de início, senhor (horário local 'YYYY-MM-DD HH:MM')."
        end = start + timedelta(minutes=int(args.get("minutes") or 60))
        fmt = "%Y%m%dT%H%M%S"
        url = (
            "https://calendar.google.com/calendar/render?action=TEMPLATE"
            f"&text={quote(title)}&dates={start:{fmt}}/{end:{fmt}}"
        )
        webbrowser.open(url)
        return f"Abri '{title}' para {_nice(start)} no Google Agenda, senhor. Clique em Salvar lá, por favor."

    if name == "morning_brief":
        from ultron.server import ultron_brain

        brief: dict[str, Any] = {"date": f"{datetime.now():%d/%m/%Y}"}
        city = str(args.get("city") or os.environ.get("ULTRON_HOME_CITY", "")).strip()
        parts = {
            "weather": (lambda: ultron_brain.get_weather(city)) if city else None,
            "email": lambda: ultron_brain.check_email(3),
            "calendar": lambda: calendar_events("today"),
            "news": lambda: [
                {"title": n.get("title"), "source": n.get("source")}
                for n in __import__("ddgs")
                .DDGS()
                .news("principais notícias do Brasil hoje", max_results=4)
            ],
        }
        for key, fn in parts.items():
            try:
                brief[key] = (
                    fn()
                    if fn
                    else "cidade desconhecida: peça ao senhor para dizer 'lembra que eu moro em <cidade>'"
                )
            except Exception as exc:
                brief[key] = f"indisponível ({exc})"
        brief["reminders_today"] = [
            r
            for r in run("list_reminders", {}, "")["reminders"]
            if r["when"].endswith("hoje")
        ]
        return _untrusted("clima, caixa de entrada, calendário e notícias", brief)

    if name == "read_screen":
        if not _asked(
            said,
            r"(screen|tela|vendo|enxergando|olhando)",
        ):
            return "Só olho a tela quando o senhor pergunta sobre ela."
        # The vision model's answer goes straight to the user as the final reply.
        return {
            "final": read_screen(str(args.get("question", "")))
            or "Não consegui enxergar a tela, senhor."
        }

    if name in ("media_control", "set_brightness", "lock_pc") and _is_linux():
        from ultron.server import linux_pc_control

        return linux_pc_control.run(name, args, said)

    if name == "media_control":
        action = str(args.get("action", "")).lower().replace(" ", "_").replace("-", "_")
        if action in ("now_playing", "get_volume", "play_search"):  # frente07:win
            return "I can't read what's playing or the exact volume on Windows yet."
        if action == "set_volume":
            level = max(0, min(int(args.get("level") or 0), 100))
            _tap(_VK["volume_down"], 50)  # to 0, then up in 2% steps
            _tap(_VK["volume_up"], round(level / 2))
            return f"Volume ajustado para cerca de {level}%, senhor."
        if action in ("volume_up", "volume_down"):
            _tap(_VK[action], 5)
            return f"Volume {'aumentado' if action.endswith('up') else 'diminuído'} em 10%, senhor."
        if action in _VK:
            _tap(_VK[action])
            return f"Pronto, senhor: {action.replace('_', ' ')}."
        return f"Não conheço a ação de mídia {action}, senhor."

    if name == "set_brightness":
        level = max(0, min(int(args.get("level") or 0), 100))
        r = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
                f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={level}}}) | Out-Null",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (
            f"Brilho ajustado para {level}%, senhor."
            if r.returncode == 0
            else "Esta tela não permite controlar o brilho, senhor."
        )

    if name == "find_files":
        found = find_files(
            str(args.get("name", "")),
            str(args.get("kind", "")),
            str(args.get("folder", "")),
        )
        _LAST_FILES[:] = found
        if not found:
            return "Não encontrei arquivos correspondentes nas suas pastas, senhor."
        return _untrusted(
            "nomes de arquivos no PC",
            [
                {
                    "number": i + 1,
                    "file": _show(p),
                    "modified": f"{datetime.fromtimestamp(p.stat().st_mtime):%d %b %Y %H:%M}",
                    "size_kb": round(p.stat().st_size / 1024),
                }
                for i, p in enumerate(found)
            ],
        )

    if name in ("open_file", "move_file"):
        try:
            p = _LAST_FILES[int(args.get("number")) - 1]
        except (TypeError, ValueError, IndexError):
            return "Use um número do último resultado de find_files, senhor (pesquise antes)."
        if name == "move_file":
            dest = next(
                (
                    f
                    for f in _FOLDERS
                    if f.lower() == str(args.get("to_folder", "")).strip().lower()
                ),
                None,
            )
            if dest is None:
                return f"Só consigo mover arquivos para {', '.join(_FOLDERS)}, senhor."
            return {
                "confirm": f"Vou move {p.name} to {dest}. Diga sim para move it, ou cancele.",
                "action": "move_file",
                "args": {"path": str(p), "to": dest},
            }
        if p.suffix.lower() in _RISKY_EXT or (
            os.name != "nt"
            and os.access(p, os.X_OK)  # `open` runs any executable-bit file
        ):
            return {
                "confirm": f"{p.name} is a program or script; opening it runs it. Diga sim para run it, ou cancele.",
                "action": "open_file",
                "args": {"path": str(p)},
            }
        open_path(str(p))  # a non-executable file the user searched for
        return f"Abri {p.name}, senhor."

    if name == "read_clipboard":
        # Gate + untrusted marking live here, in the module that owns the
        # name; the Linux backend only supplies the raw text (review C2).
        if not _asked(
            said,
            r"\b(clipboard|copied|copy|paste|copiado|copiei|colar|"
            r"área de transferência|area de transferencia)\b",
        ):
            return "Só leio a área de transferência quando o senhor pergunta sobre o que copiou."
        if _is_linux():
            from ultron.server import linux_pc_control

            text = linux_pc_control.read_clipboard_text()[:4000]
        else:
            text = _clipboard()[:4000]
        return _untrusted("a área de transferência", text or "(a área de transferência não tem texto)")

    if name == "lock_pc":
        ctypes.windll.user32.LockWorkStation()
        return "PC bloqueado, senhor."

    if name == "power":
        action = str(args.get("action", "")).lower().strip()
        action = {
            "shutdown": "desligar",
            "shut_down": "desligar",
            "shut down": "desligar",
            "reboot": "reiniciar",
            "restart": "reiniciar",
            "sleep": "suspender",
        }.get(action, action)
        if action not in ("suspender", "reiniciar", "desligar"):
            return "Posso suspender, reiniciar ou desligar o PC, senhor."
        return {
            "confirm": f"Vou {action} the PC. Trabalho não salvo pode ser perdido. Diga sim para {action}, ou cancele.",
            "action": "power",
            "args": {"action": action},
        }

    return f"Não conheço a ferramenta {name}, senhor."


def execute(action: str, args: dict[str, Any]) -> str:
    """Run an action the user approved."""
    if action == "open_file":
        open_path(args["path"])  # approved by the user
        return f"Abri {Path(args['path']).name}."
    if action == "move_file":
        src = Path(args["path"])
        dest = _HOME / args["to"] / src.name
        if dest.exists():
            return f"{dest.name} já existe em {args['to']}; não sobrescrevi."
        shutil.move(str(src), str(dest))
        return f"Movi {src.name} pra {args['to']}."
    if action == "power":
        cmd = {
            "suspender": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "reiniciar": ["shutdown", "/r", "/t", "5"],
            "desligar": ["shutdown", "/s", "/t", "5"],
        }[args["action"]]
        subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (
            f"Certo, senhor: vou {args['action']} em 5 segundos."
            if args["action"] != "suspender"
            else "Suspendendo, senhor."
        )
    return f"Não conheço a ação {action}, senhor."


if __name__ == "__main__":  # self-check of the gates (no side effects)
    assert run("remember", {"fact": "I like tea"}, "what's the weather").startswith(
        "Só"
    )
    assert "Não guardo senhas" in run(
        "remember", {"fact": "my password: hunter2"}, "remember my password: hunter2"
    )
    assert run(
        "set_reminder", {"text": "x", "in_minutes": 5}, "open google"
    ).startswith("Só")
    assert run("read_clipboard", {}, "open notepad").startswith("Só")
    assert run("read_screen", {}, "send it").startswith("Só")
    assert _parse_when("2030-01-02 18:30", None) == datetime(2030, 1, 2, 18, 30)
    assert run("power", {"action": "shutdown"}, "shut down")["action"] == "power"
    assert (
        _SECRET_FILE.search("cloud-keys.env")
        and _SECRET_FILE.search("id_rsa")
        and not _SECRET_FILE.search("report.pdf")
    )
    t = time.time()
    print(
        "files:",
        [_show(p) for p in find_files(kind="pdf", folder="Downloads")][:3],
        f"{time.time() - t:.1f}s",
    )
    print("assistant tool gates ok")
