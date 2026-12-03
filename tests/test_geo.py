from app.services.geo import haversine_m, hospitals_link, maps_link, motion_state


def test_haversine_known_distance():
    # Dehradun clock tower to UPES Bidholi is about 12 km in a straight line
    d = haversine_m(30.3243, 78.0419, 30.4164, 77.9668)
    assert 10_000 < d < 15_000


def test_motion_state():
    assert motion_state(None) == "unknown"
    assert motion_state(0.1) == "still"
    assert motion_state(1.3) == "walking"
    assert motion_state(12) == "vehicle"


def test_links():
    assert maps_link(30.1, 78.2) == "https://www.google.com/maps?q=30.100000,78.200000"
    assert hospitals_link(30.1, 78.2) == "https://www.google.com/maps/search/hospitals/@30.100000,78.200000,14z"
