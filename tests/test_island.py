import pytest


def test_the_island_shows_the_answer_just_given():
    from ultron.island import short, view

    text, hint, wide = view("idle", None, "Merhaba, bugün hava çok güzel.")
    assert text.startswith("Merhaba") and wide and hint == ""
    assert view("hearing", None, "old answer") == ("", "", True)  # the wave, no words
    assert len(short("x" * 200)) == 44 and short("a  b\nc") == "a b c"


def test_idle_island_is_only_the_logo_and_shows_no_clock():
    from ultron.island import view

    assert view("idle", None) == ("", "", False)
    assert view("paused", None) == ("", "", False)  # mic off: a dim logo, no words
    for state in ("idle", "hearing", "thinking", "starting"):
        text, hint, _ = view(state, None)
        assert ":" not in text + hint  # no HH:MM


def test_the_island_grows_out_of_its_circle_and_back():
    from ultron.island import HEIGHT, Overlay

    class Fake(Overlay):  # no windows: only the width easing is tested
        def __init__(self):
            self.width, self.animating = float(HEIGHT), False

    o = Fake()
    steps = []
    while True:
        width, arrived = o._eased(420)
        steps.append(width)
        if arrived:
            break
    assert steps[0] > HEIGHT and steps[-1] == 420 and len(steps) > 2
    assert steps == sorted(steps)  # it only grows
    assert o._eased(HEIGHT)[0] < 420  # and shrinks back


def test_render_draws_each_state_and_the_input_bar():
    pytest.importorskip("PIL")  # not installed on CI
    from ultron import island

    for text, size, state in (
        ("", (island.HEIGHT, island.HEIGHT), "idle"),
        ("Listening", (230, island.HEIGHT), "hearing"),
        ("", island.INPUT, "hearing"),
    ):
        img = island.render(text, "", size, 1.0, state)
        assert img.width > size[0] and img.height > size[1]
    x, y, w, h = island.text_area(island.INPUT, 1.0)
    assert (
        x > island.INPUT[1] * 0.9 and w > 300 and h > 20
    )  # the logo stays at the left


def test_the_orb_moves_and_replaces_the_static_mark_when_loaded():
    pytest.importorskip("PIL")  # not installed on CI
    from PIL import Image

    from ultron import island

    assert island.orb_frame("idle", 7) is None  # not loaded: the static mark stands in
    a = Image.new("RGBA", (30, 30), (255, 0, 0, 255))
    b = Image.new("RGBA", (30, 30), (0, 255, 0, 255))
    island._orbs[("idle", 30)] = [a, b]
    try:
        assert island.orb_frame("idle", 30, now=0.0) is a
        assert island.orb_frame("idle", 30, now=0.14) is b  # idle loops: 0.14 s a frame
        body = island.render(
            "", "", (island.HEIGHT, island.HEIGHT), 1.0, "idle", True, False
        )
        plain = body.getpixel((10 + island.HEIGHT // 2, 10 + island.HEIGHT // 2))
        shown = island.with_orb(body, island.HEIGHT, 1.0, a)
        assert (
            shown.getpixel((10 + island.HEIGHT // 2, 10 + island.HEIGHT // 2)) != plain
        )
        assert shown is not body  # the cached body is never drawn on
    finally:
        island._orbs.pop(("idle", 30), None)


def test_talking_shows_an_equalizer_that_moves():
    pytest.importorskip("PIL")  # not installed on CI
    from ultron import island

    for state in ("hearing", "follow", "speaking"):
        assert island.view(state, {}, "x") == ("", "", True)  # no words while talking
    body = island.render(
        "", "", (island.WAVE_WIDTH, island.HEIGHT), 1.0, "speaking", True, False
    )
    a = island.with_wave(body, island.HEIGHT, 1.0, 0.0, "speaking")
    b = island.with_wave(body, island.HEIGHT, 1.0, 0.4, "speaking")
    assert a.tobytes() != body.tobytes()  # bars are drawn, on a copy
    assert a.tobytes() != b.tobytes()  # and they move
    calm = island.with_wave(body, island.HEIGHT, 1.0, 0.4, "hearing")
    assert calm.tobytes() != b.tobytes()  # listening is calmer than speaking


def test_the_bars_follow_the_sound(monkeypatch):
    pytest.importorskip("PIL")  # not installed on CI
    import numpy as np

    from ultron import island

    monkeypatch.setattr(island, "_spoken", None)
    monkeypatch.setattr(island, "_heard", (0.0, 0.0))
    quiet_then_loud = np.concatenate([np.full(1000, 0.05), np.full(1000, 0.5)])
    island.speaking(quiet_then_loud, 20000, now=100.0)  # 50 ms each
    assert island.loudness("speaking", 100.01) == pytest.approx(0.1)
    assert island.loudness("speaking", 100.06) == pytest.approx(1.0)
    assert island.loudness("speaking", 101.0) is None  # finished
    island.heard(np.full(800, 1638, dtype="int16"), now=200.0)  # half of a raised voice
    assert island.loudness("hearing", 200.1) == pytest.approx(0.5, abs=0.01)
    assert island.loudness("hearing", 201.0) is None
    body = island.render("", "", (island.WAVE_WIDTH, island.HEIGHT), 1.0, "hearing")
    silent = island.with_wave(body, island.HEIGHT, 1.0, 101.0, "hearing")
    island.heard(np.zeros(800, dtype="int16"), now=101.0)
    assert (
        island.with_wave(body, island.HEIGHT, 1.0, 101.0, "hearing").tobytes()
        != silent.tobytes()
    )
