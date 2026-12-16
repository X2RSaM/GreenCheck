
from greencheck.claims import (
    contains_climate_keyword,
    split_into_sentences,
    keyword_baseline
)


# Test climate keyword detection
def test_contains_climate_keyword():

    assert contains_climate_keyword(
        "The company reduced its carbon emissions."
    ) is True

    assert contains_climate_keyword(
        "The company opened a new office."
    ) is False


# Test sentence splitting
def test_split_into_sentences():

    paragraph = "We reduced emissions. We use renewable energy."

    result = split_into_sentences(paragraph)

    assert len(result) == 2

    assert result[0] == "We reduced emissions."

    assert result[1] == "We use renewable energy."


# Test empty paragraph
def test_split_empty_paragraph():

    result = split_into_sentences("   ")

    assert result == []


# Test keyword baseline
def test_keyword_baseline():

    assert keyword_baseline(
        "The company aims to achieve net zero."
    ) is True

    assert keyword_baseline(
        "The company opened a new office."
    ) is False


# Test case-insensitive keyword detection
def test_keyword_baseline_case_insensitive():

    assert keyword_baseline(
        "Our company supports RENEWABLE ENERGY."
    ) is True
