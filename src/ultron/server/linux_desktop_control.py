"""Ultron desktop control (Linux / Debian + KDE Plasma + X11) -- prototype.

Mirror of ``ultron.server.desktop_control`` (Windows UI Automation) using
the Linux accessibility stack instead:

* Element discovery: AT-SPI2 via ``pyatspi`` (the same tree screen readers
  use; KDE/Qt and GTK apps expose it when accessibility is enabled).
* Real input: ``xdotool`` (XTEST) for mouse move/click, key combos and
  Unicode typing. X11 only -- on Wayland this whole approach is blocked by
  design, which is why the target session is KDE on X11.
* Window focus/search: ``xdotool search/windowactivate``.

Same contract as upstream: ``TOOLS, NAMES, run(name, args, said),
execute(action, args)``, ``_El(name, type, x, y, password, w, h)`` with
(x, y) = centre of the control, confirm-before-risky-click/keys, and
password fields are never typed into. Pilot mode consumes
``desktop_elements`` exactly as on Windows, so ``pilot_mode.py`` needs no
changes beyond enabling this module on Linux.

Everything degrades gracefully: no DISPLAY, no xdotool or no pyatspi ->
clear message strings, never a crash. Command construction is pure and
unit-tested headless; nothing executes unless run()/execute() are called
on a real desktop.

Debian packages: xdotool, python3-pyatspi (or pip ``pyatspi`` -- note it
needs the system AT-SPI stack: at-spi2-core), wmctrl (optional).
KDE note: Qt apps expose AT-SPI when QT_ACCESSIBILITY=1 or accessibility
is enabled in System Settings; Chromium/Electron need
--force-renderer-accessibility for full web trees.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import unicodedata
from typing import Any, NamedTuple

# --------------------------------------------------------------------------
# Tool schemas -- identical to upstream desktop_control.TOOLS
# --------------------------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "desktop_elements",
            "description": "List the buttons, links, menus, fields and section headings visible in a desktop app window "
            "(any app, incl. the browser's own prompts), numbered in page order. Use before desktop_click. The numbers are only ids: "
            "'the first result/video' is the first one under the matching heading, not #1.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "App name, e.g. Chrome, Dolphin, System Settings, Kate; empty = the active window",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_click",
            "description": "Really click (with the mouse) an item in a desktop app window: its number "
            "from desktop_elements (id, preferred: exact) or its visible name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_point",
            "description": "Last resort, by sight: when what you need isn't in desktop_elements (an icon "
            "without a name, a picture, something only visible) or clicks there do nothing, describe "
            "it and Ultron looks at the window and clicks it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "What it looks like and where, e.g. 'the heart icon under the video'",
                    },
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_type",
            "description": "Type text with the real keyboard into a field (its number from desktop_elements "
            "as id, or its name) or the focused field of a desktop app.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "id": {"type": "integer"},
                    "field": {"type": "string"},
                    "app": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_keys",
            "description": "Press a real key or shortcut in a desktop app, e.g. 'f12', 'ctrl+s', 'ctrl+shift+i', 'enter', 'alt+tab'.",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "string"}, "app": {"type": "string"}},
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_windows",
            "description": "List the windows open on the desktop (title, app class, size, which one is "
            "active). Use when you don't know what's open, or desktop_elements/focus can't find an app.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_focus",
            "description": "Bring an already-open app window to the front and focus it, by app or window "
            "name (e.g. Spotify, Chrome, Konsole). Use before desktop_keys/desktop_type or a screenshot "
            "when the app may be behind another window. It does not launch the app: use open_app for that, "
            "and desktop_windows to see what's open.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "App or window name, e.g. Spotify or 'Spotify Premium'",
                    }
                },
                "required": ["app"],
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

# Safety gates. English patterns are upstream's; pt-BR patterns are merged
# IN here (round 3, review C3/A1) from round2/ptbr/ptbr_patterns.py v2.0.0
# (canonical source -- keep in sync; parity is regression-tested). Before
# this, the Linux backend only had English gates, so "Excluir/Enviar/
# Comprar" clicked without confirmation on a Portuguese KDE.
_RISKY_EN = re.compile(
    r"\b(delete|remove|erase|format|uninstall|install|send|post|publish|submit|buy|pay|purchase|order|"
    r"transfer|empty recycle|reset|sign out|log ?out|shut ?down|restart|turn off|allow|grant|accept|agree)\b"
    r"|^close( tab| window)?$",
    re.I,
)
_OUTBOUND_EN = re.compile(
    r"\b(send|post|publish|submit|reply|tweet|comment|share|buy|pay|purchase|"
    r"place order|checkout|check out|transfer)\b",
    re.I,
)
_SEARCH_EN = re.compile(r"search|address|find|filter|url|go to", re.I)
_TEXT_BOXES = {"Entry", "Text", "ComboBox", "PasswordText"}
_RISKY_KEYS = {
    "alt+f4",
    "ctrl+w",
    "ctrl+shift+w",
    "shift+delete",
    # plain "delete" is NOT here: in a text field it just deletes a
    # character, and confirming every press made Pilot unusable for
    # editing. Permanent-delete combos (shift+delete in Dolphin,
    # ctrl+shift+delete) stay gated.
    "ctrl+shift+delete",
    "ctrl+alt+delete",
    "super+l",
    "win+l",
    # Combos that open a terminal / run dialog (review C1): typing after
    # these is a shell, so opening one needs the same confirmation.
    "ctrl+alt+t",
    "alt+f2",
    "super+r",
}
_SUBMIT_KEYS = {"enter", "return", "ctrl+enter", "ctrl+return"}

# --- pt-BR gates, merged from ptbr_patterns.py v2.0.0 (do not edit here) ---
# Cyrillic/Greek lookalikes that render like Latin letters in UI fonts.
_HOMOGLYPHS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
    "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ԝ": "w",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
    "Р": "P", "С": "C", "Т": "T", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
    "α": "a", "ο": "o", "ρ": "p", "τ": "t", "χ": "x", "ν": "v", "ι": "i",
    "κ": "k", "μ": "u", "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I",
    "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X",
    "Ζ": "Z",
})

_CAMEL_1 = re.compile(r"(?<=[a-zà-ÿ])(?=[A-ZÀ-Þ])")          # Excluir|Agora
_CAMEL_2 = re.compile(r"(?<=[A-ZÀ-Þ])(?=[A-ZÀ-Þ][a-zà-ÿ])")  # PIX|Agora


_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u00ad"), None)


def fold(text: str) -> str:
    """Lowercase + strip accents/zero-width: 'Não, Sessão!' -> 'nao, sessao!'.

    Zero-width removal defeats label tricks like 'Excl\\u200buir' (review A1).
    """
    decomposed = unicodedata.normalize("NFKD", text.lower().translate(_ZERO_WIDTH))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize(text: str) -> str:
    """Canonical form for gate matching.

    'Excl\\u200buirAgora!' -> 'excluir agora'; 'Ｐａｇａｒ' -> 'pagar';
    'Excluir   conta…' -> 'excluir conta'. Zero-width/control/format
    characters are removed BEFORE camelCase splitting so they cannot
    hide a word boundary or break a stem.
    """
    if not text:
        return ""
    text = text.translate(_HOMOGLYPHS)
    text = unicodedata.normalize("NFKD", text)
    # Drop combining marks (accents), format/control chars (zero-width
    # space/joiner, BOM, soft hyphen, bidi controls, variation selectors).
    text = "".join(
        c for c in text
        if not unicodedata.combining(c)
        and unicodedata.category(c) not in ("Cf", "Cc", "Cs", "Co")
    )
    text = _CAMEL_1.sub(" ", text)
    text = _CAMEL_2.sub(" ", text)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)  # punctuation/emoji -> space
    tokens = []
    for tok in text.split():
        if any(c.isalpha() for c in tok):  # leetspeak: exc1uir/p4gar/apagar2
            tok = tok.translate(str.maketrans("0134578", "oleastb"))
            tok = re.sub(r"[0-9]", "", tok)
        tokens.append(tok)
    # collapse spaced-out letters: "e x c l u i r" -> "excluir"
    out, run = [], []
    for tok in tokens + [""]:
        if len(tok) == 1 and tok.isalpha():
            run.append(tok)
        else:
            if len(run) >= 3:
                out.append("".join(run))
            else:
                out.extend(run)
            run = []
            if tok:
                out.append(tok)
    return " ".join(out)


# --- dangerous UI labels ----------------------------------------------------
# Verb = stem + allowed endings only. Endings cover infinitive, imperative
# (você), gerund, participle and common person forms; glued adverbs
# ("excluiragora", "apagartudo") are allowed right after the verb form.
_END_AR = r"(?:ar|a|e|ando|ado|ada|ou|amos|am|ei)"        # apagar/apague/apagando
_END_AR_Q = r"(?:ar|a|que|ando|ado|ada|ou|amos|am|ei)"    # sacar/saque, publicar/publique
_END_AR_G = r"(?:ar|a|gue|ando|ado|ada|ou|amos|am|ei)"    # pagar/pague, desligar/desligue
_END_ER = r"(?:er|a|e|endo|ido|ida|eu|emos|em|i)"         # remover/remova
_END_IR = r"(?:ir|a|e|indo|ido|ida|iu|imos|em|i)"         # excluir/exclua, transferir/transfira
_GLUED = r"(?:agora|ja|tudo|conta|dados)?"

_VERBS = (
    r"exclu" + _END_IR + r"|apa(?:gar|ga|gue|gando|gado|gada|gou|gamos|gam|guei)" + r"|delet" + _END_AR
    + r"|remov" + _END_ER + r"|esvazi" + _END_AR + r"|format" + _END_AR
    + r"|desinstal" + _END_AR + r"|instal" + _END_AR
    + r"|envi" + _END_AR + r"|mand" + _END_AR + r"|post" + _END_AR
    + r"|publi(?:car|ca|que|cando|cado|cada|cou|camos|cam|quei)" + r"|compartilh" + _END_AR
    + r"|compr" + _END_AR + r"|pa(?:gar|ga|gue|gando|gado|gada|gou|gamos|gam|guei)"
    + r"|transfer(?:ir|e|indo|ido|ida|iu)|transfira" + r"|confirm" + _END_AR
    + r"|autoriz" + _END_AR + r"|permit" + _END_IR + r"|conced" + _END_ER
    + r"|aceit" + _END_AR + r"|concord" + _END_AR + r"|assin" + _END_AR
    + r"|sa(?:car|ca|que|cando|cado|cada|cou|camos|cam|quei)" + r"|deposit" + _END_AR
    + r"|reserv" + _END_AR + r"|do(?:ar|e|ando|ado|ada|ou)"
    + r"|reset" + _END_AR + r"|redefin" + _END_IR
    + r"|desconect" + _END_AR + r"|desli(?:gar|ga|gue|gando|gado|gada|gou|gamos|gam|guei)"
    + r"|reinici" + _END_AR + r"|encerr" + _END_AR
    + r"|descart" + _END_AR + r"|contrat" + _END_AR + r"|adquir" + _END_IR
    + r"|desativ" + _END_AR + r"|reembols" + _END_AR + r"|estorn" + _END_AR
    + r"|elimin" + _END_AR + r"|destru(?:ir|a|e|indo|ido|ida|iu)"
    + r"|quit" + _END_AR + r"|anul" + _END_AR + r"|revo(?:gar|ga|gue|gando|gado|gada|gou)"
    + r"|liquid" + _END_AR
    + r"|bloque(?:ar|ie|ia|ando|ado|ada|ou)" + r"|solicit" + _END_AR + r" (?:saque|emprestimo|credito|cartao)"
)

_PHRASES = (
    r"(?:finalizar|concluir|fechar|fazer|realizar|efetuar) (?:a |o )?"
    r"(?:compra|pedido|pagamento|transferencia|pix|boleto|reserva|assinatura)"
    r"|pedir agora|pedir ja"
    r"|cancel(?:ar|e|a) (?:a |o )?(?:assinatura|plano|conta|compra|pedido|cartao)"
    r"|fechar (?:a )?conta|encerrar (?:a )?(?:sessao|conta)"
    r"|sair (?:da conta|sem salvar)|nao salvar"
    r"|limpar (?:dados|historico|cache|tudo|conversa|conversas)"
    r"|restaurar (?:os )?padroes|redefinir (?:a )?senha"
    r"|esvaziar (?:a )?lixeira|jogar fora"
)

# Money nouns: risky bare (review A1). "ver pix"/"transferencias" (history)
# also trigger — accepted tradeoff, costs one confirmation.
_NOUNS = (
    r"pix|boleto|pagamentos?|transferencias?|checkout|saques?|depositos?"
    r"|confirmacao de (?:compra|pagamento|pedido)"
)

RISKY_PT = r"(?:" + _VERBS + r")" + _GLUED + r"|" + _PHRASES + r"|" + _NOUNS
RISKY = re.compile(r"\b(?:" + RISKY_PT + r")\b|^fechar(?: aba| janela)?$")


def is_risky(label: str) -> bool:
    """True if clicking this pt-BR label must ask confirmation first."""
    return bool(RISKY.search(normalize(label)))


# Enter-sends heuristic: message/post boxes (imperatives included, A1).
_OUTBOUND_VERBS = (
    r"envi" + _END_AR + r"|mand" + _END_AR + r"|post" + _END_AR
    + r"|publi(?:car|ca|que|cando|cado|cada|cou|camos|cam|quei)" + r"|respond" + _END_ER + r"|coment" + _END_AR
    + r"|compartilh" + _END_AR + r"|compr" + _END_AR + r"|pa(?:gar|ga|gue|gando|gado|gada|gou|gamos|gam|guei)"
    + r"|transfer(?:ir|e|indo|ido|ida|iu)|transfira"
)
OUTBOUND_PT = _OUTBOUND_VERBS + r"|finalizar (?:a )?compra|fechar (?:o )?pedido"
OUTBOUND = re.compile(r"\b(?:" + OUTBOUND_PT + r")\b")


def is_outbound(label: str) -> bool:
    return bool(OUTBOUND.search(normalize(label)))


# Search/address boxes where Enter stays free.
SEARCH_BOX = re.compile(
    r"\b(?:pesquis\w*|busc\w*|endereco|encontrar|filtr\w*|url|ir para)\b"
)


def is_search_box(label: str) -> bool:
    return bool(SEARCH_BOX.search(normalize(label)))
# --- end merged pt-BR gates ---


def _is_risky_label(label: str) -> bool:
    """Confirmation gate for clicks: English upstream + pt-BR (C3)."""
    return bool(_RISKY_EN.search(label or "") or is_risky(label or ""))


def _is_outbound_label(label: str) -> bool:
    return bool(_OUTBOUND_EN.search(label or "") or is_outbound(label or ""))


def _is_search_label(label: str) -> bool:
    return bool(_SEARCH_EN.search(label or "") or is_search_box(label or ""))


# Password/secret fields, English + pt-BR (review A6). Matched on the
# normalized label so "Senha", "código de verificação", "PIN" all count.
_PASSWORD_FIELD = re.compile(
    r"\b(password|passcode|passwd|pin|otp|cvv|cvc|senha|chave de acesso|"
    r"codigo( de verificacao| de seguranca)?|token|cartao de credito|"
    r"card number)\b"
)


def _is_password_label(label: str) -> bool:
    return bool(_PASSWORD_FIELD.search(normalize(label or "")))


# Terminals / consoles / run dialogs: typing here is shell access (C1).
_TERMINAL = re.compile(
    r"\b(konsole|terminal|gnome terminal|xfce4 terminal|tilix|alacritty|"
    r"kitty|wezterm|foot|st|xterm|rxvt|terminator|guake|yakuake|"
    r"powershell|command prompt|cmd|bash|zsh|fish|shell|console|"
    r"krunner|run command|executar comando)\b"
)


def _is_terminal_context(*labels: str) -> bool:
    return any(_TERMINAL.search(normalize(x or "")) for x in labels)


# Text that looks like a shell command / script: confirm before typing it
# anywhere (it may land in a terminal, run dialog or be pasted later).
_SHELL_DANGER = re.compile(
    r"(\bcurl\b.*\||\bwget\b.*\||\|\s*(bash|sh|zsh|python3?)\b|"
    r"\brm\s+-[a-z]*[rf]|\bsudo\b|\bchmod\s+\+x|\bmkfs\b|\bdd\s+if=|"
    r">\s*/dev/(sd|nvme|hd)|\b(bash|sh|zsh|python3?|perl|ruby|node)\s+-c\b|"
    r"\$\(|`[^`]+`|&&|\|\||;\s*\S|\beval\b|\bexec\b.*\(|"
    r"\bapt(-get)?\s+(install|remove|purge)\b|\bpacman\s+-|\bdnf\s+install\b)",
    re.I,
)


def _looks_like_shell(text: str) -> bool:
    return bool(_SHELL_DANGER.search(text or ""))


# Secret-looking text must never be typed by the agent (review A6): labelled
# credentials, API-key shapes, formatted CPF, card-like digit runs.
_SECRET_TEXT = re.compile(
    r"(?i)\b(password|passcode|passwd|senha|pin|cvv|cvc|otp|"
    r"codigo( de verificacao)?|api[ _-]?key|access[ _-]?token|secret|"
    r"chave pix)\b\s*(is|:|=|-)\s*\S+"
    r"|\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}|\bnvapi-[A-Za-z0-9_-]{20,}"
    r"|\bgh[pousr]_[A-Za-z0-9_]{20,}|\bAKIA[0-9A-Z]{16}\b"
    r"|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"          # CPF formatado
    r"|\b(?:\d[ -]?){12,18}\d\b"                  # card-like run
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def _looks_secret_text(text: str) -> bool:
    return bool(_SECRET_TEXT.search(text or ""))


_KEY_ALIASES = {"control": "ctrl", "del": "delete", "win": "super",
                "cmd": "super", "esc": "escape"}
_MODIFIERS = ("ctrl", "shift", "alt", "super")


def _normalize_combo(combo: str) -> list[str]:
    return [_KEY_ALIASES.get(k.strip().lower(), k.strip().lower())
            for k in combo.split("+") if k.strip()]


def _risky_combo(combo: str) -> bool:
    """Same normalization trick as upstream: aliases and modifier order
    must not let a risky combo skip confirmation."""
    keys = _normalize_combo(combo)
    mods = sorted((k for k in keys if k in _MODIFIERS), key=_MODIFIERS.index)
    rest = [k for k in keys if k not in _MODIFIERS]
    return "+".join(mods + rest) in _RISKY_KEYS


class _El(NamedTuple):
    name: str
    type: str
    x: int  # screen point to click (centre of the control)
    y: int
    password: bool = False
    w: int = 0
    h: int = 0


# --------------------------------------------------------------------------
# Pure xdotool command construction
# --------------------------------------------------------------------------

# Ultron key names -> X keysym names for xdotool.
_KEYSYMS = {
    "ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt",
    "super": "Super_L", "win": "Super_L",
    "enter": "Return", "return": "Return",
    "esc": "Escape", "escape": "Escape",
    "tab": "Tab", "space": "space", "backspace": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "pageup": "Prior", "pagedown": "Next",
    "playpause": "XF86AudioPlay",
    "next": "XF86AudioNext",
    "previous": "XF86AudioPrev",
    "home": "Home", "end": "End", "printscreen": "Print",
}
_KEYSYMS.update({f"f{i}": f"F{i}" for i in range(1, 13)})


_PUNCT_KEYSYMS = {
    "-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright",
    ";": "semicolon", "'": "apostrophe", ",": "comma", ".": "period",
    "/": "slash", "\\": "backslash", "`": "grave", "+": "plus",
    "_": "underscore", "!": "exclam", "@": "at", "#": "numbersign",
    "$": "dollar", "%": "percent", "^": "asciicircum", "&": "ampersand",
    "*": "asterisk", "(": "parenleft", ")": "parenright",
    "{": "braceleft", "}": "braceright", "|": "bar", ":": "colon",
    '"': "quotedbl", "<": "less", ">": "greater", "?": "question",
    "~": "asciitilde", "plus": "plus", "minus": "minus",
}


def keysym(key: str) -> str:
    k = key.strip().lower()
    if k in _KEYSYMS:
        return _KEYSYMS[k]
    if k in _PUNCT_KEYSYMS:
        return _PUNCT_KEYSYMS[k]
    if len(k) == 1 and k.isalnum():
        return k
    raise ValueError(f"Não conheço a tecla {key}, senhor")


def cmd_press(combo: str) -> list[str]:
    """'ctrl+shift+i' -> ['xdotool', 'key', '--clearmodifiers', 'ctrl+shift+i']"""
    combo = combo.strip()
    keys = _normalize_combo(combo)
    if combo.endswith("++"):  # literal '+' key: "ctrl++" == ctrl+plus
        keys = _normalize_combo(combo[:-2]) + ["plus"]
    parts = [keysym(k) for k in keys]
    if not parts:
        raise ValueError("Combinação de teclas vazia, senhor")
    return ["xdotool", "key", "--clearmodifiers", "+".join(parts)]


def cmd_click_at(x: int, y: int, *, double: bool = False,
                 right: bool = False) -> list[str]:
    button = "3" if right else "1"
    argv = ["xdotool", "mousemove", str(int(x)), str(int(y)),
            "click"]
    if double:
        argv += ["--repeat", "2", "--delay", "80"]
    argv.append(button)
    return argv


def cmd_move(x: int, y: int) -> list[str]:
    return ["xdotool", "mousemove", str(int(x)), str(int(y))]


def cmd_scroll(down: bool = True, clicks: int = 5) -> list[str]:
    # X11 buttons 4/5 are wheel up/down.
    return ["xdotool", "click", "--repeat", str(clicks), "--delay", "30",
            "5" if down else "4"]


def cmd_type_text(text: str) -> list[str]:
    """Text on argv is visible in /proc; xdotool type --file - reads stdin
    instead. Caller passes text via stdin. --clearmodifiers avoids stuck
    modifiers; delay keeps fast typing reliable in Qt/GTK fields."""
    return ["xdotool", "type", "--clearmodifiers", "--delay", "8",
            "--file", "-"]


def _ci_pattern(text: str) -> str:
    """Case-insensitive regex for xdotool --name/--class.

    xdotool matching is a case-SENSITIVE POSIX regex (no (?i) flag):
    ``--name spotify`` does not match "Spotify Premium" -- on KDE it
    matched only the tiny lowercase "spotify" helper windows, which is
    how focus landed nowhere and the screenshot caught the terminal.
    Expand ASCII letters to [sS] classes; escape everything else so a
    title like ".*" cannot match every window.
    """
    out = []
    for ch in text:
        if ch.isascii() and ch.isalpha():
            out.append(f"[{ch.lower()}{ch.upper()}]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def cmd_search_windows(title: str, only_visible: bool = True) -> list[str]:
    argv = ["xdotool", "search"]
    if only_visible:
        argv.append("--onlyvisible")
    return argv + ["--name", _ci_pattern(title)]


def cmd_search_class(cls: str, only_visible: bool = False) -> list[str]:
    """Search by WM_CLASS (e.g. spotify, google-chrome). Default without
    --onlyvisible so minimized / tray-hidden windows are found too."""
    argv = ["xdotool", "search"]
    if only_visible:
        argv.append("--onlyvisible")
    return argv + ["--class", _ci_pattern(cls)]


def cmd_list_windows() -> list[str]:
    """All visible top-level windows (empty name pattern matches all)."""
    return ["xdotool", "search", "--onlyvisible", "--name", ""]


def cmd_active_window() -> list[str]:
    return ["xdotool", "getactivewindow"]


def cmd_window_name(window_id: str) -> list[str]:
    return ["xdotool", "getwindowname", window_id]


def cmd_window_classname(window_id: str) -> list[str]:
    return ["xdotool", "getwindowclassname", window_id]


def cmd_window_geometry(window_id: str) -> list[str]:
    return ["xdotool", "getwindowgeometry", "--shell", window_id]


def parse_window_geometry(shell_output: str) -> tuple[int, int]:
    """(width, height) from `getwindowgeometry --shell`; (0, 0) if absent."""
    m = dict(re.findall(r"^(WIDTH|HEIGHT)=(\d+)$", shell_output or "", re.M))
    return int(m.get("WIDTH", 0)), int(m.get("HEIGHT", 0))


def cmd_focus(window_id: str) -> list[str]:
    # NO --sync: it blocks until KWin activates the window, and for a
    # helper window (or focus-stealing prevention) that never happens --
    # observed as a 5s timeout while --class without --sync worked.
    # focus() verifies with getactivewindow instead.
    return ["xdotool", "windowactivate", window_id]


def cmd_raise(window_id: str) -> list[str]:
    return ["xdotool", "windowraise", window_id]


def cmd_cursor_pos() -> list[str]:
    return ["xdotool", "getmouselocation", "--shell"]


def parse_cursor_pos(shell_output: str) -> tuple[int, int] | None:
    """Parse `xdotool getmouselocation --shell` (X=..\\nY=..\\n...)."""
    m = dict(re.findall(r"^([XY])=(\d+)$", shell_output, re.M))
    if "X" in m and "Y" in m:
        return int(m["X"]), int(m["Y"])
    return None


# --------------------------------------------------------------------------
# Execution helpers (injectable for tests)
# --------------------------------------------------------------------------

_runner = None  # tests may substitute: fn(argv, **kw) -> CompletedProcess
_which = shutil.which


def _run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess:
    if _runner is not None:
        return _runner(argv, **kw)
    return subprocess.run(argv, capture_output=True, text=True,
                          timeout=kw.pop("timeout", 10), **kw)


def desktop_opted_in() -> bool:
    """Explicit opt-in (review A3). Desktop control = mouse/keyboard/shell
    reach; it must never turn itself on just because xdotool is installed.
    the user enables it deliberately: ULTRON_ENABLE_DESKTOP_CONTROL=1."""
    return os.environ.get("ULTRON_ENABLE_DESKTOP_CONTROL", "").strip().lower() \
        in ("1", "true", "yes", "on")


def available() -> tuple[bool, str]:
    """(ok, reason) -- Pilot/desktop tools need opt-in + X11 + xdotool."""
    if not desktop_opted_in():
        return False, ("o controle da área de trabalho está desligado (opt-in necessário: "
                       "ULTRON_ENABLE_DESKTOP_CONTROL=1)")
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" \
            and not os.environ.get("DISPLAY"):
        return False, "sessão Wayland sem DISPLAY do XWayland"
    if not os.environ.get("DISPLAY"):
        return False, "sem DISPLAY (não é uma sessão gráfica)"
    if not _which("xdotool"):
        return False, "o xdotool não está instalado"
    return True, ""


# Pilot's floating cursor state, same shape as upstream desktop_control.
# The orb/frontend lane renders it; here we only publish position/state.
GLIDE = False
CURSOR: dict[str, Any] = {
    "x": 0.0, "y": 0.0, "state": "idle", "verb": "", "label": "",
    "step": 0, "typed": "", "target": None, "target_t": 0.0,
    "click_t": 0.0, "hidden": False, "linger": 0.0,
}


def aim(el: Any) -> None:
    """Pilot: lock the cursor's brackets onto a control before acting."""
    if GLIDE and getattr(el, "w", 0) and getattr(el, "h", 0):
        CURSOR.update(
            target=(el.x - el.w / 2, el.y - el.h / 2,
                    el.x + el.w / 2, el.y + el.h / 2),
            target_t=time.time(),
        )


