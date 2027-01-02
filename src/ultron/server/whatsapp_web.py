"""Local Windows accessibility controls for the signed-in WhatsApp Web tab."""

import re
import time
from urllib.parse import urlsplit

from ultron import owner_lock
from ultron.server import pilot_mode

SITE = r"whats?\s*app(?: web)?"
_sessions = {}


def parse(text, recent=False):
    """Return a contact and optional message. Never infer a recipient from prose."""
    text = re.sub(
        r"^(?:(?:hey|ultron|please|now|okay|can you|could you)[, ]+)+",
        "",
        text.strip(),
        flags=re.I,
    )
    if re.fullmatch(rf"(?:open|launch|go to) {SITE}[.!?]*", text, re.I):
        return "", ""
    prefixed = re.match(rf"^(?:(?:open|go to|on|in) )?{SITE}[, ]+(?:and )?", text, re.I)
    suffix = re.search(rf" (?:on|in|via) {SITE}[.!?]*$", text, re.I)
    if not (prefixed or suffix or recent):
        return None
    if prefixed:
        text = text[prefixed.end() :]
    elif suffix:
        text = text[: suffix.start()]
    elif re.match(r"open\b", text, re.I) and not re.search(r"\bchat\b", text, re.I):
        return None
    match = re.fullmatch(
        r"(?:open (?:the )?(?:chat (?:with|of|for) )?|"
        r"(?:send (?:a )?(?:message|text) to |message |text |chat with ))"
        r"(.+?)(?:(?:[:,]\s*| (?:and (?:send|message|say|text)"
        r"(?: (?:the )?message)?|saying|that says)[: ,]+)(.+))?",
        text,
        re.I,
    )
    if match:
        name = re.sub(r"(?:['’]s)? chat$", "", match[1].rstrip(" .?!"), flags=re.I)
        return name.strip(), (match[2] or "").strip()
    if recent and not re.match(r"send (?:it\b|now\b|to\b)", text, re.I):
        m = re.fullmatch(r"send(?: (?:a |the )?message)?[: ,]+(.+)", text, re.I)
        if m:
            return None, m[1]
    if prefixed or suffix:
        return "", "?"
    return None


def _key(text):
    return " ".join(text.split()).casefold()


def _allowed():
    return all(
        owner_lock.allowed(k) for k in ("desktop_click", "desktop_type", "open_website")
    )


