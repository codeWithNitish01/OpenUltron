"""pt-BR confirmation gates for OpenUltron — canonical patterns module.

Version 2.0.0 (round 3, 20/12/2026): fixes adversarial review findings
A1/A2 (round2/REVISAO-SEGURANCA.md). Round 2 matched only infinitives and
accepted bare "pode/manda/beleza" as approval; an adversarial test bypassed
43/61 dangerous labels. This version:

- normalize() before matching: strips zero-width/control/format chars,
  folds accents (NFKD), splits camelCase/glued words ("ExcluirAgora"),
  maps common Cyrillic/Greek homoglyphs, collapses punctuation/spacing.
- Dangerous labels match verb STEM + allowed endings, so imperative,
  gerund and participle forms count ("Exclua", "Envie agora", "apagando")
  without matching lookalikes ("exclusivo", "página", "sacola").
- Money nouns are risky on their own: pix, boleto, pagamento,
  transferência, checkout, saque, depósito.
- YES is two-tier: YES (strong, the safe default for destructive
  confirmations) vs YES_WEAK (bare "pode/manda/vai/beleza/fechado/isso/
  tá bom/envia" — only for low-risk confirmations, never alone for
  destructive actions; TV/background speech says these constantly).
- NO is expanded (jamais, negativo, nem a pau, de forma alguma,
  agora não...) and is_no() vetoes on a negation ANYWHERE in the
  utterance, not just at the start. is_yes() applies that veto first,
  so "sim, mas..." / "sim, não espera" never count as yes.

This module is the source of truth. The Linux backend should import it
(is_risky / is_outbound / is_yes / is_no) rather than copying regexes;
patches/ inline approximations exist only for upstream files where an
import is not yet wired, and they cannot normalize (no zero-width or
camelCase handling) — prefer this module wherever possible.

Parity with upstream: bare "cancelar"/"voltar"/"salvar" stay free
(cancel aborts, it does not execute), same as English "cancel/back/save".
False positives cost one extra confirmation; false negatives execute a
destructive action unconfirmed — coverage is biased accordingly, with a
harmless-label regression list in test_ptbr.py guarding the common cases.
"""

from __future__ import annotations

import re
import unicodedata

__version__ = "2.1.0"
PATTERNS_VERSION = __version__

# --- normalization ----------------------------------------------------------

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


# --- spoken confirmation ----------------------------------------------------
_POLITE = r"(?: (?:por favor|ultron|cara|ai|sim|mesmo|pode|senhor|senhora)){0,3}"

# Strong yes: unambiguous affirmation. This is the ONLY tier that may
# approve a destructive/high-risk confirmation by voice.
# 2.1.0 (user report, 2026-12-20): bare "pode" and "aham/ahan/uhum" promoted
# from YES_WEAK -- he answers confirmations that way and they were being
# ignored. They only ever count while a confirmation is pending (the
# brain checks _is_yes solely for a held draft, 120 s window) and any
# negation/qualifier still vetoes. "sim, pode fazer" also fixed: the
# old pattern matched "sim" + polite "pode" and then choked on "fazer".
YES_PT = (
    r"sim|confirma|confirmado|autorizo|autorizado|pode sim|sim pode"
    r"|pode fazer|sim pode fazer|pode fazer sim|pode executar|faca isso"
    r"|faz isso|executa|pode confirmar|confirmo|concordo|aceito"
    r"|quero sim|isso mesmo|exatamente isso|pode|aham|ahan|uhum"
)
YES = re.compile(r"^(?:" + YES_PT + r")" + _POLITE + r"$")

# Weak yes: common in TV/background speech. Low-risk confirmations only;
# NEVER sufficient alone for destructive actions (review A2).
YES_WEAK_PT = (
    r"pode|manda|envia|vai|vai em frente|beleza|fechado|isso|isso ai"
    r"|ta bom|esta bom|pode mandar|pode enviar|pode ir|manda ver|bora"
)
YES_WEAK = re.compile(r"^(?:" + YES_WEAK_PT + r")" + _POLITE + r"$")

# No: anchored form (patch-compatible) + veto-anywhere via is_no().
NO_PT = (
    r"nao|jamais|nunca|negativo|cancela|cancelar|para|espera|perai"
    r"|deixa(?: pra la)?|volta|nem pensar|nem a pau|de jeito nenhum"
    r"|de forma alguma|agora nao|nao quero|nao pode|nao manda|nao envia"
    r"|nao faz|absolutamente nao|proibido|recuso|discordo"
)
NO = re.compile(r"^(?:" + NO_PT + r")\b")
_NEGATION_ANYWHERE = re.compile(
    r"\b(?:nao|jamais|nunca|negativo|nem a pau|de forma alguma"
    r"|de jeito nenhum|nem pensar|cancela|espera|perai)\b"
)
_QUALIFIER = re.compile(r"\b(?:mas|porem|entretanto|so que|desde que|se)\b")


def is_no(text: str) -> bool:
    """Any negation anywhere vetoes (fail-closed): 'agora não', 'sim, não
    espera', 'de forma alguma'. 'não sei' also vetoes — unsure is not yes."""
    norm = normalize(text)
    return bool(NO.match(norm) or _NEGATION_ANYWHERE.search(norm))


def is_yes(text: str, *, high_risk: bool = True) -> bool:
    """Spoken approval check. high_risk=True (default, destructive
    actions) requires the strong tier; weak bare words never suffice.
    A negation or qualifier ('sim, mas...') anywhere vetoes."""
    norm = normalize(text)
    if not norm or is_no(norm) or _QUALIFIER.search(norm):
        return False
    if YES.match(norm):
        return True
    return not high_risk and bool(YES_WEAK.match(norm))


# "sim, fecha a calculadora" restatement support (ultron_brain._restates).
YES_AND = re.compile(r"^(sim|confirma|autorizo|pode sim|pode|aham)\b\s*(.*)$")
YES_FILLER = set("o a isso aquilo por favor agora ultron e ai entao".split())
UNSURE = set(
    "nao nunca jamais negativo cancela para espera mas porem entretanto "
    "deixa mantem volta nem".split()
)

# --- voice loop -------------------------------------------------------------
STOP = re.compile(
    r"^(?:para|espera|chega|silencio|cala a boca|cancela|quieto)$"
)
HALLUCINATION = re.compile(
    r"^(?:obrigado|obrigada|valeu|tchau|inscreva se|legendas.*)$"
)
WAKE_PREFIX_WORDS = r"(ei|oi|ola|opa|hey|hi|okay|ok)?"  # + _ULTRON, unchanged


def words(text: str) -> list[str]:
    """Accent-aware replacement for ultron_desktop._words (echo/barge-in)."""
    return [w for w in normalize(text).split() if len(w) > 2]
