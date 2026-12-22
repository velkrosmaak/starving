from app.images import extract_tesco_product_url, parse_unwrangle_detail


def test_extract_tesco_product_url_from_search_html():
    html = '<a href="/groceries/en-GB/products/256092964?foo=bar">Tetley tea</a>'
    assert (
        extract_tesco_product_url(html)
        == "https://www.tesco.com/groceries/en-GB/products/256092964"
    )


def test_extract_tesco_product_url_from_escaped_json():
    html = r'{"url":"https:\u002F\u002Fwww.tesco.com\u002Fgroceries\u002Fen-GB\u002Fproducts\u002F123456789"}'
    assert (
        extract_tesco_product_url(html)
        == "https://www.tesco.com/groceries/en-GB/products/123456789"
    )


def test_parse_unwrangle_detail():
    data = {
        "success": True,
        "detail": {
            "name": "Tetley 80 Tea Bags 250G",
            "brand": "TETLEY",
            "url": "https://www.tesco.com/groceries/en-GB/products/256092964",
            "images": ["https://digitalcontent.api.tesco.com/v2/media/example.jpeg?h=225&w=225"],
            "price": 3,
            "currency": "GBP",
            "tpnb": "53441318",
            "description": ["Black Tea", "Find all your favourites"],
            "pack_size": [{"value": "250", "units": "G"}],
        },
    }

    result = parse_unwrangle_detail(data)

    assert result["product_brand"] == "TETLEY"
    assert result["product_price"] == 3.0
    assert result["product_currency"] == "GBP"
    assert result["product_pack_size"] == "250G"
    assert result["product_description"] == "Black Tea"
    assert result["image_url"].startswith("https://digitalcontent.api.tesco.com/")


def test_parse_unwrangle_detail_ignores_failure():
    assert parse_unwrangle_detail({"success": False}) == {}
