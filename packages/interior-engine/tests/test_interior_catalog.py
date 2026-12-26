from typing import get_args

from immo_interior import Catalog, catalog, dump
from immo_interior.catalog import LICENSE, STYLES, Shape, Usage, materials_by_id


def test_size_and_completeness() -> None:
    c = catalog()
    assert len(c.items) >= 100 and len(c.lights) >= 10 and len(c.materials) >= 50
    everything = (*c.items, *c.lights)
    assert len({i.id for i in everything}) == len(everything)
    assert len({m.id for m in c.materials}) == len(c.materials)
    assert {i.shape for i in everything} == set(get_args(Shape))
    assert {u for i in everything for u in i.usages} == set(get_args(Usage))
    for i in everything:
        assert i.license == LICENSE and 0 < i.price.low < i.price.high
        assert set(i.styles) == set(STYLES)
        assert all("furniture" in materials_by_id()[m].surfaces for m in i.styles.values()), i.id
        for r in (i.width, i.depth, i.height):
            assert 0 < r.min <= r.default <= r.max <= 3600
    assert c.example_prices and "Beispiel" in c.price_note


def test_materials_are_plain_values() -> None:
    for m in catalog().materials:
        assert len(m.color) == 7 and m.rgb and 0 <= m.roughness <= 1 and 0 <= m.metalness <= 1
        assert m.license == LICENSE and m.surfaces
        assert set(m.model_dump()) == {
            "id", "name", "category", "color", "roughness", "metalness", "surfaces", "license"}


def test_json_round_trip() -> None:
    assert Catalog.model_validate_json(catalog().model_dump_json(by_alias=True)) == catalog()
    assert {"priceAsOf", "examplePrices", "items", "lights", "materials"} <= set(dump(catalog()))
