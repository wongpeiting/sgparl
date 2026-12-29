"""Review decisions must survive export, replay, name refresh and source drift."""
import pytest

from sgparl import cli, corrections, cos_phases, reparse
from sgparl.enrich import resolve_role_titles
from sgparl.parse import parse_debate


def test_preserve_named_chair_across_rebuild(tmp_path):
    day = "2019-03-07"
    data = [{"content": "<p>Mr Lim Biow Chuan: Assoc Prof Daniel Goh.</p>"
                        "<p>Assoc Prof Daniel Goh: Thank you.</p>"
                        "<p>Mr Lim Biow Chuan: My own question.</p>"}]
    s, events = parse_debate(day, data)
    enriched = resolve_role_titles(s)
    assert enriched.is_chairing.tolist() == [True, False, False]
    assert enriched.appointment_source.tolist() == ["reviewed", "", ""]
    assert events.correction_id.tolist() == ["chair-190307", "", ""]
    for schema in ("modern-full-v1", "modern-full-v2"):
        folder = tmp_path / schema
        frame = enriched if schema.endswith("2") else enriched.drop(columns=["correction_id"])
        cli.append_csv({"speeches": frame, "sittings": frame[["date"]].iloc[:1]},
                       folder, schema=schema)
        new = reparse.rebuild([folder / "speeches.csv"], tmp_path / (schema + ".csv"))
        assert new.correction_id.tolist() == events.correction_id.tolist()
        assert new.is_chairing.tolist() == [True, False, False]
    other, _ = parse_debate("2019-03-08", data)
    assert other.correction_id.eq("").all()


def test_credit_depends_on_date_label_and_body_and_reparse_checks_id(monkeypatch, tmp_path):
    body = "I will continue my reply."
    rule = ("2016-04-07", "Mr Low Thia Khiang", corrections.fingerprint(body))
    monkeypatch.setattr(corrections, "_rules", lambda: (
        {rule: ("low-yen-ling", "Low Yen Ling")}, {"low-yen-ling": "reply"}))
    topic = dict(content=f"<p>Mr Low Thia Khiang: {body}</p><p>Ms Tan: Done.</p>")
    s, e = parse_debate(rule[0], [{"content": ""}, topic])
    assert s.member_name.tolist() == e.member_name.tolist() == ["Low Yen Ling", "Tan"]
    assert s.member_name_original.iloc[0] == e.member_name_original.iloc[0] == rule[1]
    assert e.source_text.iloc[0].startswith(rule[1])
    src = tmp_path / "speeches.csv"
    s.to_csv(src, index=False)
    refreshed = reparse.reparse(src)
    assert refreshed.member_name.iloc[0] == "Low Yen Ling"
    assert refreshed.is_appointment.iloc[0]
    refreshed.loc[0, "text"] = "A different speech."
    refreshed.to_csv(src, index=False)
    with pytest.raises(ValueError, match="no longer matches"):
        reparse.reparse(src)
    changed, _ = parse_debate(rule[0], [{"content": topic["content"].replace("reply", "speech")}])
    assert changed.member_name.iloc[0] == "Low Thia Khiang"


def test_cos_phase_is_scoped_to_source_and_independent_of_speech_id(monkeypatch):
    day = "2026-03-04"
    topic = dict(title="Committee of Supply – Head T", content=(
        "<p>Mr Wong: More homes.</p><p>More housing grants.</p>"
        "<p>The Minister for Housing (Ms Tan): Thank you.</p>"))
    s, events = parse_debate(day, [topic])
    assert s.cos_phase.tolist() == ["unreviewed", "unreviewed"]
    digest, starts = cos_phases.signature(events.to_dict("records"))
    assert list(starts.values()) == ["1", "3"]
    key = day, "T", events.source_sha256.iloc[0]
    record = dict.fromkeys(cos_phases.PHASES, "")
    record.update(span_sha256=digest, cut="1", reply="3")
    monkeypatch.setattr(cos_phases, "index", lambda: {key: record})
    s, e = parse_debate(day, [dict(content="<p>Mr Foo: Hello.</p>"), topic])
    assert s.cos_phase.tolist() == ["", "cut", "reply"]
    assert e.cos_phase.tolist() == ["", "cut", "cut", "reply"]
    revised, _ = parse_debate(day, [dict(topic, content=topic["content"].replace("More", "New"))])
    assert revised.cos_phase.eq("unreviewed").all()
    record["span_sha256"] = "different"
    with pytest.raises(ValueError, match="boundaries"):
        parse_debate(day, [topic])


def test_checked_in_review_inventory():
    phases = cos_phases.index()
    assert len(phases) == 250
    counts = {k: sum(len(row[k].split()) for row in phases.values()) for k in cos_phases.PHASES}
    assert counts == dict(cut=5940, reply=2363, later=1489, procedure=86, withdrawal=1, false_start=1)
    assert len(corrections._rules()[0]) == 18


@pytest.mark.parametrize("review_first", [True, False])
def test_mixed_export_keeps_phase_and_rejects_loss(tmp_path, review_first):
    s, _ = parse_debate("2018-03-06", [dict(content="<p>Mr Lim: More homes.</p>")])
    old, new, dest = [tmp_path / name for name in ("old.csv", "new.csv", "all.csv")]
    s.drop(columns=["cos_phase", "correction_id"]).to_csv(old, index=False)
    s["cos_phase"] = "cut"
    s.to_csv(new, index=False)
    sources = [new, old] if review_first else [old, new]
    assert reparse.rebuild(sources, dest).cos_phase.tolist() == ["cut"]
    with pytest.raises(ValueError, match="reviewed COS phases"):
        reparse.rebuild([old], dest)
    s["cos_phase"] = "reply"
    s.to_csv(old, index=False)
    with pytest.raises(ValueError, match="Conflicting COS phases"):
        reparse.rebuild(sources, dest)


def test_strict_audit_rejects_new_sources_and_inconsistent_phases(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import audit_cos
    day, title = "2018-03-06", "Committee of Supply - Head U"
    s, e = parse_debate(day, [dict(title=title, content="<p>Mr Lim: More homes.</p>")])
    s[["date", "topic_id"]].assign(title=title).to_csv(tmp_path / "topics.csv", index=False)
    s.to_csv(tmp_path / "speeches.csv", index=False)
    e.to_csv(tmp_path / "events.csv", index=False)

    def check():
        return audit_cos.audit(tmp_path, 2016, 2026, require_reviewed=True)

    with pytest.raises(ValueError, match="Missing COS review"):
        check()
    key = day, "U", e.source_sha256.iloc[0]
    record = dict.fromkeys(cos_phases.PHASES, "")
    record.update(span_sha256=cos_phases.signature(e.to_dict("records"))[0], cut="1")
    monkeypatch.setattr(cos_phases, "index", lambda: {key: record})
    monkeypatch.setattr(audit_cos, "index", cos_phases.index)
    with pytest.raises(ValueError, match="phase mismatch"):
        check()
    e.assign(cos_phase="cut").to_csv(tmp_path / "events.csv", index=False)
    with pytest.raises(ValueError, match="cos_phase link"):
        check()
    s.assign(cos_phase="cut").to_csv(tmp_path / "speeches.csv", index=False)
    assert len(check()) == 1
