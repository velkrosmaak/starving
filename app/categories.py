from __future__ import annotations

import re

# Ordered by display priority.
CATEGORY_ORDER = [
    "Produce",
    "Bakery",
    "Dairy & Eggs",
    "Meat & Fish",
    "Pantry",
    "Frozen",
    "Drinks",
    "Household",
    "Other",
]

_CATEGORY_RANK = {name: i for i, name in enumerate(CATEGORY_ORDER)}

# Simple keyword rules. First match wins, so keep specific terms earlier.
_RULES: list[tuple[str, set[str]]] = [
    (
        "Produce",
        {
            "potato", "potatoes", "onion", "onions", "garlic", "tomato", "tomatoes",
            "carrot", "carrots", "broccoli", "pepper", "peppers", "lettuce", "cucumber",
            "apple", "apples", "banana", "bananas", "berries", "strawberry", "strawberries",
            "grapes", "lemon", "lemons", "lime", "limes", "avocado", "salad", "spinach",
            "mushroom", "mushrooms", "ginger", "herbs", "parsley", "coriander",
        },
    ),
    (
        "Bakery",
        {
            "bread", "roll", "rolls", "bun", "buns", "bagel", "bagels", "croissant",
            "croissants", "baguette", "wrap", "wraps", "pita", "tortilla", "cake",
        },
    ),
    (
        "Dairy & Eggs",
        {
            "milk", "cheese", "butter", "yoghurt", "yogurt", "cream", "egg", "eggs",
            "creme", "fraiche", "mozzarella", "cheddar", "parmesan",
        },
    ),
    (
        "Meat & Fish",
        {
            "chicken", "beef", "pork", "lamb", "bacon", "sausage", "sausages", "ham",
            "mince", "steak", "turkey", "fish", "salmon", "tuna", "prawns", "cod",
        },
    ),
    (
        "Frozen",
        {
            "frozen", "ice cream", "icecream", "chips", "fries", "peas", "nuggets",
        },
    ),
    (
        "Drinks",
        {
            "water", "juice", "coffee", "tea", "cola", "soda", "beer", "wine",
            "drink", "sparkling",
        },
    ),
    (
        "Household",
        {
            "toilet", "paper", "tissue", "tissues", "soap", "detergent", "washing",
            "cleaner", "bleach", "sponge", "sponges", "foil", "bin bags", "dishwasher",
        },
    ),
    (
        "Pantry",
        {
            "rice", "pasta", "flour", "sugar", "salt", "peppercorns", "oil", "vinegar",
            "cereal", "oats", "beans", "lentils", "tinned", "tin", "sauce", "ketchup",
            "mayo", "mayonnaise", "spice", "spices", "stock", "honey", "jam", "peanut",
            "chocolate", "biscuits", "cookies", "crisps",
        },
    ),
]


def normalize_name(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"\s+", " ", name)
    return name


def categorize(name: str) -> str:
    n = normalize_name(name)
    # check multi-word terms by substring, single words by token membership
    tokens = set(re.findall(r"[a-z0-9']+", n))
    for category, keywords in _RULES:
        for kw in keywords:
            if " " in kw:
                if kw in n:
                    return category
            elif kw in tokens:
                return category
    return "Other"


def category_rank(category: str) -> int:
    return _CATEGORY_RANK.get(category, _CATEGORY_RANK["Other"])
