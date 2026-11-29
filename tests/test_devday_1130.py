"""DevDay(12/2) 전 오판 수정 — 태욱님 요청 (11/28).

1. 이름 규칙: 알레르기 재료·해산물·고기 이름이 메뉴명에 드러나는데 SAFE로 나오던 메뉴
2. '가능성' 규칙: 흔히 들어가는 재료(튀김옷, 카레 루, 마라 소스, 라면 스프 등)를 직원 확인 질문으로
3. 잘못된 연결: '마제소바' → 냉모밀(메밀 확정), '사리' → 고사리국
4. 등록 식당 재료 보완
"""
import pytest

from app.models.schemas import MenuLine
from app.services import analysis_service, groq_service, restaurant_service
from app.services.dietary_rules import DietProfile
from app.services.menu_knowledge import build_known_ingredients
from app.services.menuzen_knowledge import from_menu_name


def P(**row):
    return DietProfile.from_row(row)


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setattr(groq_service, "chat_json", lambda *a, **k: {"results": []})


def _level(name, **profile):
    return analysis_service.analyze([MenuLine(name=name)], None, P(**profile), skip_ai=True)[0]["risk"]["level"]


def _tags(name):
    """메뉴명 규칙 결과 → {태그: certainty} (같은 태그는 확정 우선)"""
    out = {}
    for i in from_menu_name(name, set()):
        for t in i["tags"]:
            if out.get(t) != "confirmed":
                out[t] = i["certainty"]
    return out


# ── 1. 확정 규칙 (규칙 하나당 테스트 하나) ─────────────────────

CONFIRM_CASES = [
    ("땅콩빵", "peanut"), ("호두과자", "walnut"), ("메밀전병", "buckwheat"), ("참깨드레싱 샐러드", "sesame"),
    ("토마토파스타", "tomato"),
    ("산소라숙회", "shellfish"), ("골뱅이무침", "shellfish"),
    ("한치물회", "squid"), ("꼴뚜기젓", "squid"),
    ("쭈꾸미볶음", "mollusk"), ("주꾸미볶음", "mollusk"),
    ("낙새볶음", "mollusk"), ("낙삼새", "mollusk"), ("낙곱새", "mollusk"),
    ("갈릭쉬림프", "shrimp"), ("게알밥", "crab"), ("크랩버거", "crab"),
    ("페퍼로니피자", "pork"), ("육회비빔밥", "beef"), ("소머리국밥", "beef"), ("양지쌀국수", "beef"),
    ("미트볼스파게티", "beef"),
]


@pytest.mark.parametrize("menu,tag", CONFIRM_CASES)
def test_name_confirms_tag(menu, tag):
    assert _tags(menu).get(tag) == "confirmed"


def test_miso_ramen_is_not_sora():
    assert "shellfish" not in _tags("미소라멘")


@pytest.mark.parametrize("menu", ["차조기", "차조기장아찌", "라조기"])
def test_jogi_exceptions_are_not_fish(menu):
    assert "fish" not in _tags(menu)


def test_jogi_is_still_fish():
    assert _tags("조기구이").get("fish") == "confirmed"


# ── 2. 해물·해산물 = 게·낙지류까지 ─────────────────────────────

@pytest.mark.parametrize("menu", ["해물파전", "해산물 모듬"])
def test_seafood_mix_includes_crab_and_mollusk(menu):
    tags = _tags(menu)
    assert tags.get("crab") == "possible" and tags.get("mollusk") == "possible"


@pytest.mark.parametrize("allergy", ["게"])
def test_seafood_mix_not_safe_for_crab(allergy):
    assert _level("해물파전", allergies=[allergy]) != "SAFE"


# ── 3. '가능성' 규칙 ──────────────────────────────────────────

POSSIBLE_CASES = [
    ("명란카츠", ["wheat", "egg"]), ("치즈피자", ["wheat", "milk", "pork", "beef", "shrimp"]), ("로제떡볶이", ["milk"]), ("미트볼스파게티", ["pork"]),
    ("소곱창", ["beef", "pork"]), ("수백당곱새", ["beef", "pork"]), ("낙곱새", ["beef", "pork"]),
    ("내장탕", ["beef", "pork"]), ("카레라이스", ["wheat", "milk"]), ("마라탕", ["peanut", "sesame", "soy"]),
    ("라면", ["wheat", "beef", "soy"]), ("떡만둣국", ["wheat", "pork", "beef", "egg"]),
    ("손만두국", ["wheat", "pork"]), ("순두부찌개", ["shellfish", "shrimp", "pork", "egg"]),
    ("젤리", ["animal_gelatin"]), ("약과", ["wheat", "honey", "sesame"]),
]