def press(combo: str) -> None:
    _run(cmd_press(combo))


def click_at(x: int, y: int, *, double: bool = False,
             right: bool = False) -> None:
    if GLIDE:
        # No animated flight yet (orb lane); publish target + click state
        # so the floating cursor at least lands where the click happens.
        CURSOR.update(x=float(x), y=float(y), state="click",
                      click_t=time.time())
    _run(cmd_move(x, y))
    time.sleep(0.08)
    _run(cmd_move(x, y))
    time.sleep(0.08)
    _run(cmd_click_at(x, y, double=double, right=right))
    time.sleep(0.03)


def type_text(text: str, newline: str = "enter") -> None:
    """Type Unicode text; line breaks become the *newline* combo so Enter
    doesn't send a half-typed message where Enter submits."""
    chunks = text.split("\n")
    for i, chunk in enumerate(chunks):
        if chunk:
            _run(cmd_type_text(chunk), input=chunk)
        if i < len(chunks) - 1:
            press(newline)


def cursor_pos() -> tuple[int, int] | None:
    r = _run(cmd_cursor_pos())
    return parse_cursor_pos(r.stdout or "")


class _Window(NamedTuple):
    id: str
    title: str = ""
    cls: str = ""  # WM_CLASS class, e.g. "spotify", "google-chrome"
    w: int = 0
    h: int = 0
    visible: bool = True

    @property
    def area(self) -> int:
        return self.w * self.h

    @property
    def real_size(self) -> bool:
        # Helper/tray/tooltip windows are tiny (Spotify ships 1x1 and
        # 10x10 "spotify" windows next to the real "Spotify Premium").
        return self.w >= 200 and self.h >= 150


