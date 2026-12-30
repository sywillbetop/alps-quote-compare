"""HVAC makers and the spellings found in quotes and listings.

quote-import.js keeps the same list for the screens; update both together.
"""
import re

MAKERS = {
    "삼성": r"삼성|SAMSUNG|무풍|\bAM\d{3}[A-Z0-9]{5,}",
    "LG": r"(?<![A-Z])LG(?![A-Z])|엘지|휘센",
    "캐리어": r"캐리어|CARRIER|오텍",
    "위니아": r"위니아|WINIA",
    "센추리": r"센추리|CENTURY",
    "귀뚜라미": r"귀뚜라미",
    "다이킨": r"다이킨|DAIKIN",
    "미쓰비시": r"미쓰비시|MITSUBISHI",
    "파나소닉": r"파나소닉|PANASONIC",
    "하이어": r"하이어|HAIER",
    "경동": r"경동|나비엔",
    "힘펠": r"힘펠",
    "하츠": r"하츠",
    "린나이": r"린나이",
}

def makers_in(text):
    return {brand for brand, pattern in MAKERS.items() if re.search(pattern, str(text), re.I)}