@pytest.mark.parametrize("menu,tags", POSSIBLE_CASES)
def test_name_marks_possible(menu, tags):
    got = _tags(menu)
    for t in tags:
        assert got.get(t) in ("possible", "confirmed"), (menu, t, got)


@pytest.mark.parametrize("menu,profile", [
    ("피자", {"religious_diet": "halal"}), ("콤비네이션피자", {"allergies": ["돼지고기"]}),
    ("피자", {"religious_diet": "hindu"}), ("콤비네이션피자", {"allergies": ["새우"]}),
    ("불고기피자", {"religious_diet": "hindu"}), ("로제떡볶이", {"allergies": ["우유"]}),
])
def test_pizza_and_rose_not_safe(menu, profile):
    # #21 리뷰: 토핑(페퍼로니·햄·불고기·새우), 로제 크림소스
    assert _level(menu, **profile) != "SAFE"


def test_moum_pork_menus_do_not_ask_crab():
    # '모듬'은 해물 모듬 말고도 '모둠국밥'·'모둠수육'(돼지)에 쓰여서 게·낙지류까지 넓히지 않는다
    tags = _tags("모둠국밥")
    assert "crab" not in tags and "mollusk" not in tags


def test_fish_offal_soup_is_not_meat():
    tags = _tags("생선내장탕")
    assert "beef" not in tags and "pork" not in tags


def test_possible_rule_gives_caution_not_warning():
    # 가능성은 직원 확인 질문 → CAUTION (WARNING으로 올리지 않는다)
    assert _level("카레라이스", allergies=["밀"]) == "CAUTION"
    assert _level("젤리", religious_diet="halal") == "CAUTION"
    assert _level("약과", vegetarian_type="vegan") == "CAUTION"


# ── 4. 잘못된 연결 ─────────────────────────────────────────────

def test_mazesoba_not_linked_to_buckwheat_noodles():
    assert build_known_ingredients("마제소바") is None
    assert build_known_ingredients("메밀소바") is not None  # 진짜 소바는 그대로


def test_sari_not_linked_to_gosari_soup():
    assert build_known_ingredients("사리") is None
    assert build_known_ingredients("고사리국") is not None


# ── 5. 등록 식당 데이터 ───────────────────────────────────────

def _restaurant_level(rid, menu, **profile):
    r = next(x for x in restaurant_service.load_restaurants() if x["id"] == rid)
    for res, m in zip(restaurant_service.judge_menus(r, P(**profile)), r["menus"]):
        if m["name"] == menu:
            return res["risk"]["level"]
    raise KeyError(menu)


@pytest.mark.parametrize("rid,menu,profile,expected", [
    ("hadan-dolgetang", "산소라숙회", {"allergies": ["조개"]}, {"WARNING"}),
    ("katsuan", "명란카츠", {"allergies": ["밀"]}, {"CAUTION", "WARNING"}),
    ("katsuan", "명란카츠", {"allergies": ["콩"]}, {"CAUTION", "WARNING"}),
    ("katsuan", "치즈카츠", {"allergies": ["달걀"]}, {"CAUTION", "WARNING"}),
    ("subaekdang", "수백당곱새", {"allergies": ["소고기"]}, {"CAUTION", "WARNING"}),
    ("subaekdang", "수백당곱", {"allergies": ["밀"]}, {"CAUTION", "WARNING"}),
    ("subaekdang", "수백당곱새세트", {"religious_diet": "hindu"}, {"CAUTION", "WARNING"}),
    ("hey-egg-noodle", "짜조", {"allergies": ["밀"]}, {"CAUTION", "WARNING"}),
    ("myeonsikdang-pknu", "핫슈프림치킨덮밥", {"allergies": ["우유"]}, {"CAUTION", "WARNING"}),
    ("myeonsikdang-pknu", "핫슈프림치킨덮밥", {"allergies": ["달걀"]}, {"CAUTION", "WARNING"}),
    ("myeonsikdang-pknu", "마제소바", {"allergies": ["메밀"]}, {"SAFE"}),
    ("myeonsikdang-pknu", "마제소바", {"religious_diet": "halal"}, {"WARNING"}),
    ("gaemijip-gwangalli", "사리", {"allergies": ["밀"]}, {"CAUTION", "WARNING"}),
    ("gaemijip-gwangalli", "수중전골", {"allergies": ["게"]}, {"CAUTION", "WARNING"}),
])
def test_registered_restaurant_menus(rid, menu, profile, expected):
    assert _restaurant_level(rid, menu, **profile) in expected
