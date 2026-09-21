from newsroom.links import official_link


def test_official_link_reformats_date():
    assert official_link("2024-05-07") == (
        "https://sprs.parl.gov.sg/search/#/fullreport?sittingdate=07-05-2024"
    )


def test_official_link_rejects_bad_date():
    import pytest
    with pytest.raises(ValueError):
        official_link("07/05/2024")