class Page:
    def __init__(self, auto, dc, stop):
        self.auto, self.dc, self.stop = auto, dc, stop

    def stopped(self):
        return self.stop.moved()

    def tab(self):
        hwnd = self.dc._front()
        if hwnd not in self.dc._windows({"brave", "msedge", "chrome"}):
            return None
        win = self.auto.ControlFromHandle(hwnd)
        if "whatsapp" not in win.Name.lower():
            return None
        address = win.EditControl(RegexName="(?i).*address.*", searchDepth=12)
        if not address.Exists(0):
            return None
        url = address.GetValuePattern().Value
        parsed = urlsplit(url if "://" in url else "https://" + url)
        if parsed.scheme != "https" or parsed.hostname != "web.whatsapp.com":
            return None
        selected = win.TabItemControl(
            searchDepth=16,
            Compare=lambda c, _: (
                "whatsapp" in c.Name.lower() and c.GetSelectionItemPattern().IsSelected
            ),
        )
        if not selected.Exists(0):
            return None
        self.win = win
        return hwnd, selected.GetRuntimeId()

    def valid(self, tab):
        return not self.stopped() and self.tab() == tab and not self.stopped()

    def open(self):
        import webbrowser

        tab = self.tab()
        if tab or self.stopped():
            return tab
        switched = self.dc.switch_to_tab("whatsapp.com")
        if switched:
            self.stop.mark()
        if not switched and not self.stopped():
            webbrowser.open("https://web.whatsapp.com/")
        for _ in range(20):
            if self.stopped():
                return None
            if tab := self.tab():
                return tab
            time.sleep(0.25)
        return None

    def search_box(self):
        box = self.win.EditControl(
            searchDepth=30,
            Compare=lambda c, _: (
                c.Name.lower().startswith("search")
                and "address" not in c.Name.lower()
                and not c.IsPassword
                and not c.IsOffscreen
            ),
        )
        return box if box.Exists(2) else None

    def matches(self, name):
        grid = self.win.DataGridControl(searchDepth=28)
        if not grid.Exists(0):
            return []
        rows = grid.GetChildren()
        if len(rows) > 40:
            return []
        found = []
        for row in rows:
            if self.stopped() or row.AriaRole != "row":
                continue
            # Inspect the name cell, never match a contact by message preview.
            for cell, depth in self.auto.WalkControl(row, maxDepth=8):
                if depth > 1 and cell.AriaRole == "gridcell":
                    first = next(
                        (
                            c
                            for c, _ in self.auto.WalkControl(cell, maxDepth=4)
                            if c.ControlTypeName == "TextControl"
                        ),
                        None,
                    )
                    if first and _key(first.Name) == _key(name) and not row.IsOffscreen:
                        found.append(first)
                    break
        return found

    def select(self, tab, name, box):
        pattern = box.GetValuePattern()
        if not self.valid(tab):
            return "WhatsApp lost focus or control was stopped. Nothing sent."
        if not pattern or pattern.Value:
            return "Clear the WhatsApp search box first."
        box.SetFocus()
        time.sleep(0.25)
        if not box.HasKeyboardFocus or not self.valid(tab) or pattern.Value:
            return "I couldn't focus WhatsApp search."
        pattern.SetValue(name)
        try:
            time.sleep(0.8)
            previous = None
            for _ in range(5):
                if not self.valid(tab) or _key(pattern.Value) != _key(name):
                    return "The search changed. I stopped."
                rows = self.matches(name)
                if len(rows) > 1:
                    return "Multiple matches. Use a unique contact name."
                if rows:
                    row = rows[0]
                    if (
                        previous == row.GetRuntimeId()
                        and self.valid(tab)
                        and _key(row.Name) == _key(name)
                        and not row.IsOffscreen
                        and self.dc._user32.GetForegroundWindow() == tab[0]
                    ):
                        row.Click(simulateMove=False)
                        self.stop.mark()
                        time.sleep(0.45)
                        return ""
                    previous = row.GetRuntimeId()
                time.sleep(0.25)
            return "I couldn't find one exact chat. What's the saved contact name?"
        finally:
            if self.valid(tab) and pattern.Value == name:
                pattern.SetValue("")

    def chat(self, tab, name):
        if not self.valid(tab):
            return None
        box = self.search_box()
        if not box:
            return None
        edge = box.BoundingRectangle.right

        # Require an exact title in the conversation header, outside the sidebar.
        def header(c, _):
            if _key(c.Name) != _key(name):
                return False
            rect = c.BoundingRectangle
            return (
                not c.IsOffscreen
                and rect.left > edge
                and self.win.BoundingRectangle.top
                < rect.top
                < box.BoundingRectangle.bottom
            )

        title = self.win.TextControl(searchDepth=32, Compare=header)
        if not title.Exists(1):
            return None
        field = self.win.EditControl(
            RegexName="(?i)^(type a message|message)$", searchDepth=32
        )
        if (
            not field.Exists(1)
            or field.IsPassword
            or field.IsOffscreen
            or field.BoundingRectangle.left <= edge
        ):
            return None
        return (tab, title.GetRuntimeId(), field.GetRuntimeId()), field

    def send(self, draft):
        identity, name, message = draft["identity"], draft["contact"], draft["message"]
        tab = identity[0]

        def same_chat():
            found = self.chat(tab, name)
            return found[1] if found and found[0] == identity else None

        field = same_chat()
        if not field or field.GetValuePattern().Value:
            return "The chat changed or already has a draft. Nothing sent."
        if not self.valid(tab) or not self.dc.focus(tab[0]):
            return "WhatsApp lost focus. Nothing sent."
        field.SetFocus()
        time.sleep(0.25)
        if (
            not same_chat()
            or not field.HasKeyboardFocus
            or field.GetValuePattern().Value
            or self.stopped()
        ):
            return "I couldn't verify the empty message field. Nothing sent."
        field.GetValuePattern().SetValue(message)
        time.sleep(0.3)
        button = self.win.ButtonControl(Name="Send", searchDepth=32)
        if (
            not button.Exists(1)
            or button.IsOffscreen
            or button.BoundingRectangle.left < field.BoundingRectangle.right - 10
        ):
            return "I couldn't verify Send. Check the WhatsApp draft."
        current = same_chat()
        if (
            not current
            or current.GetValuePattern().Value != message
            or not _allowed()
            or not self.valid(tab)
            or self.dc._user32.GetForegroundWindow() != tab[0]
        ):
            return "The chat or draft changed. Nothing sent."
        # Invoke only the verified button once. Never retry an uncertain send.
        button.GetInvokePattern().Invoke()
        time.sleep(0.35)
        current = same_chat()
        if current and current.GetValuePattern().Value == "":
            return f"Submitted to {name} in WhatsApp. Delivery isn't confirmed."
        return "I couldn't verify submission. Check WhatsApp before retrying."


