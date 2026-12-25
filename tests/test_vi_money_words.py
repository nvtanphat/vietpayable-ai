"""Unit tests for Vietnamese VND number-to-words conversion."""

from data_engine.vi_money_words import vnd_to_words


def test_vnd_to_words_zero_and_common_values() -> None:
    assert vnd_to_words(0) == "Không đồng chẵn"
    assert vnd_to_words("150000") == "Một trăm năm mươi nghìn đồng chẵn"
    assert vnd_to_words("1005000") == "Một triệu không trăm lẻ năm nghìn đồng chẵn"
    assert vnd_to_words("64400422") == "Sáu mươi tư triệu bốn trăm nghìn bốn trăm hai mươi hai đồng chẵn"
    assert vnd_to_words("21000") == "Hai mươi mốt nghìn đồng chẵn"
    assert vnd_to_words("15000") == "Mười lăm nghìn đồng chẵn"
