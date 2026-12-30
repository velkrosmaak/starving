from __future__ import annotations

import re

# Ordered by display priority.
CATEGORY_ORDER = [
    "Produce",
    "Herbs & Spices",
    "Bakery",
    "Dairy & Eggs",
    "Meat & Fish",
    "Pantry",
    "Condiments & Sauces",
    "Frozen",
    "Drinks",
    "Household",
    "Other",
]

_CATEGORY_RANK = {name: i for i, name in enumerate(CATEGORY_ORDER)}

# Simple keyword rules. First match wins, so keep specific terms earlier.
_RULES: list[tuple[str, set[str]]] = [
    (
        "Herbs & Spices",
        {
            "basil", "parsley", "coriander", "cilantro", "dill", "mint", "chives", "chive",
            "thyme", "rosemary", "oregano", "sage", "tarragon", "bay leaf", "bay leaves", "lemongrass",
            "paprika", "cumin", "turmeric", "cinnamon", "nutmeg", "clove", "cloves",
            "cardamom", "saffron", "cayenne", "peppercorn", "peppercorns",
            "black pepper", "white pepper", "ground pepper",
            "chilli powder", "chili powder", "chilli flakes", "chili flakes",
            "allspice", "fenugreek", "sumac", "zaatar", "za'atar", "curry powder", "masala",
            "seasoning", "mixed herbs", "italian herbs", "five spice", "garam masala",
            "fennel seeds", "coriander seeds", "cumin seeds", "mustard seeds",
        },
    ),
    (
        "Condiments & Sauces",
        {
            "mustard", "ketchup", "mayo", "mayonnaise", "hot sauce", "sriracha", "tabasco",
            "soy sauce", "fish sauce", "oyster sauce", "hoisin", "worcestershire",
            "bbq sauce", "barbecue sauce", "chutney", "relish", "pickle", "pickles",
            "pesto", "hummus", "tahini", "salsa", "guacamole", "dip", "dips",
            "salad dressing", "ranch", "vinaigrette", "aioli", "gochujang", "miso",
            "harissa", "sweet chilli", "sweet chili", "tomato sauce", "passata",
            "sauce", "dressing", "marinade", "condiment",
        },
    ),
    (
        "Produce",
        {
            "potato", "potatoes", "onion", "onions", "garlic", "tomato", "tomatoes",
            "carrot", "carrots", "broccoli", "pepper", "peppers", "lettuce", "cucumber",
            "cucumbers", "apple", "apples", "banana", "bananas", "berries", "strawberry", "strawberries",
            "grapes", "lemon", "lemons", "lime", "limes", "avocado", "avocados", "salad", "spinach",
            "mushroom", "mushrooms", "ginger", "spring onion", "spring onions", "scallion", "scallions",
            "celery", "courgette", "courgettes", "zucchini", "aubergine", "aubergines", "eggplant",
            "cabbage", "cauliflower", "kale", "leek", "leeks", "asparagus", "beetroot", "radish",
            "orange", "oranges", "pear", "pears", "peach", "peaches", "plum", "plums",
            "blueberries", "raspberries", "blackberries", "watermelon", "melon", "pineapple",
            "mango", "cherry", "cherries", "sweet potato", "sweet potatoes", "green beans",
        },
    ),
    (
        "Bakery",
        {
            "bread", "roll", "rolls", "bun", "buns", "bagel", "bagels", "croissant",
            "croissants", "baguette", "wrap", "wraps", "pita", "tortilla", "tortillas", "cake",
            "muffin", "muffins", "sourdough", "crumpet", "crumpets", "naan", "flatbread",
        },
    ),
    (
        "Dairy & Eggs",
        {
            "milk", "cheese", "butter", "yoghurt", "yogurt", "cream", "egg", "eggs",
            "creme", "fraiche", "mozzarella", "cheddar", "parmesan", "feta", "halloumi",
        },
    ),
    (
        "Meat & Fish",
        {
            "chicken", "beef", "pork", "lamb", "bacon", "sausage", "sausages", "ham",
            "mince", "steak", "turkey", "fish", "salmon", "tuna", "prawns", "cod",
            "chorizo", "prosciutto", "salami", "anchovy", "anchovies", "sardines",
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
            "drink", "sparkling", "lemonade", "kombucha",
        },
    ),
    (
        "Household",
        {
            "toilet", "paper", "tissue", "tissues", "soap", "detergent", "washing",
            "cleaner", "bleach", "sponge", "sponges", "foil", "bin bags", "dishwasher",
            "cling film", "laundry", "toothpaste", "shampoo",
        },
    ),
    (
        "Pantry",
        {
            "rice", "pasta", "flour", "sugar", "salt", "oil", "vinegar",
            "cereal", "oats", "beans", "lentils", "tinned", "tin", "sauce", "stock",
            "honey", "jam", "peanut", "chocolate", "biscuits", "cookies", "crisps",
            "noodles", "coconut milk", "tomatoes chopped", "chickpeas", "baking powder",
            "yeast", "syrup", "maple",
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
