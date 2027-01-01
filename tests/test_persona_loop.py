from ultron.engine.openai_compat_engines import OmniRouteEngine

persona = OmniRouteEngine._persona


def test_looped_identity_sentence_is_said_once():
    line = "I'm Nemotron, I'm developed by the NVIDIA team."
    assert persona(f"{line} {line} {line}") == (
        "I'm Ultron, I'm created by my creator."
    )


def test_repeat_after_other_sentences_is_dropped():
    line = "I am Nemotron, developed by NVIDIA's team."
    out = persona(f"Hello sir. {line} The weather is sunny. {line}")
    assert out == (
        "Hello sir. I am Ultron, created by my creator. The weather is sunny."
    )
    assert "NVIDIA" not in out and "Nemotron" not in out


def test_short_repeats_and_normal_replies_are_untouched():
    assert persona("Done. Done.") == "Done. Done."
    normal = "The weather is sunny today.\nIt will rain tomorrow."
    assert persona(normal) == normal
