# Language packs

One small JSON file per language. The words that decide what Ultron does (yes, no,
remember, forget, remind) and the voice it speaks with live here, not in the code.

**A language is added only after a person who speaks it has checked every phrase.**
A wrong "yes" phrase could approve an action the user did not want. Say who checked
the pack in `checked_by`.

**Until then `checked_by` is empty, and the pack is safe to ship:** Ultron hears, answers
and speaks the language, but a yes, no, remember, forget or remind must be said in
English. The `send`, `delete` and `password` words are used either way, because a wrong
one there only makes Ultron ask once too often.

To check a language you speak: read its file, fix what sounds wrong, add `yes`,
`yes_and`, `no`, `remember`, `forget` and `remind` (see `hi.json`), put your GitHub name
in `checked_by`, and open a pull request.

Fields: `code`, `name`, `native_name`, `script` (a regex for the language's own letters, or empty),
`tts_voice`, `yes`, `yes_and`, `no`, `remember`, `forget`, `remind` (regular-expression
fragments joined with `|`), `latin_words` (words of the language written in Latin
letters, used to pick the voice), `send` and `delete` (buttons that need a yes first),
`search` (boxes where Enter is harmless), `password` (fields never typed into) and
`checked_by`.

Before comparing, Ultron joins each accent with its letter (Unicode NFC) and turns every
run of spaces into one, so write phrases that way.

## Ultron's own sentences and the window

A pack makes Ultron hear, answer and speak a language. To also *show* Ultron in it:

- `ui/<code>.json`: the sentences Ultron's code says ("I'm about to close Notepad…") and
  the names of its tools. Keep every `{value}`, in the same order as in English: button,
  app and file names must read exactly as they are on screen. Say "say yes" with a word
  from the pack's `yes`, and "cancel" with one from its `no`.
- `frontend/src/lib/translations/<code>.ts`: the texts of the window. Add it to
  `DICTIONARIES` in `frontend/src/lib/tr.ts`.

`tests/test_ui_language.py` and `frontend/src/lib/tr.test.ts` say what is missing. A text
without a translation shows in English.

## Order

English comes first, then the other packs in alphabetical order. Phrases never need to
be escaped for the `\b` boundaries around them.