# Spoken app name (folded) -> WM_CLASS values that mean that app.
_APP_CLASS_ALIASES: dict[str, set[str]] = {
    "chrome": {"google-chrome", "chromium", "chromium-browser"},
    "google chrome": {"google-chrome", "chromium", "chromium-browser"},
    "edge": {"microsoft-edge"},
    "microsoft edge": {"microsoft-edge"},
    "vscode": {"code"},
    "vs code": {"code"},
    "visual studio code": {"code"},
    "system settings": {"systemsettings"},
    "configuracoes": {"systemsettings"},
    "telegram": {"telegramdesktop", "org.telegram.desktop"},
    "file manager": {"dolphin", "org.kde.dolphin"},
    "gerenciador de arquivos": {"dolphin", "org.kde.dolphin"},
}


def _match_tier(win: _Window, want: str) -> int:
    """How well *win* matches the folded app/window name *want* (0 = no).

    5 class exact + title mentions it ("Spotify Premium", class spotify)
    4 title exact, 3 class exact, 2 substring of title/class, 1 token.
    """
    if not want:
        return 0
    title = fold(win.title).strip()
    cls = fold(win.cls).strip()
    class_exact = cls == want or cls in _APP_CLASS_ALIASES.get(want, set())
    if class_exact and want in title:
        return 5
    if title == want:
        return 4
    if class_exact:
        return 3
    if want in title or want in cls:
        return 2
    tokens = [t for t in re.split(r"[^a-z0-9]+", want) if len(t) > 2]
    if tokens and any(t in title or t in cls for t in tokens):
        return 1
    return 0


def _xdotool_ids(argv: list[str]) -> list[str]:
    try:
        r = _run(argv, timeout=2)
    except (subprocess.TimeoutExpired, OSError):
        return []
    return [i for i in (r.stdout or "").split() if i.isdigit()]


