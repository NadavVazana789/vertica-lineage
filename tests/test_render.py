from vcl.render import render_params


def test_substitutes_present_keys_and_preserves_binds():
    text = "INSERT INTO {{ params.target }} SELECT a FROM {{params.src}} WHERE ts > :date"
    out, missing = render_params(text, {"target": "dw.a", "src": "src_x.raw"})
    assert out == "INSERT INTO dw.a SELECT a FROM src_x.raw WHERE ts > :date"
    assert missing == []


def test_repeated_key_and_whitespace_variants():
    out, missing = render_params("{{params.t}} {{ params.t }} {{  params.t  }}", {"t": "X"})
    assert out == "X X X"
    assert missing == []


def test_missing_key_left_in_place_and_reported_once():
    out, missing = render_params("{{params.a}} {{params.b}} {{params.b}}", {"a": "A"})
    assert out == "A {{params.b}} {{params.b}}"
    assert missing == ["b"]


def test_no_params_is_identity():
    text = "SELECT 1 FROM t WHERE d > :date"
    out, missing = render_params(text, {})
    assert out == text
    assert missing == []
