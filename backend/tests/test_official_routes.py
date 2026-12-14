from app.official_routes import (
    RouteSource,
    _destination_names,
    _map_destination,
    load_snapshot,
)


def test_sitemap_and_title_parsing() -> None:
    sitemap = """
    <urlset>
      <url><loc>https://example.com/destinations/tromso/</loc></url>
      <url><loc>https://example.com/destinations/london-stansted/</loc></url>
      <url><loc>https://example.com/about/</loc></url>
    </urlset>
    """
    source = RouteSource(
        "https://example.com/sitemap.xml",
        "https://example.com/destinations/",
    )
    assert _destination_names(source, sitemap) == [
        "tromso",
        "london stansted",
    ]

    page = """
    <p class="title">Belfast City to Amsterdam</p>
    <p class="title">Belfast City to Barcelona </p>
    """
    titles = RouteSource(
        "https://example.com/destinations",
        title_prefix="Belfast City to ",
    )
    assert _destination_names(titles, page) == ["Amsterdam", "Barcelona"]


def test_cell_lists_only_use_route_tables() -> None:
    page = """
    <ul><li>Navigation item</li></ul>
    <td><p>Airline</p><ul><li>London Heathrow</li><li>Palma (seasonal)</li></ul></td>
    """
    source = RouteSource(
        "https://example.com/routes",
        list_cell_pattern=r"<td[^>]*>.*?<ul[^>]*>(.*?)</ul>.*?</td>",
    )
    assert _destination_names(source, page) == ["London Heathrow", "Palma"]


def test_aliases_resolve_airports_with_ambiguous_city_names() -> None:
    assert _map_destination("london-stansted") == "STN"
    assert _map_destination("lanzarote") == "ACE"
    assert _map_destination("lapland") == "RVN"
    assert _map_destination("washington") == "IAD"


def test_bundled_official_snapshot_contains_current_route_supplements() -> None:
    origins = load_snapshot()["origins"]
    codes = {
        route["code"]
        for entry in origins.values()
        for route in entry["routes"]
    }
    for code in ("TOS", "LAS", "ACE", "RVN", "OMO", "LDE"):
        assert code in codes