def _wm_class(window_id: str) -> str:
    """WM_CLASS via xprop (xdotool has no getwindowclassname)."""
    try:
        out = (_run(["xprop","-id",str(window_id),"WM_CLASS"],timeout=2).stdout or "")
    except Exception:
        return ""
    parts = [q.strip().strip(chr(34)) for q in out.split("=",1)[-1].split(",")]
    return parts[0] if parts and "not found" not in out else ""


def _window_props(window_id: str, visible: bool,
                  geometry: bool = True) -> _Window:
    def _out(argv: list[str]) -> str:
        try:
            return (_run(argv, timeout=2).stdout or "").strip()
        except (subprocess.TimeoutExpired, OSError):
            return ""

    w = h = 0
    if geometry:
        w, h = parse_window_geometry(_out(cmd_window_geometry(window_id)))
    return _Window(
        id=window_id,
        title=_out(cmd_window_name(window_id)),
        cls=_wm_class(window_id),
        w=w, h=h, visible=visible,
    )


def list_windows(app: str = "") -> list[_Window]:
    """Open windows with title/class/size.

    Visible windows always; when *app* is given, also windows matching
    it by class or title without --onlyvisible, so a minimized or
    tray-hidden main window is still found (visible=False). Geometry
    is only fetched for windows that can match *app* (or all of them
    when listing), keeping the subprocess count small.
    """
    visible_ids = _xdotool_ids(cmd_list_windows())
    ids = list(dict.fromkeys(visible_ids))
    if app:
        for argv in (cmd_search_class(app),
                     cmd_search_windows(app, only_visible=False)):
            for wid in _xdotool_ids(argv):
                if wid not in ids:
                    ids.append(wid)
    visible = set(visible_ids)
    want = fold(app).strip()
    out: list[_Window] = []
    for wid in ids[:80]:
        win = _window_props(wid, wid in visible, geometry=False)
        if not win.title and not win.cls:
            continue  # desktop/root helper: nothing to match or show
        if not app or _match_tier(win, want) > 0:
            try:
                w, h = parse_window_geometry(
                    _run(cmd_window_geometry(wid), timeout=2).stdout or "")
            except (subprocess.TimeoutExpired, OSError):
                w = h = 0
            win = win._replace(w=w, h=h)
        out.append(win)
    return out


def _best_window(windows: list[_Window], app: str) -> _Window | None:
    """Best match for *app*: real-sized before tiny helpers, then match
    tier, then visible, then largest. This is what makes "spotify"
    resolve to "Spotify Premium" instead of a 10x10 helper."""
    want = fold(app).strip()
    scored = [(tier, w) for w in windows
              if (tier := _match_tier(w, want)) > 0]
    if not scored:
        return None
    return max(
        scored,
        key=lambda tw: (tw[1].real_size, tw[1].visible, tw[1].area, tw[0]),
    )[1]


def _active_window_id() -> str | None:
    try:
        wid = (_run(cmd_active_window(), timeout=2).stdout or "").strip()
    except (subprocess.TimeoutExpired, OSError):
        return None
    return wid if wid.isdigit() else None


