"""Offline checks of the register's evidence and renumbering safeguards."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_cos_register import (
    build, check_review, rekey, relink, replay, rows, write,
)


def event(n, sid, speaker="Member", text="Some words."):
    return dict(date="2024-03-01", topic_id="topic", event_order=str(n),
                speech_id=sid, kind="speech", source_sha256="a" * 64,
                member_name_original=speaker, text=text,
                source_text=f"{speaker}: {text}", attribution="printed")


def reviewed(n, sid):
    return dict(event(n, sid), roster_phase="cut", person_id="p", credited_name="Member")


def test_speech_numbers_can_change_without_losing_evidence(tmp_path):
    modern, review, stage = [tmp_path / d for d in ("modern", "review", "stage")]
    for d in modern, review, stage:
        d.mkdir()
    title = "Committee of Supply − Head U"
    write(modern / "topics.csv", [dict(date="2024-03-01", topic_id="topic", title=title)])
    write(review / "annual_transcript.csv", [reviewed(1, "old"), reviewed(2, "old")])
    for name in ("control", "supplementary"):
        (review / f"{name}_transcript.csv").write_text("topic_id\n")
    current = [dict(event(i, "new"), cos_phase="cut") for i in (1, 2)]
    write(modern / "events.csv", current)
    tables = dict(
        sections=[dict(topic_id="topic", title=title, source_sha256="a" * 64)],
        speech_roles=[dict(speech_id="old", topic_id="topic", phase="cut",
                           person_id="p", canonical_name="Member", event="1")],
        cut_passages=[dict(speech_id="old", person_id="p", end_event="2",
                           text="Some words.\n\nSome words.")],
        member_head_year=[dict(cut_speech_ids="old")],
        earlier_corrections=[], reviewed_attributions=[])
    rekey(tables, replay(modern, review, stage, tables))
    assert tables["speech_roles"][0]["speech_id"] == "new"
    assert tables["member_head_year"][0]["cut_speech_ids"] == "new"
    assert tables["cut_passages"][0]["speech_id"] == "new"
    assert tables["speech_roles"][0]["words"] == 4
    records = list(rows(stage / "annual_transcript.csv"))
    assert [r["credited_name"] for r in records] == ["Member"] * 2
    assert [r["cos_phase"] for r in records] == ["cut"] * 2


def test_skipped_procedure_annotation_is_not_silent(tmp_path):
    modern, review, stage = [tmp_path / d for d in ("modern", "review", "stage")]
    for d in modern, review, stage:
        d.mkdir()
    title = "Committee of Supply – Head K"
    write(modern / "topics.csv", [dict(date="2024-03-01", topic_id="topic", title=title)])
    write(review / "annual_transcript.csv", [dict(reviewed(1, "old"), roster_phase="procedure")])
    for name in ("control", "supplementary"):
        (review / f"{name}_transcript.csv").write_text("topic_id\n")
    write(modern / "events.csv", [dict(event(1, "new"), cos_phase="")])
    tables = dict(
        sections=[dict(topic_id="topic", title=title, source_sha256="a" * 64)],
        speech_roles=[dict(speech_id="old", topic_id="topic", phase="procedure",
                           person_id="p", canonical_name="Member", event="1")],
        cut_passages=[], earlier_corrections=[], reviewed_attributions=[])
    with pytest.raises(ValueError, match="lost reviewed phase"):
        replay(modern, review, stage, tables)


@pytest.mark.parametrize(("field", "value"), [
    ("event_order", "9"), ("source_sha256", "changed-hash"),
    ("source_text", "Different source"), ("topic_id", "other-topic"),
    ("member_name_original", "Different MP"), ("text", "Different text"),
    ("speech_id", ""), ("kind", "chair"),
])
def test_drift_requires_review(field, value):
    new = event(1, "new")
    new[field] = value
    with pytest.raises(ValueError, match="Review required"):
        relink(reviewed(1, "old"), new, {}, {})


@pytest.mark.parametrize(("topic", "start", "end", "label"), [
    ("2021-03-05-T-009", 74, 80, "Lim Wee Kiak (Sembawang)"),
    ("2022-03-07-T-012", 150, 151, "Shawn Huang Wei Zhong (Jurong)"),
])
def test_bare_label_persists_for_entire_reviewed_speech(topic, start, end, label):
    fwd, rev = {}, {}
    for i in range(start, end + 1):
        source = (label + ": " if i == start else "") + "Some words."
        old = dict(reviewed(i, "old"), topic_id=topic, date=topic[:10],
                   source_text=source, text=source)
        new = dict(old, speech_id="new", member_name_original=label,
                   member_name=label.partition(" (")[0], text="Some words.")
        relink(old, new, fwd, rev)
        with pytest.raises(ValueError, match="changed source speaker"):
            relink(old, dict(new, member_name_original="Other speaker"), fwd, rev)
        with pytest.raises(ValueError, match="changed passage"):
            relink(old, dict(new, text="Changed text."), fwd, rev)
        with pytest.raises(ValueError, match="changed source"):
            relink(old, dict(new, source_text="Changed source."), fwd, rev)


@pytest.mark.parametrize(("previous", "current"), [("a", "y"), ("b", "x")])
def test_splits_and_merges_need_new_judgement(previous, current):
    fwd, rev = {}, {}
    relink(reviewed(1, "a"), event(1, "x"), fwd, rev)
    with pytest.raises(ValueError, match="speech"):
        relink(reviewed(2, previous), event(2, current), fwd, rev)


def test_audit_foreign_keys_and_empty_calls():
    tables = dict(members=[dict(cut_speech_ids="a | b"), dict(cut_speech_ids="")],
                  opening=[dict(speech_id="b"), dict(speech_id="")])
    rekey(tables, {"a": "b", "b": "c"})
    assert tables["members"] == [dict(cut_speech_ids="b | c"), dict(cut_speech_ids="")]
    assert tables["opening"] == [dict(speech_id="c"), dict(speech_id="")]


def test_does_not_overwrite_an_existing_register(tmp_path):
    with pytest.raises(FileExistsError):
        build(tmp_path, tmp_path, tmp_path)


def test_missing_review_checksum_blocks_reuse(tmp_path):
    (tmp_path / "SHA256SUMS").write_text("")
    with pytest.raises(ValueError, match="checksum mismatch"):
        check_review(tmp_path)