def _run(action):
    if not _allowed():
        return "WhatsApp control is unavailable."
    if not pilot_mode._RUN.acquire(timeout=1):
        return "Another task is still stopping. Try again in a moment."
    stop = None
    try:
        import uiautomation as auto

        from ultron.server import desktop_control

        stop = pilot_mode._Stop()
        stop.mark()
        with auto.UIAutomationInitializerInThread():
            return action(Page(auto, desktop_control, stop))
    except Exception:
        return "I couldn't verify WhatsApp Web. Check the chat before retrying."
    finally:
        if stop:
            stop.close()
        pilot_mode._RUN.release()


def prepare(conv, intent, drafts):
    name, message = intent
    context = _sessions.pop(conv, None)
    if name == "" and message == "cancel":
        return "Cancelled. Nothing sent."
    if name == "" and message:
        return "Which WhatsApp chat should I open?"
    if len(message) > 1000 or re.search(r"[\x00-\x1f]", message + (name or "")):
        return "Please use a short, single-line WhatsApp message."
    if name and (
        len(name) > 80
        or re.search(r"\b(?:and send|then|someone|him|her|them)\b", name, re.I)
    ):
        return "What's the exact saved contact name?"

    def action(page):
        nonlocal name
        if name is None:
            if not context or not context[1]:
                return "Which WhatsApp contact should receive that?"
            _, name, identity = context
            tab = identity[0]
            found = page.chat(tab, name)
            if not found or found[0] != identity:
                return "The WhatsApp chat changed. Please name the recipient again."
        else:
            tab = page.open()
            if not tab:
                return "I couldn't verify WhatsApp Web. Open it in Brave or Edge."
            box = page.search_box()
            if not box:
                return "Check that WhatsApp Web is linked and the chat list is visible."
            if not name:
                _sessions[conv] = (time.monotonic(), "", None)
                return "WhatsApp Web is open. Which chat?"
            error = page.select(tab, name, box)
            if error:
                return error
            found = page.chat(tab, name)
            if not found:
                return "I couldn't verify the chat header. Nothing sent."
            identity = found[0]
        if page.stopped():
            return "Stopped."
        _sessions[conv] = (time.monotonic(), name, identity)
        if not message:
            return f"Opened the WhatsApp chat with {name}."
        if found[1].GetValuePattern().Value:
            return "There's already a draft in that chat. I left it alone."
        preview = f"WhatsApp to {name}. “{message}” Say “yes, send it” or “cancel”."
        drafts[conv] = dict(
            kind="pc",
            action="whatsapp",
            contact=name,
            identity=identity,
            message=message,
            say=preview,
            ts=time.time(),
        )
        return preview

    return _run(action)


def request(conv, text):
    """Recognize commands and short follow-ups in the same conversation."""
    recent = _sessions.get(conv)
    if recent and re.fullmatch(r"(?:stop|cancel|never mind)[.! ]*", text, re.I):
        _sessions.pop(conv, None)
        return "", "cancel"
    active = recent and time.monotonic() - recent[0] < 90
    intent = parse(text, bool(active))
    if (
        active
        and not recent[1]
        and intent is None
        and not re.match(r"(open|launch|close|send|type|switch|start)\b", text, re.I)
        and re.fullmatch(r"[\w'’ -]{1,80}[.!]?", text)
    ):
        if text.lower().rstrip(".!") not in {"cancel", "stop", "never mind"}:
            return text.rstrip(".!"), ""
    if intent is None:
        _sessions.pop(conv, None)
    return intent


def confirm(draft, answer):
    if not re.fullmatch(r"(?:yes[, ]+)?send (?:it|now)[.! ]*", answer.strip(), re.I):
        return "Cancelled. Nothing sent."
    return _run(lambda page: page.send(draft))
