"""Gegenproben für licenses.py."""

from __future__ import annotations

import json

import licenses as lic

REGISTER = """| Artefakt | Lizenz | Status im Produkt | Beleg | Quelle |
|---|---|---|---|---|
| Paket_A 1.2 mit hilfe-b | MIT | erlaubt | P | x |
| copyleft | MPL-2.0 | Auflagen | P | x |
| boese | AGPL-3.0 | verboten ohne Lizenzkauf | P | x |
"""
KNOWN = lic.register(REGISTER)


def test_register_and_licenses() -> None:
    assert lic.problem("paket-a", {"MIT"}, KNOWN, True) is None
    assert lic.problem("hilfe-b", {"MIT"}, KNOWN, True) is None
    assert "kein Eintrag" in str(lic.problem("neu", {"MIT"}, KNOWN, True))
    assert lic.problem("neu", {"MIT"}, KNOWN, False) is None
    assert "GPL-3.0" in str(lic.problem("neu", {"MIT", "GPL-3.0"}, KNOWN, False))
    assert "nicht durch" in str(lic.problem("paket-a", {"LGPL-3.0-only"}, KNOWN, True))  # Lizenzwechsel
    assert lic.problem("copyleft", {"MPL-2.0"}, KNOWN, True) is None
    assert "verboten" in str(lic.problem("boese", {"MIT"}, KNOWN, False))
    assert "ohne erkennbare" in str(lic.problem("neu", set(), KNOWN, False))


def test_identifiers() -> None:
    assert lic.identifiers("(MIT OR GPL-2.0-only) AND Zlib") == {"MIT", "GPL-2.0-only", "Zlib"}
    assert lic.identifiers(None, "License :: OSI Approved :: GNU Affero General Public License v3 (AGPLv3)") == {"AGPLv3"}
    assert lic.identifiers(None, "irgendwas") == set()


def test_shipped_follows_the_lock() -> None:
    lock = lic.locked("a==1 \\\n    --hash=sha256:0\n    # via immo (pyproject.toml)\nB_c==2 \\\n    # via\n    #   a\n"
                      "    #   werkzeug\nd==3 \\\n    # via b-c\nwerkzeug==4\n    # via immo (pyproject.toml)\n")
    assert lock["b-c"] == ("2", {"a", "werkzeug"}) and lic.shipped(lock, {"a"}) == {"a", "b-c", "d"}


def test_npm() -> None:
    lock = json.dumps({"packages": {"": {}, "node_modules/x": {"license": "MIT"}, "node_modules/y": {},
                                    "node_modules/copyleft-linux-x64": {"license": "MPL-2.0"},
                                    "node_modules/x/node_modules/@z/q": {"license": "GPL-3.0"}}})
    assert [bool(p) for p in lic.npm_problems(KNOWN, lock)] == [False, True, False, True]
