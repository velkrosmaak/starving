from app.categories import categorize, normalize_name


def test_normalize_name():
    assert normalize_name("  Brown   Bread  ") == "brown bread"


def test_categorize_dairy_and_bakery():
    assert categorize("Milk") == "Dairy & Eggs"
    assert categorize("Cheddar cheese") == "Dairy & Eggs"
    assert categorize("Croissants") == "Bakery"
    assert categorize("Sourdough bread") == "Bakery"


def test_categorize_produce():
    assert categorize("Potatoes") == "Produce"
    assert categorize("Bananas") == "Produce"


def test_categorize_fallback():
    assert categorize("Something unusual") == "Other"
