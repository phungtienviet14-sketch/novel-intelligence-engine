from nie_core.services.projects import slugify


def test_vietnamese_title():
    assert slugify("Cổ Chân Nhân") == "co-chan-nhan"


def test_d_with_stroke():
    assert slugify("Đại Mộng Chủ") == "dai-mong-chu"


def test_punctuation_and_spaces_collapse():
    assert slugify("  Hello,   World!!  ") == "hello-world"


def test_pure_cjk_returns_empty_so_caller_can_fallback():
    assert slugify("蛊真人") == ""


def test_long_titles_are_truncated_without_trailing_dash():
    slug = slugify("a" * 59 + " bbbbbb")
    assert len(slug) <= 60
    assert not slug.endswith("-")