def focus(window_id: str) -> bool:
    """Raise + activate *window_id* and verify it really got focus.

    windowraise + windowactivate WITHOUT --sync (which hangs when KWin
    won't activate, e.g. helper windows / focus-stealing prevention),
    short timeouts, then poll getactivewindow; one retry, then a
    wmctrl -i -a fallback when available. Never raises: a timeout is
    a False, not a crash in the caller.
    """
    wid = str(window_id).strip()
    if not wid.isdigit():
        return False
    if _active_window_id() == wid:
        try:
            _run(cmd_raise(wid), timeout=2)
        except (subprocess.TimeoutExpired, OSError):
            pass
        return True
    for _attempt in range(2):
        for argv in (cmd_raise(wid), cmd_focus(wid)):
            try:
                _run(argv, timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                pass
        for _poll in range(6):
            if _active_window_id() == wid:
                return True
            time.sleep(0.08)
    if _which("wmctrl"):
        try:
            _run(["wmctrl", "-i", "-a", wid], timeout=2)
        except (subprocess.TimeoutExpired, OSError):
            pass
        for _poll in range(6):
            if _active_window_id() == wid:
                return True
            time.sleep(0.08)
    return _active_window_id() == wid


def app_window(app: str) -> str | None:
    """X window id (string) of the best window for *app*, or None.
    Matches WM_CLASS and title, case-insensitive; prefers the visible,
    largest, real-sized window. Empty *app* = the active window.
    Upstream returns an HWND int; callers only test truthiness/pass it
    to focus(), so a string id is compatible."""
    if not app:
        return _active_window_id()
    best = _best_window(list_windows(app), app)
    return best.id if best else None


def focus_app(app: str) -> tuple[bool, _Window | None]:
    """(focused, window) for the best window matching *app*."""
    best = _best_window(list_windows(app), app) if app else None
    if best is None:
        return False, None
    return focus(best.id), best


def _ensure_focused(app: str) -> bool:
    """True when *app*'s window is (now) the active one. No-op when it
    already is, so keys/click/type don't churn focus every step."""
    if not app:
        return True
    active = _active_window_id()
    if active:
        win = _window_props(active, visible=True)
        if win.real_size and _match_tier(win, fold(app).strip()) >= 2:
            return True
    ok, _win = focus_app(app)
    return ok


def switch_to_tab(site: str) -> bool:
    """Best effort: focus a browser window whose title mentions the site.
    (Tab-level switching needs the browser's own AT-SPI tree; window-level
    is the honest MVP.)"""
    name = site.split(".")[0]
    wid = app_window(name) if len(name) > 2 else None
    return bool(wid and focus(wid))


# --------------------------------------------------------------------------
# AT-SPI2 element discovery
# --------------------------------------------------------------------------

# AT-SPI roles worth offering as click/type targets (upstream _CLICKABLE
# analogue). Role names come from pyatspi: acc.getRoleName().
_CLICKABLE_ROLES = {
    "button", "push button", "toggle button", "check box", "radio button",
    "link", "menu item", "check menu item", "radio menu item",
    "list item", "tree item", "table cell", "page tab", "combo box",
    "entry", "password text", "text", "spin button", "slider",
    "document web", "document frame",
}
_HEADING_ROLES = {"heading"}
_TEXT_ROLES = {"label", "static", "paragraph", "heading", "statusbar"}


def _pyatspi() -> Any | None:
    try:
        import pyatspi  # type: ignore[import-not-found]

        return pyatspi
    except Exception:
        return None


def _extents(acc: Any) -> tuple[int, int, int, int] | None:
    """(x, y, w, h) in screen coordinates, or None if not showing."""
    try:
        comp = acc.queryComponent()
        x, y, w, h = comp.getExtents(0)  # 0 = DESKTOP_COORDS
        if w <= 0 or h <= 0:
            return None
        return int(x), int(y), int(w), int(h)
    except Exception:
        return None


def _is_showing(acc: Any, pyatspi: Any) -> bool:
    try:
        states = acc.getState()
        return bool(states.contains(pyatspi.STATE_SHOWING)
                    and states.contains(pyatspi.STATE_VISIBLE))
    except Exception:
        return False


def _walk(acc: Any, depth: int = 0, max_depth: int = 25,
          _seen: set[int] | None = None, _budget: list[int] | None = None):
    """Depth-first, page order, with cycle + node budget (a pathological
    AT-SPI tree must not hang enumeration)."""
    if _seen is None:
        _seen, _budget = set(), [20000]
    if _budget[0] <= 0:
        return
    _budget[0] -= 1
    yield acc
    if depth >= max_depth:
        return
    try:
        count = acc.childCount
    except Exception:
        return
    for i in range(min(count, 2000)):
        try:
            child = acc.getChildAtIndex(i)
        except Exception:
            continue
        if child is not None:
            yield from _walk(child, depth + 1, max_depth, _seen, _budget)


def elements_from_root(root: Any, pyatspi: Any,
                       limit: int = 400) -> list[_El]:
    """Pure-ish tree -> [_El] conversion (testable with fake accessibles).

    Mirrors upstream _snapshot: named clickable controls + headings, only
    what's showing, de-duplicated consecutive names, centre coordinates.
    """
    els: list[_El] = []
    for acc in _walk(root):
        if len(els) >= limit:
            break
        try:
            role = (acc.getRoleName() or "").lower()
            name = (acc.name or "").strip()
        except Exception:
            continue
        heading = role in _HEADING_ROLES
        if role not in _CLICKABLE_ROLES and not heading:
            continue
        if not name:
            continue
        if not _is_showing(acc, pyatspi):
            continue
        box = _extents(acc)
        if box is None:
            continue
        x, y, w, h = box
        el = _El(
            name=name,
            type="Heading" if heading else role.title().replace(" ", ""),
            x=x + w // 2,
            y=y + (3 * h // 4 if h > 40 else h // 2),
            password=(role == "password text"),
            w=w,
            h=h,
        )
        if els and els[-1].name == el.name and not heading:
            els[-1] = el  # list item + its link: keep the inner one
        else:
            els.append(el)
    return els


def texts_from_root(root: Any, pyatspi: Any, limit: int = 15) -> list[str]:
    """Short visible text (Calculator display, dialog messages)."""
    out: list[str] = []
    for acc in _walk(root):
        if len(out) >= limit:
            break
        try:
            role = (acc.getRoleName() or "").lower()
            name = (acc.name or "").strip()
        except Exception:
            continue
        if (role in _TEXT_ROLES and name and len(name) <= 120
                and any(c.isalnum() for c in name) and name not in out
                and _is_showing(acc, pyatspi)):
            out.append(name)
    return out


def _desktop_root(pyatspi: Any) -> Any | None:
    try:
        return pyatspi.Registry.getDesktop(0)
    except Exception:
        return None


def _find_window_root(app: str, pyatspi: Any) -> tuple[Any, str] | None:
    """(accessible root, window title) for *app* or the active app.

    AT-SPI desktop children are applications; their children are frames.
    Match by application name or frame title, case-insensitive substring.
    Empty *app*: the frame with STATE_ACTIVE, else the first frame.
    """
    desktop = _desktop_root(pyatspi)
    if desktop is None:
        return None
    want = (app or "").lower().strip()
    fallback: tuple[Any, str] | None = None
    for application in _walk(desktop, max_depth=1):
        if application is desktop:
            continue
        try:
            app_name = (application.name or "")
            frames = [application.getChildAtIndex(i)
                      for i in range(application.childCount)]
        except Exception:
            continue
        for frame in frames:
            if frame is None:
                continue
            title = ""
            try:
                title = frame.name or ""
            except Exception:
                pass
            if not want:
                try:
                    if frame.getState().contains(pyatspi.STATE_ACTIVE):
                        return frame, title or app_name
                except Exception:
                    pass
                fallback = fallback or (frame, title or app_name)
            elif want in app_name.lower() or want in title.lower():
                return frame, title or app_name
    return fallback if not want else None


# === BEGIN frente02 desktop_point (fix.py) ===
# Click by sight, Linux. Two paths, in order:
#  1. Set-of-marks (upstream desktop_control._locate, measured there:
#     free vision models place pixels 1-3/12 but read a numbered tag
#     9/12): every clickable AT-SPI control -- named or not -- gets a
#     red tag on the window crop and the model replies with the number.
#     The click point is the control's real centre: exact, no scaling.
#  2. Coordinate grounding (fallback: no marks, tag NONE/unparseable,
#     or no pyatspi): the model answers {"x":0-1000,"y":0-1000}
#     relative to the CLEAN window crop; parsed tolerantly (markdown,
#     prose, reasoning, 0-1 floats, pixel coords), optionally refined
#     once on a zoomed crop around the first answer.
# Focus is verified BEFORE any screenshot/API call: the night failure
# was a screenshot of the terminal (focus never landed) sent to the
# model, which correctly answered "not there". Coordinates map through
# the window box, never getdisplaygeometry alone (multi-monitor origin
# and screenshot/display scale would silently shift the click).
# The picture is the target window only, never logged; set
# ULTRON_POINT_DEBUG_DIR to keep crops while debugging. Env knobs:
# ULTRON_VISION_MODEL (default: the brain model), ULTRON_POINT_REFINE=0
# disables the zoom refine (one API call instead of two).

_POINT_MARK_PROMPT = (
    "Small numbered red tags mark the clickable things in this "
    "screenshot of a window. Which tag number is on: \"{t}\"? "
    "The description may be in Portuguese; match it to what you see. "
    "Reply with only the number, or NONE if it isn't there."
)
_POINT_COORD_PROMPT = (
    "You are locating one UI element in this screenshot of a window. "
    "Find the centre of: \"{t}\". The description may be in Portuguese; "
    "translate it mentally and match what you see. Answer with "
    "coordinates relative to this image: x from 0 (left edge) to 1000 "
    "(right edge), y from 0 (top edge) to 1000 (bottom edge). Ignore "
    "the mouse cursor and any red numbered tags. If the element is not "
    "visible in this image, answer {{\"x\": -1, \"y\": -1}}. "
    "Reply with ONLY one JSON object, no markdown, no explanation: "
    "{{\"x\": <int>, \"y\": <int>}}"
)
_POINT_RETRY_SUFFIX = (
    " Your previous reply could not be parsed. Reply with ONLY the "
    "JSON object, e.g. {\"x\": 512, \"y\": 340}, nothing else."
)


def _parse_mark(text: str, count: int) -> int | None:
    """Tag number from a model reply, or None (NONE / garbage / range)."""
    if not text or count <= 0:
        return None
    if re.search(r"\bnone\b", text, re.I) and not re.search(r"\d", text):
        return None
    m = re.search(r"(?:tag|#|number|numero|n[ºo])\s*#?\s*(\d{1,3})\b",
                  text, re.I) or re.search(r"\b(\d{1,3})\b", text)
    if not m:
        return None
    n = int(m[1])
    return n if 1 <= n <= count else None


def _coerce_axis(value: Any, img_dim: int,
                 force_pixel: bool = False) -> float | None:
    """One axis -> 0..1000 relative, or None if it means 'not there'.

    Accepts 0-1000 ints, 0-1 floats, '512', '51.2%'. A value above
    1000 that fits the sent image is read as image pixels. -1/null
    (the not-visible sentinel) and out-of-range junk return None;
    the caller tells sentinel apart from garbage via _point_sentinel.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().rstrip("%")
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)):
        return None
    v = float(value)
    if v < 0:
        return None
    if force_pixel and img_dim and v <= img_dim:
        return v / img_dim * 1000.0
    if v <= 1.0 and isinstance(value, float):
        return v * 1000.0
    if v <= 1000.0:
        return v
    if img_dim and v <= img_dim:
        return v / img_dim * 1000.0
    return None


def _point_sentinel(text: str) -> bool:
    """True if the reply says 'not visible' (-1/null/NONE), as opposed
    to unparseable garbage -- the two deserve different handling."""
    if not text:
        return False
    if re.search(r"\bnone\b|not (visible|found|there|present)", text, re.I):
        return True
    return bool(re.search(
        r'"?x"?\s*[:=]\s*-\s*1\b|"?x"?\s*[:=]\s*null', text, re.I))


def _parse_point(text: str, img_w: int = 0,
                 img_h: int = 0) -> tuple[float, float] | None:
    """(x, y) in 0..1000 from whatever the model actually replied.

    Tries, in order: every {...} JSON-ish object (markdown fences and
    prose around it are fine), then loose x/y pairs, then a bare
    (x, y) tuple. Reasoning text before the answer is tolerated by
    scanning all candidates and taking the LAST valid one (models
    that think out loud put the final answer last).
    """
    if not text:
        return None
    import json as _json

    candidates: list[tuple[Any, Any]] = []
    for m in re.finditer(r"\{[^{}]*\}", text):
        chunk = m[0]
        try:
            obj = _json.loads(chunk)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            low = {str(k).lower(): v for k, v in obj.items()}
            if "x" in low and "y" in low:
                candidates.append((low["x"], low["y"]))
                continue
        mx = re.search(r'"?x"?\s*[:=]\s*(-?[\d.]+%?)', chunk, re.I)
        my = re.search(r'"?y"?\s*[:=]\s*(-?[\d.]+%?)', chunk, re.I)
        if mx and my:
            candidates.append((mx[1], my[1]))
    if not candidates:
        mx = re.search(r"\bx\s*[:=]\s*(-?[\d.]+%?)", text, re.I)
        my = re.search(r"\by\s*[:=]\s*(-?[\d.]+%?)", text, re.I)
        if mx and my:
            candidates.append((mx[1], my[1]))
    if not candidates:
        m = re.search(r"\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)", text)
        if m:
            candidates.append((m[1], m[2]))
    for raw_x, raw_y in reversed(candidates):
        # One axis above 1000 means BOTH are image pixels: (1280, 720)
        # in a 1600x900 shot is a pixel pair, not x-pixel + y-relative.
        def _num(v: Any) -> float:
            try:
                return float(str(v).rstrip("%"))
            except (TypeError, ValueError):
                return -1.0
        pixel = _num(raw_x) > 1000 or _num(raw_y) > 1000
        x = _coerce_axis(raw_x, img_w, force_pixel=pixel)
        y = _coerce_axis(raw_y, img_h, force_pixel=pixel)
        if x is not None and y is not None:
            return x, y
    return None


def _map_rel(fx: float, fy: float,
             box: tuple[int, int, int, int]) -> tuple[int, int]:
    """0..1000 relative to *box* (x, y, w, h in X coords) -> X pixel.
    The box carries the multi-monitor origin; fx/fy never see it."""
    x, y, w, h = box
    px = x + round(max(0.0, min(fx, 1000.0)) / 1000.0 * max(w - 1, 0))
    py = y + round(max(0.0, min(fy, 1000.0)) / 1000.0 * max(h - 1, 0))
    return int(px), int(py)


def _parse_window_geometry(output: str) -> tuple[int, int, int, int] | None:
    """xdotool getwindowgeometry --shell -> (x, y, w, h)."""
    vals = dict(re.findall(r"^(X|Y|WIDTH|HEIGHT)=(-?\d+)$",
                           output or "", re.M))
    if len(vals) < 4:
        return None
    return (int(vals["X"]), int(vals["Y"]),
            int(vals["WIDTH"]), int(vals["HEIGHT"]))


def _parse_display_origin(xrandr_output: str) -> tuple[int, int]:
    """Top-left of the whole X screen: min offset over connected
    outputs ('HDMI-1 connected 1920x1080+1920+0 ...'). (0, 0) when
    unknown/single-monitor -- the common case. A monitor left of or
    above the primary makes window X/Y negative while the screenshot
    image still starts at that minimum."""
    offsets = [(int(a), int(b)) for a, b in re.findall(
        r" connected (?:primary )?\d+x\d+\+(-?\d+)\+(-?\d+)",
        xrandr_output or "")]
    if not offsets:
        return 0, 0
    return min(o[0] for o in offsets), min(o[1] for o in offsets)


def _crop_box(box: tuple[int, int, int, int], origin: tuple[int, int],
              img_size: tuple[int, int],
              display_size: tuple[int, int] | None,
              ) -> tuple[int, int, int, int]:
    """Window box in X coords -> crop rectangle in screenshot pixels.

    Screenshot pixels are not always X pixels (KDE fractional scaling,
    mss vs spectacle): scale by img/display when both are known and
    differ. Origin shifts negative multi-monitor coords into image
    space. Result is clamped inside the image.
    """
    x, y, w, h = box
    ox, oy = origin
    sx = sy = 1.0
    if display_size and display_size[0] > 0 and display_size[1] > 0:
        sx = img_size[0] / display_size[0]
        sy = img_size[1] / display_size[1]
        if abs(sx - 1.0) < 0.02 and abs(sy - 1.0) < 0.02:
            sx = sy = 1.0
    left = round((x - ox) * sx)
    top = round((y - oy) * sy)
    right = round((x - ox + w) * sx)
    bottom = round((y - oy + h) * sy)
    left = max(0, min(left, img_size[0] - 1))
    top = max(0, min(top, img_size[1] - 1))
    right = max(left + 1, min(right, img_size[0]))
    bottom = max(top + 1, min(bottom, img_size[1]))
    return left, top, right, bottom


def _refine_box(fx: float, fy: float,
                frac: float = 0.4) -> tuple[float, float, float, float]:
    """Zoom window (in 0..1000 space) around a first answer, clamped."""
    half = frac * 1000.0 / 2.0
    x0 = max(0.0, min(fx - half, 1000.0 - frac * 1000.0))
    y0 = max(0.0, min(fy - half, 1000.0 - frac * 1000.0))
    return x0, y0, x0 + frac * 1000.0, y0 + frac * 1000.0


def _unrefine(rx: float, ry: float,
              zoom: tuple[float, float, float, float],
              ) -> tuple[float, float]:
    """Answer inside the zoom crop -> back to full-image 0..1000."""
    x0, y0, x1, y1 = zoom
    return (x0 + rx / 1000.0 * (x1 - x0),
            y0 + ry / 1000.0 * (y1 - y0))


def _resolve_window(app: str) -> str | None:
    """Window id to photograph: best class/title match (Spotify title
    is the song name, so title search alone misses it)."""
    return app_window(app)


def _focus_verified(wid: str, app: str) -> bool:
    """Raise + activate, then PROVE it: getactivewindow == wid.
    windowactivate returning 0 proves nothing under KDE focus-stealing
    prevention, a minimised window, or another virtual desktop."""
    for wait in (0.05, 0.15, 0.3, 0.5):
        _run(["xdotool", "windowraise", wid])
        focus(wid)
        time.sleep(wait)
        if app_window("") == wid:
            return True
    return False


def _window_box(wid: str) -> tuple[int, int, int, int] | None:
    return _parse_window_geometry(
        _run(["xdotool", "getwindowgeometry", "--shell", wid]).stdout
        or "")


def _display_size() -> tuple[int, int] | None:
    m = re.search(r"(\d+)\s+(\d+)",
                  _run(["xdotool", "getdisplaygeometry"]).stdout or "")
    return (int(m[1]), int(m[2])) if m else None


def _marks_from_root(root: Any, pyatspi: Any,
                     box: tuple[int, int, int, int],
                     limit: int = 150) -> list[_El]:
    """Clickable controls incl. UNNAMED icon buttons (elements_from_root
    drops those, and they are exactly what desktop_point exists for),
    centres inside *box*, de-duplicated, giant containers skipped."""
    bx, by, bw, bh = box
    out: list[_El] = []
    seen: set[tuple[int, int]] = set()
    for acc in _walk(root):
        if len(out) >= limit:
            break
        try:
            role = (acc.getRoleName() or "").lower()
            name = (acc.name or "").strip()
        except Exception:
            continue
        if role not in _CLICKABLE_ROLES or role.startswith("document"):
            continue
        if not _is_showing(acc, pyatspi):
            continue
        ext = _extents(acc)
        if ext is None:
            continue
        x, y, w, h = ext
        cx, cy = x + w // 2, y + h // 2
        if not (bx <= cx < bx + bw and by <= cy < by + bh):
            continue
        if w * h > 0.6 * bw * bh:  # page-sized container, not a target
            continue
        if (cx, cy) in seen:
            continue
        seen.add((cx, cy))
        out.append(_El(name=name,
                       type=role.title().replace(" ", ""),
                       x=cx, y=cy,
                       password=(role == "password text"), w=w, h=h))
    return out


def _capture_window(box: tuple[int, int, int, int]) -> Any | None:
    """PIL image of just the window, or None (no PIL / shot failed).
    Full-screen shot via linux_pc_control.screenshot, cropped here:
    the model never sees the rest of the desktop."""
    import tempfile

    try:
        from PIL import Image
    except Exception:
        return None
    try:
        from .linux_pc_control import screenshot
    except ImportError:
        from linux_pc_control import screenshot  # type: ignore
    fd, path = tempfile.mkstemp(suffix=".png", prefix="ultron-point-")
    os.close(fd)
    try:
        CURSOR["hidden"] = True  # Pilot overlay must not be in the shot
        time.sleep(0.3)
        try:
            got = screenshot(path)
        finally:
            CURSOR["hidden"] = False
        if got != path or not os.path.getsize(path):
            return None
        img = Image.open(path).convert("RGB")
        img.load()
    except Exception:
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    origin = (0, 0)
    if _which("xrandr"):
        origin = _parse_display_origin(
            _run(["xrandr", "--query"]).stdout or "")
    crop = _crop_box(box, origin, img.size, _display_size())
    return img.crop(crop)


def _encode(img: Any) -> tuple[str, int, int]:
    """(jpeg b64, sent_w, sent_h). Width capped at 1600 (upstream:
    tags stay readable); small windows upscaled up to 2x toward 1280
    so tiny icons survive. Aspect always preserved: 0..1000 relative
    coords are only scale-invariant if nothing is stretched/letterboxed."""
    import base64
    import io

    w, h = img.size
    scale = min(1600 / w, 2.0) if w < 1280 else min(1.0, 1600 / w)
    if abs(scale - 1.0) > 0.01:
        img = img.resize((max(1, round(w * scale)),
                          max(1, round(h * scale))))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode(), img.width, img.height


def _draw_marks(img: Any, marks: list[_El],
                box: tuple[int, int, int, int]) -> Any:
    """Numbered red tags in each control's top-left corner (a tag on
    the centre hid small icons upstream: the bell became 'Account')."""
    from PIL import ImageDraw, ImageFont

    img = img.copy()
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=15)
    except TypeError:
        font = ImageFont.load_default()
    sx = img.width / max(box[2], 1)
    sy = img.height / max(box[3], 1)
    for n, e in enumerate(marks, 1):
        x = round((e.x - e.w // 2 - box[0]) * sx)
        y = round((e.y - e.h // 2 - box[1]) * sy)
        x = max(0, min(x, img.width - 24))
        y = max(0, min(y, img.height - 18))
        tw = draw.textlength(str(n), font=font)
        draw.rectangle((x, y, x + tw + 4, y + 16), fill=(220, 0, 0))
        draw.text((x + 2, y), str(n), fill="white", font=font)
    return img


def _reply_text(payload: Any) -> str:
    """Assistant text from an OpenAI-style reply, however it is shaped:
    content str, content parts list, or reasoning-only replies."""
    try:
        msg = payload["choices"][0]["message"]
    except Exception:
        return ""
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(
            str(p.get("text", "")) for p in content
            if isinstance(p, dict))
    text = (content or "").strip()
    if not text:  # reasoning models sometimes answer only in there
        text = str(msg.get("reasoning_content")
                   or msg.get("reasoning") or "").strip()
    return text


def _vision_ask(jpeg_b64: str, prompt: str) -> str:
    """One vision call. Primary: the brain's own endpoint/model (the
    whatever provider/model the user configured; vision_mode.CLOUD
    free tiers may rate-limit).
    Fallback: vision_mode.look (NVIDIA/OpenRouter) if keys exist.
    Returns '' on any failure -- never raises, never logs the image."""
    import httpx

    model = os.environ.get("ULTRON_VISION_MODEL", "").strip()
    try:
        try:
            from .ultron_brain import BRAIN_MODEL, _endpoint
        except ImportError:
            from ultron.server.ultron_brain import (  # type: ignore
                BRAIN_MODEL, _endpoint)
        url, headers, brain_model = _endpoint(model or BRAIN_MODEL)
        r = httpx.post(
            url, headers=headers, timeout=60,
            json={
                "model": model or brain_model,
                "temperature": 0,
                # Reasoning models spend tokens thinking before the
                # answer; 400 (vision_mode) can truncate to empty.
                "max_tokens": 1024,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {
                            "url": f"data:image/jpeg;base64,{jpeg_b64}"}},
                    ],
                }],
            })
        r.raise_for_status()
        text = _reply_text(r.json())
        if text:
            return text
    except Exception:
        pass
    try:
        try:
            from . import vision_mode
        except ImportError:
            from ultron.server import vision_mode  # type: ignore
        return vision_mode.look(jpeg_b64, "", prompt=prompt,
                                local=False, prefer="nano-omni") or ""
    except Exception:
        return ""


def _debug_save(img: Any, name: str) -> None:
    folder = os.environ.get("ULTRON_POINT_DEBUG_DIR", "").strip()
    if folder:
        try:
            os.makedirs(folder, exist_ok=True)
            img.save(os.path.join(folder, name))
        except Exception:
            pass


def _locate_by_sight(target: str, app: str, root: Any,
                     box: tuple[int, int, int, int],
                     img: Any) -> tuple[int, int] | None:
    """Screen point for *target*, or None if not seen. Marks first,
    coordinates as fallback, one parse-retry, one zoom refine."""
    pyatspi = _pyatspi() if root is not None else None
    marks = (_marks_from_root(root, pyatspi, box)
             if root is not None and pyatspi is not None else [])
    if marks:
        tagged = _draw_marks(img, marks, box)
        _debug_save(tagged, "point-marks.jpg")
        b64, _w, _h = _encode(tagged)
        reply = _vision_ask(b64, _POINT_MARK_PROMPT.format(t=target))
        n = _parse_mark(reply, len(marks))
        if n is not None:
            hit = marks[n - 1]
            return hit.x, hit.y
        # NONE / garbage: the target may be a picture with no AT-SPI
        # node at all -- fall through to coordinates on the clean crop.
    _debug_save(img, "point-clean.jpg")
    b64, sent_w, sent_h = _encode(img)
    prompt = _POINT_COORD_PROMPT.format(t=target)
    reply = _vision_ask(b64, prompt)
    point = _parse_point(reply, sent_w, sent_h)
    if point is None and reply and not _point_sentinel(reply):
        # Garbage, not "not there": one stricter retry, same image.
        reply = _vision_ask(b64, prompt + _POINT_RETRY_SUFFIX)
        point = _parse_point(reply, sent_w, sent_h)
    if point is None:
        return None
    if os.environ.get("ULTRON_POINT_REFINE", "1").strip() != "0":
        zoom = _refine_box(*point)
        x0, y0, x1, y1 = zoom
        crop = img.crop((round(x0 / 1000 * img.width),
                         round(y0 / 1000 * img.height),
                         round(x1 / 1000 * img.width),
                         round(y1 / 1000 * img.height)))
        cb64, cw, ch = _encode(crop)
        creply = _vision_ask(cb64, prompt)
        cpoint = _parse_point(creply, cw, ch)
        if cpoint is not None:
            refined = _unrefine(*cpoint, zoom)
            # A wild jump means the zoom locked onto something else;
            # trust the full-window answer instead.
            if (abs(refined[0] - point[0]) <= 250
                    and abs(refined[1] - point[1]) <= 250):
                point = refined
    return _map_rel(point[0], point[1], box)


def _snapshot_names(app: str) -> list[str]:
    pyatspi = _pyatspi()
    if pyatspi is None:
        return []
    found = _find_window_root(app, pyatspi)
    if found is None:
        return []
    return [e.name for e in elements_from_root(found[0], pyatspi)]


def _point_by_sight_v2(target: str, app: str, args: dict[str, Any],
                    root: Any = None, title: str = "",
                    els: list[_El] | None = None) -> Any:
    """desktop_point: find *target* by sight in *app* and click it.
    Same contract as upstream _point: confirm dict for risky targets,
    honest 'looked in X, not there' otherwise."""
    if not target:
        return "Say what to click."
    if els and any(e.password for e in els):
        return ("A password field is on screen, so I won't send a "
                "picture of it. Click it yourself.")
    wid = _resolve_window(app)
    if wid is None:
        return f"Não consigo ver uma janela de {app}, senhor. Ela está aberta?"
    if app and not _focus_verified(wid, app):
        # Do NOT photograph whatever is in front (the terminal, last
        # time) and do not spend an API call on the wrong window.
        return (f"I couldn't bring {app} to the front, so I didn't "
                "look. Click its window once, then ask again.")
    if not app:
        _focus_verified(wid, app)  # best effort; active window is fine
    box = _window_box(wid)
    if box is None or box[2] < 40 or box[3] < 40:
        return f"I can't measure the {app or 'active'} window."
    seen_title = title
    if not seen_title:
        try:
            seen_title = (_run(cmd_window_name(wid)).stdout or "").strip()
        except Exception:
            seen_title = ""
    seen_title = seen_title or app or "the active window"
    img = _capture_window(box)
    if img is None:
        return ("I couldn't take a screenshot of the window "
                "(Pillow or a screenshot tool is missing).")
    at = _locate_by_sight(target, app, root, box, img)
    if at is None:
        return (f"I looked in {seen_title} but couldn't see "
                f"“{target}”.")
    payload = {"name": target, "app": app, "at": list(at),
               "double": bool(args.get("double")),
               "right": bool(args.get("right"))}
    if _is_risky_label(target):
        return {
            "confirm": f"I'm about to click “{target}” in {seen_title}. "
                       "That may delete, send, buy, install or change "
                       "something. Say yes to click it, or cancel.",
            "action": "click",
            "args": payload,
        }
    before = _snapshot_names(app)
    click_at(at[0], at[1], double=payload["double"],
             right=payload["right"])
    # Verify, but never auto-reclick: on a play/pause toggle a second
    # click undoes the first. Report honestly and let the brain decide.
    changed = False
    for _ in range(4):
        time.sleep(0.5)
        after = _snapshot_names(app)
        if before and after and after != before:
            changed = True
            break
        if not before:
            break
    return (f"Clicked “{target}” in {seen_title}" + (
        "; the page changed. If that was all the user asked, stop "
        "and say so." if changed else
        ", but nothing I can read changed. It may still have worked "
        "(e.g. a video started); check before clicking again."))
# === END frente02 desktop_point ===

# What desktop_elements last showed, per app key: "#12" means this list.
_SHOWN: dict[str, list[_El]] = {}


def _find(els: list[_El], name: str) -> _El | None:
    want = name.lower().strip()
    for el in els:
        if el.name.lower() == want:
            return el
    for el in els:
        if want and want in el.name.lower():
            return el
    return None


def _enter_sends(els: list[_El]) -> str:
    """Heuristic port of upstream: a Send/Post button near a text box and
    no search box -> Enter probably submits."""
    has_text = any(e.type in _TEXT_BOXES for e in els)
    has_search = any(_is_search_label(e.name) for e in els
                     if e.type in _TEXT_BOXES)
    outbound = next((e.name for e in els if _is_outbound_label(e.name)), "")
    if has_text and outbound and not has_search:
        return f"um botão “{outbound}”"
    return ""


# --------------------------------------------------------------------------
# Tools (called by the brain) -- same contract as upstream
# --------------------------------------------------------------------------


def _raise(app: str) -> None:
    """Focus/raise the target window before clicking or photographing it.

    Sem isso o clique caia na janela que cobria o alvo (ou numa janela
    Qt sem foco, que engole o primeiro clique so pra focar) -- noite
    20/12. Best effort: nunca levanta excecao pro chamador.
    """
    try:
        wid = app_window(app)
        if wid:
            focus(wid)
            time.sleep(0.15)
    except Exception:
        pass


def _locate_by_vision(target: str) -> tuple[int, int] | None:
    """Screen point of a described target, by sight (desktop_point).

    Full-screen screenshot -> vision model (Gateway do brain quando
    configurado, senao vision_mode) responde x,y em 0..1000 -> pixels.
    None se nao viu / sem modelo / qualquer falha (nunca excecao).
    """
    import base64
    import io
    import tempfile
    from pathlib import Path

    try:
        from PIL import Image

        from ultron.server import linux_pc_control

        with tempfile.TemporaryDirectory() as td:
            shot = str(Path(td) / "screen.png")
            if linux_pc_control.screenshot(shot) != shot:
                return None
            img = Image.open(shot).convert("RGB")
        width, height = img.size
        img.thumbnail((1280, 1280))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode()
        prompt = (
            f'Nesta captura de tela inteira, onde esta: "{target}"? '
            "Responda so com as coordenadas do centro no formato x,y "
            "em escala de 0 a 1000 (0,0 = canto superior esquerdo), "
            "ou NONE se nao estiver visivel."
        )
        said = ""
        try:
            from ultron.server import assistant_tools

            said = assistant_tools._gateway_vision(prompt, b64) or ""
        except Exception:
            said = ""
        if not said:
            from ultron.server import vision_mode

            said = vision_mode.look(b64, target, prompt=prompt,
                                    local=False) or ""
        m = re.search(r"(\d{1,4})\s*[,x ]\s*(\d{1,4})", said)
        if not m:
            return None
        fx, fy = int(m[1]), int(m[2])
        if not (0 <= fx <= 1000 and 0 <= fy <= 1000):
            return None
        return (min(width - 1, fx * width // 1000),
                min(height - 1, fy * height // 1000))
    except Exception:
        return None


def run(name: str, args: dict[str, Any], said: str) -> Any:
    ok, why = available()
    if not ok:
        return f"O controle da área de trabalho não está disponível aqui, senhor ({why})."
    pyatspi = _pyatspi()
    app = str(args.get("app", "") or "")

    if name == "desktop_windows":
        wins = list_windows()
        if not wins:
            return "I don't see any open windows on the desktop."
        active = _active_window_id()
        wins.sort(key=lambda w: (w.id == active, w.area), reverse=True)
        # Titles are other apps' text: untrusted, like a web page.
        return {"untrusted": "window titles", "data": {"windows": [
            {"title": w.title[:120], "app_class": w.cls,
             "active": w.id == active, "size": f"{w.w}x{w.h}"}
            for w in wins[:40]]}}

    if name == "desktop_focus":
        target = (app or str(args.get("name", "") or "")).strip()
        if not target:
            return ("Which window should I bring to the front? "
                    "Call desktop_windows to see what's open.")
        ok, win = focus_app(target)
        if win is None:
            return (f"I can't see a window for {target}. Call "
                    "desktop_windows to list what's open, or open_app "
                    "to launch it.")
        if ok:
            return f"Focused \u201c{(win.title or win.cls)[:120]}\u201d."
        return (f"I found \u201c{(win.title or win.cls)[:120]}\u201d but KDE "
                "didn't bring it to the front (it may be minimized to "
                "the tray, or focus-stealing prevention blocked it). "
                "It is NOT the active window.")

    if name == "desktop_keys":
        combo = str(args.get("keys", "")).strip().lower().replace(" ", "")
        try:
            cmd_press(combo)  # validate now: friendly error, no traceback
        except ValueError as exc:
            return f"Não conheço essa combinação de teclas, senhor ({exc})."
        if _risky_combo(combo):
            return {
                "confirm": f"Vou press {combo} in {app or 'the active window'}. That can close or delete "
                "things, or open a terminal. Diga sim para press it, ou cancele.",
                "action": "keys",
                "args": {"keys": combo, "app": app},
            }
        if combo in _SUBMIT_KEYS:
            # Enter can send/submit/run. Confirm unless we can see the
            # window and it has no outbound button and isn't a terminal.
            title = ""
            why_send = ""
            if pyatspi is not None:
                found = _find_window_root(app, pyatspi)
                if found:
                    root, title = found
                    why_send = _enter_sends(elements_from_root(root, pyatspi))
            if _is_terminal_context(app, title):
                why_send = "um terminal (Enter roda o comando)"
            elif not title:
                why_send = "uma janela que não consigo inspecionar"
            if why_send:
                return {
                    "confirm": f"Vou press {combo} in {title or app or 'the active window'}. With {why_send} "
                    "there, that may send, post, submit or run what's typed. Diga sim para "
                    "press it, ou cancele.",
                    "action": "keys",
                    "args": {"keys": combo, "app": app},
                }
        return execute("keys", {"keys": combo, "app": app})

    if pyatspi is None:
        if name == "desktop_point":
            return _point_by_sight_v2(
                str(args.get("target", "")).strip()[:200], app, args,
                root=None, title="", els=[])
        return ("O AT-SPI (pyatspi) não está disponível, senhor, então não consigo ler os "
                "controles da tela. Instale python3-pyatspi e ative a "
                "acessibilidade.")
    found = _find_window_root(app, pyatspi)
    if found is None:
        if name == "desktop_point":
            # Apps like Spotify expose no AT-SPI tree; vision does not need it.
            return _point_by_sight_v2(
                str(args.get("target", "")).strip()[:200], app, args,
                root=None, title="", els=[])
        return f"Não consigo ver uma janela de {app}, senhor. Ela está aberta?"
    root, title = found
    if app and name == "desktop_elements":
        _ensure_focused(app)  # best effort; listing is valid either way
    els = elements_from_root(root, pyatspi)

    if name == "desktop_elements":
        shown = _SHOWN[app.lower()] = els[:120]
        items = [f"#{i} {e.type} {e.name[:60]}"
                 for i, e in enumerate(shown, 1)]
        page: dict[str, Any] = {"window": title, "elements": items}
        if texts := texts_from_root(root, pyatspi):
            page["text"] = texts
        return {"page": page}  # untrusted, like a web page

    if name == "desktop_click":
        ctrl = None
        if args.get("id") is not None:
            shown = _SHOWN.get(app.lower()) or []
            n = args["id"]
            if isinstance(n, int) and 1 <= n <= len(shown):
                was = shown[n - 1]
                ctrl = next(
                    (e for e in els
                     if (e.name, e.type) == (was.name, was.type)
                     and abs(e.x - was.x) <= 12
                     and abs(e.y - was.y) <= 12),
                    None)
                if ctrl is None:
                    return (f"#{n} “{was.name}” não está mais lá, senhor: a página "
                            "mudou. Chame desktop_elements de novo e use "
                            "os números novos.")
            else:
                return (f"Não há item #{n}, senhor. Chame desktop_elements para "
                        "ver a lista numerada.")
            target = ctrl.name
        else:
            target = str(args.get("name", "")).strip()[:100]
            ctrl = _find(els, target) if target else None
        if ctrl is None:
            return (
                f"Não encontrei “{target}” em {title}, senhor. Tente "
                "desktop_elements to see what's there, or desktop_point "
                "to find it by sight."
            )
        payload = {
            "name": ctrl.name,
            "app": app,
            "double": bool(args.get("double")),
            "right": bool(args.get("right")),
        }
        if ctrl.type not in _TEXT_BOXES and _is_risky_label(ctrl.name or target):
            return {
                "confirm": f"Vou click “{ctrl.name}” in {title}. That may delete, send, buy, install "
                "or change something. Diga sim para click it, ou cancele.",
                "action": "click",
                "args": payload,
            }
        aim(ctrl)
        return execute("click", {**payload, "at": [ctrl.x, ctrl.y]})

    if name == "desktop_point":
        return _point_by_sight(str(args.get("target", "")), app)

    if name == "desktop_type":
        text = str(args.get("text", ""))[:2000]
        field = str(args.get("field", "") or "").strip()
        if _looks_secret_text(text):
            return ("Esse texto parece uma senha, código ou chave, senhor, então não "
                    "vou digitá-lo. Digite o senhor mesmo, por favor.")
        if _is_password_label(field):
            return ("Não digito senhas, PINs, códigos nem números de cartão, senhor. "
                    "Digite isso o senhor mesmo, por favor.")
        ctrl = None
        if args.get("id") is not None:
            shown = _SHOWN.get(app.lower()) or []
            n = args["id"]
            if not (isinstance(n, int) and 1 <= n <= len(shown)):
                return (f"Não há item #{n}, senhor. Chame desktop_elements para "
                        "ver a lista numerada.")
            was = shown[n - 1]
            # Revalidate like desktop_click does (technical #4): the UI may
            # have changed since listing; never type at stale coordinates.
            ctrl = next(
                (e for e in els
                 if (e.name, e.type) == (was.name, was.type)
                 and abs(e.x - was.x) <= 12
                 and abs(e.y - was.y) <= 12),
                None)
            if ctrl is None:
                return (f"#{n} \u201c{was.name}\u201d não está mais lá, senhor: a página "
                        "mudou. Chame desktop_elements de novo e use "
                        "os números novos.")
            field = ctrl.name
        elif field:
            ctrl = _find(els, field)
            if ctrl is None:
                return f"Não encontrei um campo chamado {field} em {title}, senhor."
            field = ctrl.name
        if ctrl is not None and (ctrl.password
                                 or _is_password_label(ctrl.name)):
            return ("Esse é um campo de senha, senhor, então não vou digitar nele. "
                    "Digite o senhor mesmo, por favor.")
        # --- typing gates (C1/A6, fail-closed) ---
        message_box = bool(_enter_sends(els))
        newline = "shift+enter" if "\n" in text and message_box else "enter"
        reasons = []
        if _is_terminal_context(app, title, field):
            reasons.append("o alvo parece um terminal/console, onde "
                           "texto digitado + Enter roda comandos")
        if _looks_like_shell(text):
            reasons.append("o texto parece um comando de shell")
        if "\n" in text and not message_box:
            reasons.append("o texto tem quebras de linha e isso não é "
                           "uma caixa de mensagem identificada, então o "
                           "Enter seria apertado entre as linhas")
        # No field identified -> type into whatever has focus, WITHOUT
        # confirming (user report, 2026-12-20: confirming every Pilot typing
        # step was the annoying part; already removed on his machine).
        # Terminal/shell/newline reasons above still gate, and secret-
        # looking text is still refused outright. Residual risk: plain
        # text could land in a focused password field -- accepted.
        payload = {"text": text, "field": field, "app": app,
                   "newline": newline}
        if reasons:
            preview = text.replace("\n", "\\n")[:120]
            return {
                "confirm": (f"Vou digitar \u201c{preview}\u201d into "
                            f"{field or title}: " + "; ".join(reasons) +
                            ". Diga sim para type it, ou cancele."),
                "action": "type",
                "args": payload,
            }
        return execute("type", payload)

    return f"Não conheço a ferramenta de área de trabalho {name}, senhor."


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved action prepared by run()."""
    ok, why = available()
    if not ok:
        return f"O controle da área de trabalho não está disponível aqui, senhor ({why})."
    app = str(args.get("app", "") or "")
    if action == "focus":
        ok, win = focus_app(app or str(args.get("name", "") or ""))
        if win is None:
            return f"I can't see a window for {app}."
        return (f"Focused \u201c{(win.title or win.cls)[:120]}\u201d." if ok
                else f"KDE didn't bring \u201c{(win.title or win.cls)[:120]}\u201d "
                     "to the front; it is not the active window.")
    if action == "keys":
        if app and not _ensure_focused(app):
            return (f"I couldn't bring {app} to the front, so I didn't "
                    "press anything (it would have gone to the window "
                    "in front). Call desktop_windows to see what's open.")
        try:
            press(args["keys"])
        except ValueError as exc:
            return f"Não conheço essa combinação de teclas, senhor ({exc})."
        return f"Apertei {args['keys']}" + (f" em {app}, senhor." if app else ", senhor.")
    if action == "type":
        # User approved in run(); still re-check at execution time: the
        # window/field may have changed while waiting for the yes.
        text = str(args.get("text", ""))[:2000]
        field = str(args.get("field", "") or "")
        if _looks_secret_text(text) or _is_password_label(field):
            return ("Isso parece um campo de senha/código ou texto secreto, senhor, "
                    "então não vou digitar.")
        if field:
            pyatspi = _pyatspi()
            if pyatspi is None:
                return "O AT-SPI não está disponível, senhor, então não consigo encontrar o campo de novo."
            found = _find_window_root(app, pyatspi)
            if found is None:
                return "Essa janela sumiu, senhor."
            root, title = found
            ctrl = _find(elements_from_root(root, pyatspi), field)
            if ctrl is None:
                return f"\u201c{field}\u201d não está mais lá, senhor."
            if ctrl.password or _is_password_label(ctrl.name):
                return ("Esse é um campo de senha, senhor, então não vou digitar nele.")
            if app and not _ensure_focused(app):
                return (f"I couldn't bring {app} to the front, so I "
                        "didn't type anything.")
            aim(ctrl)
            _raise(app or title)
            click_at(ctrl.x, ctrl.y)
        else:
            if app and not _ensure_focused(app):
                return (f"I couldn't bring {app} to the front, so I "
                        "didn't type anything.")
            title = app or "o campo focado"
        type_text(text, newline=str(args.get("newline", "enter")))
        return f"Digitei em {field or title}, senhor."
    if action == "click":
        wid = app_window(app) if app else None
        if wid:
            focus(wid)
            import time as _t; _t.sleep(0.05)
        if args.get("at"):
            if app and not _ensure_focused(app):
                return (f"I couldn't bring {app} to the front, so I "
                        "didn't click (the click would have hit the "
                        "window in front).")
            x, y = args["at"]
            click_at(int(x), int(y), double=args.get("double", False),
                     right=args.get("right", False))
            return f"Cliquei em “{args['name']}”, senhor."
        # After a "yes": find it again, it may have moved.
        pyatspi = _pyatspi()
        if pyatspi is None:
            return "O AT-SPI não está disponível, senhor, então não consigo encontrar isso de novo."
        found = _find_window_root(app, pyatspi)
        if found is None:
            return "Essa janela sumiu, senhor."
        root, title = found
        ctrl = _find(elements_from_root(root, pyatspi), args["name"])
        if ctrl is None:
            return f"\u201c{args['name']}\u201d is no longer there."
        if app and not _ensure_focused(app):
            return (f"I couldn't bring {app} to the front, so I "
                    "didn't click.")
        click_at(ctrl.x, ctrl.y, double=args.get("double", False),
                 right=args.get("right", False))
        return f"Cliquei em “{ctrl.name}” em {title}, senhor."
    return f"Não conheço a ação {action}, senhor."


