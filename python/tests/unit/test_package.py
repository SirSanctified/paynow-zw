import paynow_zw


def test_version_is_exposed() -> None:
    assert isinstance(paynow_zw.__version__, str)
