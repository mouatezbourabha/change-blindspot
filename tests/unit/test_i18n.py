"""French: nothing a user can read is left out."""

from __future__ import annotations

import re

import pytest

from change_blindspot import cli
from change_blindspot.i18n import localize, set_language, translate
from change_blindspot.i18n.fr import FRENCH
from change_blindspot.i18n.messages import PACKAGE, shown_messages

ENGLISH = re.compile(
    r"\b(the|of|is|are|was|were|with|without|that|which|would|not|no|files|calls|uses|used|"
    r"changed|unknown|missing|found|run|test reaches|and|error)\b"
)
PLACEHOLDER = re.compile(r"\{(\d+)(?::t)?\}")


@pytest.fixture
def french():
    set_language("fr")


def test_every_message_has_a_translation():
    missing = sorted({f"{file}: {text}" for file, text in shown_messages() if text not in FRENCH})
    assert missing == []


def test_every_refusal_of_the_typescript_simulator_has_a_translation():
    source = (PACKAGE / "parser/extractor/edits.cjs").read_text("utf-8")
    sentences = re.findall(r'Unsupported\(\s*"([^"]+)"', source)
    assert len(sentences) >= 8
    assert [s for s in sentences if s not in FRENCH] == []


def test_translations_keep_their_values():
    for english, french in FRENCH.items():
        count = english.count("{}")
        used = {int(n) for n in PLACEHOLDER.findall(french)}
        assert all(n < count for n in used), english
        assert used == set(range(count)) or english == "Warning: {}: {}", english


@pytest.mark.parametrize(
    ("english", "expected"),
    [
        ("Repository not found: C:/x", "Dépôt introuvable : C:/x"),
        (
            "No symbol or file matches 'a.b'. Did you mean c, d?",
            "Aucun symbole ni fichier ne correspond à 'a.b'. Voulais-tu dire c, d ?",
        ),
        ("required parameter b added", "paramètre b ajouté (obligatoire)"),
        ("parameter a: untyped -> int", "paramètre a : sans type -> int"),
        ("No test reaches 1 of 2 targets.", "Aucun test n'atteint 1 des 2 cibles."),
        (
            'test "adds tax" calls total (t.ts:1), which uses the type of Order (a.ts:2)',
            "le test « adds tax » appelle total (t.ts:1), qui utilise le type de Order (a.ts:2)",
        ),
        (
            "In the old version, f calls g (a.py:1)",
            "Dans l'ancienne version, f appelle g (a.py:1)",
        ),
        ("Something nobody translated.", "Something nobody translated."),
    ],
)
def test_sentences(french, english, expected):
    assert translate(english) == expected


def test_names_and_codes_are_not_touched(french):
    data = {"id": "optional", "name": "depth", "summary": "No test reaches it.", "n": [1, None]}
    assert localize(data) == {**data, "summary": "Aucun test ne l'atteint."}


@pytest.mark.parametrize(
    "command",
    [
        ["scan"],
        ["deps", "computeTax", "--direction", "both"],
        ["deps", "upper"],
        ["impact", "computeTax"],
        ["impact", "MemoryRepository.save"],
        ["simulate", "computeTax", "--signature", "(amount: string, rate: number)"],
        ["simulate", "calculateTotal", "--delete"],
        ["cycles"],
    ],
)
def test_commands_speak_french(sample, capsys, command):
    name, *rest = command
    assert cli.main(["--lang", "fr", name, sample.root, *rest]) == 0
    shown = capsys.readouterr().out
    for line in shown.splitlines():
        # Names of symbols and tests are code, and so are relations between them.
        text = re.sub(r"«.*?»|\S*[#/.]\S*.*|\([^)]*\)", "", line)
        assert not ENGLISH.search(text), line


def test_errors_speak_french(sample, capsys, tmp_path):
    assert cli.main(["--lang=fr", "scan", str(tmp_path / "rien")]) == 1
    assert "erreur : Dépôt introuvable" in capsys.readouterr().err
    assert cli.main(["--lang", "fr", "deps", sample.root, "save"]) == 1
    assert "correspond à 2 symboles" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["--lang", "fr", "simulate", sample.root, "x"])
    error = capsys.readouterr().err
    assert "utilisation : " in error
    assert "erreur : il faut l'une de ces options" in error


def test_help_in_french(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--lang", "fr", "--help"])
    shown = capsys.readouterr().out
    assert "trouve ce qu'un changement casserait" in shown
    assert "list the symbols" not in shown


def test_crashes_are_explained_in_both_languages(monkeypatch, capsys, sample, tmp_path):
    def crash(*_: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "_scan", crash)
    monkeypatch.setenv("BLINDSPOT_DATA", str(tmp_path / "data"))
    assert cli.main(["--lang", "fr", "scan", sample.root]) == 1
    error = capsys.readouterr().err
    assert "Erreur inattendue : RuntimeError: boom" in error
    assert "Traceback" not in error
    assert "RuntimeError: boom" in (tmp_path / "data" / "crash.log").read_text("utf-8")
    assert cli.main(["scan", sample.root]) == 1
    assert "This is a bug in Change Blindspot" in capsys.readouterr().err


def test_an_interruption_is_not_a_crash(monkeypatch, capsys, sample):
    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_scan", interrupt)
    assert cli.main(["--lang", "fr", "scan", sample.root]) == 130
    assert capsys.readouterr().err == "Interrompu.\n"


def test_the_language_of_the_system(monkeypatch):
    from change_blindspot.i18n import detect

    monkeypatch.delenv("BLINDSPOT_LANG")
    for name, expected in (("fr_FR", "fr"), ("French_France", "fr"), ("en_US", "en"), (None, "en")):
        monkeypatch.setattr("locale.getlocale", lambda name=name: (name, "UTF-8"))
        assert detect() == expected
