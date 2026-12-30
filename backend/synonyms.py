"""Different wordings estimates use for the same part or work.

Only true synonyms belong here: a different size, shape or job must stay different.
"""
import re

# Applied in order, to text without spaces (and also to raw item names).
_RULES = [
    (r"천정", "천장"),
    (r"리모콘", "리모컨"),
    (r"(?<!덕트)(?:시스템|[yY])?(?:분지관|분기관)", "분지관"),
    (r"(?:실내기|드레인)?(?:유연|플렉시블|후렉시블|자바라)호스", "유연호스"),
    (r"플렉시블|플렉서블|호렉시블", "후렉시블"),
    (r"받침다이|거치대", "받침대"),
    (r"중장비임대", "중장비대여"),
    (r"드레인펌프", "배수펌프"),
    (r"바람막이|에어가이드|바람가이드", "풍향가이드"),
    (r"진공및냉매충전|냉매가스충전|가스충전", "냉매충전"),
    (r"드레인배관공사", "드레인공사"),
    (r"시설공임", "설치공임"),
    (r"(?:실내외?)?(?:통신|전원)및(?:실내)?(?:통신|전원)(?:공사)?", "전원통신공사"),
    (r"전원배선공사", "전원공사"),
    (r"디퓨져", "디퓨저"),
    (r"[yY]조인트|리프넷|REFNET|refnet", "분지관"),
    (r"(?<!냉매)동배관", "냉매배관"),
    (r"코어타공", "코아타공"),
    (r"배수호스", "드레인호스"),
    (r"자바라덕트|플렉시블덕트", "후렉시블"),
    (r"(?<=\d)(?:방향|[wW][aA][yY])", "웨이"),
]

def canonical(text):
    text = str(text)
    for pattern, word in _RULES:
        text = re.sub(pattern, word, text)
    return text

# Units are often written without "실내기", e.g. "냉난방(4웨이)" or "천정형냉난방".
_UNIT = r"실내기|실외기|에어컨|천[장정]형|(?:냉난방|냉방)\s*\("
_NOT_UNIT = r"공사|공임|받침|가이드|펌프|시설|배관|호스|리모컨|리모콘|분지관|분기관"

def is_unit(name):
    return bool(re.search(_UNIT, name)) and not re.search(_NOT_UNIT, name)
