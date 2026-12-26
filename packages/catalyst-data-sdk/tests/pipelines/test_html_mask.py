"""Synthetic HTML: content preservation, policy failure and immutable lineage."""

import json

import pytest
from catalyst_data_sdk.pipelines.html import HtmlMask, mask_stages
from catalyst_data_sdk.pipelines.transformations import StageValue, TransformationPipeline

HTML = b"""<html><head><title>Release</title></head><body><nav>Menu garbage</nav>
<article><h1>Project correction</h1><p>Output fell, not rose.</p>
<table><tr><th>Debt</th><td>0.10</td></tr></table><footer>Footnote: estimate only</footer>
<a href="/original">Original filing</a><script>alert(1)</script></article>
<footer>Follow us</footer></body></html>"""


def run(mask=HtmlMask(min_text_characters=1), content=HTML):
    return TransformationPipeline("html", "1", mask_stages(mask)).run(StageValue(content, "text/html"))


def test_mask_keeps_evidence_and_removes_surroundings():
    stages = run()
    text = stages[-1].output.content.decode()
    assert "Output fell, not rose." in text
    assert "<td>0.10</td>" in text
    assert "Footnote: estimate only" in text
    assert 'href="/original"' in text
    assert all(word not in text for word in ["Menu garbage", "Follow us", "alert(1)"])
    report = json.loads(stages[0].output.content)
    assert report["selected_region"] == "article"
    assert report["removed_nodes"]["script"] == 1
    assert report["source_sha256"] == StageValue(HTML, "text/html").sha256
    assert stages[1].input_sha256 == (stages[0].output.sha256,)


def test_nested_matches_do_not_duplicate_content():
    result = run(content=b"<article>outer<article>inner</article></article>")
    assert result[-1].output.content.count(b"inner") == 1


def test_missing_region_is_explicit_and_configurable():
    content = b"<div>No article wrapper</div>"
    assert run(content=content)[-1].output.coverage == "degraded"
    with pytest.raises(ValueError, match="did not match"):
        run(HtmlMask(on_missing="error"), content)


def test_policy_changes_have_distinct_identity_and_short_results_warn():
    a = HtmlMask(keep=(".body",), exclude=(".menu",))
    b = a.model_copy(update={"exclude": (".menu", ".related")})
    assert mask_stages(a)[0].version != mask_stages(b)[0].version
    result = run(a, b'<div class="body">Text<div class="menu">noise</div></div>')
    report = json.loads(result[0].output.content)
    assert report["warnings"] == ["content_below_minimum"]
    assert "noise" not in result[-1].output.content.decode()


def test_invalid_selector_fails_at_configuration():
    with pytest.raises(Exception):
        HtmlMask(keep=("article[",))