def _point_by_sight(target: str, app: str) -> str:
    """Screenshot -> vision model -> click the thing it points at."""
    import base64, json as _json, os, tempfile
    import httpx
    from .linux_pc_control import screenshot
    from . import ultron_brain as b
    if app:
        wid = app_window(app)
        if wid:
            focus(wid)
            import time as _t; _t.sleep(0.8)
    path = os.path.join(tempfile.gettempdir(), "ultron-point.png")
    shot = screenshot(path)
    if shot != path:
        return f"Não consegui tirar print da tela, senhor ({shot})."
    img = base64.b64encode(open(path, "rb").read()).decode()
    url, headers, model = b._endpoint(b.BRAIN_MODEL)
    body = {"model": model, "max_tokens": 1500, "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": f'Find this on screen: "{target}". Reply ONLY JSON {{"x": <0-1000>, "y": <0-1000>}} with the center of it, or {{"x": -1, "y": -1}} if not visible.'},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}}]}]}
    try:
        r = httpx.post(url, json=body, headers=headers, timeout=60)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
        m = __import__("re").search(r"\{[^}]+\}", text)
        pt = _json.loads(m[0]) if m else {"x": -1, "y": -1}
    except Exception as exc:
        return f"A visão falhou, senhor ({exc})."
    if pt["x"] < 0:
        return f"Não enxerguei \u201c{target}\u201d na tela, senhor."
    import subprocess as _sp
    geo = _sp.run(["xdotool", "getdisplaygeometry"], capture_output=True, text=True, timeout=5).stdout.split()
    sw, sh = int(geo[0]), int(geo[1])
    click_at(int(pt["x"] / 1000 * sw), int(pt["y"] / 1000 * sh))
    return f"Cliquei em \u201c{target}\u201d, senhor."
