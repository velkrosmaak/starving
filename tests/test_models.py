from app.models import ListItem, User


def test_datetime_defaults_are_timezone_aware():
    user = User(email="test@example.com")
    item = ListItem(name="Milk", name_norm="milk")

    for value in (user.created_at, item.created_at, item.updated_at):
        assert value.tzinfo is not None
        assert value.utcoffset() is not None
