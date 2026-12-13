"""Vietnamese prompts for the writing pipeline.

Every user prompt carries a ``[[TASK:name]]`` marker (used by the mock client and for triage).
Prompts that share the long context (bible, canon) put it FIRST and the marker after it, so two
calls about the same chapter share a long prefix and the provider can bill it as a cache hit.
Prose given back to the model sits between TEXT_OPEN and TEXT_CLOSE.

Every prompt takes a genre profile (:mod:`nie_core.writing.genres`); the default is tiên hiệp.
"""

from __future__ import annotations

import json
from typing import Any

from nie_core.writing.genres import GENERAL_CLICHES, Genre, get_genre

_SHARED_STYLE = (
    'Tiếng Việt tự nhiên như người Việt viết, KHÔNG giọng dịch từ tiếng Trung. Tránh "đối với ... '
    'mà nói", "một cách ...", lạm dụng "không khỏi", "khóe miệng nhếch lên", "ánh mắt lóe lên".',
    "Cho thấy bằng hành động, giác quan, chi tiết cụ thể; hạn chế giải thích cảm xúc trực tiếp.",
    "Câu dài ngắn đan xen; mỗi nhân vật nói một giọng riêng; không mở đầu hay kết chương theo "
    "khuôn mẫu.",
    "Mỗi cảnh phải thay đổi ít nhất một thứ: thông tin, quan hệ, nguy hiểm, mục tiêu, tài nguyên.",
    "Không tóm tắt thay cho cảnh; không lặp lại ý đã nói.",
    "Chỉ trả về nội dung được yêu cầu, không lời dẫn, không ghi chú, không tiêu đề.",
)


def style_for(genre: Genre | None = None) -> str:
    g = genre or get_genre(None)
    rules = [*_SHARED_STYLE[:-1], *g.style, _SHARED_STYLE[-1]]
    return f"Bạn là {g.writer} viết tiếng Việt. Yêu cầu văn:\n" + "\n".join(f"- {r}" for r in rules)


STYLE = style_for()
# Kept for callers that only need the general list; a chapter is checked against its genre's.
CLICHES = list(GENERAL_CLICHES)

SO_FAR_CHARS = 6000  # enough to see what the earlier scenes already revealed
TEXT_OPEN = "<<<VĂN BẢN>>>"
TEXT_CLOSE = "<<<HẾT>>>"
RANK_LINE = "CẤP_BẬC:"

# What the judge scores, 1-10 each. A score of 3 or less on a blocking criterion holds the chapter.
CRITERIA: dict[str, str] = {
    "bam_dan_y": "bám kế hoạch chương và dàn ý",
    "luat_the_gioi": "đúng luật thế giới, hệ thống sức mạnh",
    "giong_va_ngoi_ke": "giọng văn tự nhiên, ngôi kể nhất quán",
    "trang_thai_nhan_vat": "trạng thái nhân vật (sống chết, cấp bậc, vị trí) nhất quán",
    "moc_cuoi": "kết chương có móc kéo đọc tiếp",
    "suc_hut": "sức hút, nhịp truyện",
}

_BRIEF_LABELS = {
    "idea": "Ý tưởng gốc",
    "protagonist": "Nhân vật chính",
    "tone": "Tông giọng",
    "wants": "Điều muốn có",
    "avoids": "Điều muốn tránh",
}


def brief_text(brief: dict[str, Any], genre: Genre | None = None) -> str:
    g = genre or get_genre(None)
    lines = [f"- {label}: {brief[key]}" for key, label in _BRIEF_LABELS.items() if brief.get(key)]
    head = f"Thể loại: {g.name}\nNgôn ngữ: tiếng Việt\n"
    if brief.get("target_chapters"):
        head += f"Độ dài dự kiến: khoảng {brief['target_chapters']} chương\n"
    return head + ("\n".join(lines) if lines else "(Không có yêu cầu cụ thể; hãy tự quyết định.)")


def _build(
    task: str, body: str, *, style: bool = True, context: str = "", genre: Genre | None = None
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    if style:
        messages.append({"role": "system", "content": style_for(genre)})
    head = f"{context}\n\n" if context else ""
    messages.append({"role": "user", "content": f"{head}[[TASK:{task}]]\n{body}"})
    return messages


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


def premises_messages(brief: str, genre: Genre | None = None) -> list[dict[str, str]]:
    g = genre or get_genre(None)
    return _build(
        "premises",
        f"BRIEF:\n{brief}\n\nĐề xuất 3 premise {g.name} khác nhau rõ rệt, tránh mô-típ sáo mòn "
        f"({g.premise}). "
        'JSON: {"premises":[{"logline":"","nhan_vat_chinh":"","khao_khat":"","khuyet_diem":"",'
        '"hook":"","diem_moi":""}]}',
        genre=g,
    )


def pick_messages(premises: list[dict[str, Any]]) -> list[dict[str, str]]:
    return _build(
        "pick_premise",
        "Bạn là biên tập viên khó tính. Chọn premise có sức hút và độ mới cao nhất, có thể kéo dài "
        'hàng trăm chương. JSON: {"pick":0,"reason":""} (pick là chỉ số bắt đầu từ 0).\n\n'
        + _dump(premises),
        style=False,
    )


def bible_messages(
    brief: str, premise: dict[str, Any], *, compact: bool = False, genre: Genre | None = None
) -> list[dict[str, str]]:
    # A bible that runs past the token ceiling is cut off and thrown away, so the length is asked for
    # in the prompt. ``compact`` is the second try after a cut-off.
    g = genre or get_genre(None)
    length = (
        "Viết NGẮN GỌN: tối đa khoảng 900 từ, mỗi mục vài câu, không giải thích thêm. "
        if compact
        else "Giữ toàn bộ dưới khoảng 1800 từ. "
    )
    ladder = " | ".join(g.ranks)
    return _build(
        "bible",
        f"BRIEF:\n{brief}\n\nPREMISE ĐÃ CHỌN:\n{_dump(premise)}\n\n{length}"
        "Viết bible truyện bằng markdown với các mục: Premise và câu hỏi lớn; Nhân vật chính "
        "(khao khát, khuyết điểm, nỗi sợ, giọng nói); Phản diện/đối trọng (có lý do hợp lý); "
        f"Nhân vật phụ chủ chốt; {g.world}; "
        "Thế giới và thế lực; Xương sống 5 giai đoạn (mỗi giai đoạn: mục tiêu, nguy cơ, bước "
        "ngoặt, thay đổi không thể đảo ngược); Chủ đề; Giọng văn. "
        f"Ở cuối bible thêm đúng một dòng liệt kê các {g.rank_word} từ thấp đến cao, dạng: "
        f"{RANK_LINE} {ladder} (có thể đổi tên cho hợp truyện, giữ dấu | ngăn cách).",
        genre=g,
    )


def outline_messages(
    bible: str, target_chapters: int, genre: Genre | None = None
) -> list[dict[str, str]]:
    """Volumes and arcs for the whole story, so a long run knows where it is going."""
    g = genre or get_genre(None)
    volumes = max(1, min(12, round(target_chapters / 60)))
    return _build(
        "outline",
        f"Lập dàn ý tổng cho truyện {g.name} khoảng {target_chapters} chương, chia {volumes} tập; "
        "mỗi tập 2-5 arc; mỗi arc có số chương, mục tiêu, cao trào và thay đổi không thể đảo "
        "ngược. Bám Xương sống 5 giai đoạn trong bible (ghi giai đoạn của mỗi tập). Tổng số chương "
        "các arc bằng độ dài dự kiến. "
        'JSON: {"volumes":[{"title":"","stage":1,"goal":"","arcs":[{"title":"","chapters":20,'
        '"goal":"","climax":"","change":""}]}]}',
        style=False,
        context=f"BIBLE:\n{bible}",
    )


def _canon_block(canon: Any) -> str:
    history = getattr(canon, "history", None) or []
    summaries = "\n".join(f"- Ch{n}: {s}" for n, s in canon.summaries) or "(chưa có)"
    facts = "\n- ".join(canon.facts) if canon.facts else "(chưa có)"
    threads = ", ".join(canon.threads) or "(chưa có)"
    earlier = (
        "TÓM TẮT CÁC GIAI ĐOẠN TRƯỚC:\n" + "\n".join(f"- {h}" for h in history) + "\n\n"
        if history
        else ""
    )
    return (
        f"{earlier}TÓM TẮT CÁC CHƯƠNG TRƯỚC:\n{summaries}\n\n"
        f"SỰ THẬT ĐÃ CHỐT (không được mâu thuẫn):\n- {facts}\n\n"
        f"TUYẾN ĐANG MỞ: {threads}"
    )


def _shared(bible: str, canon: Any) -> str:
    """The long context several calls about one chapter share, in one fixed order."""
    return f"BIBLE:\n{bible}\n\n{_canon_block(canon)}"


def directions_messages(bible: str, canon: Any, first: int) -> list[dict[str, str]]:
    """Ways the story could go from here, for the owner to pick one."""
    ending = f"ĐOẠN CUỐI CHƯƠNG TRƯỚC:\n{canon.tail}\n\n" if canon.tail else ""
    return _build(
        "directions",
        f"{ending}"
        f"Đề xuất 3 hướng đi KHÁC NHAU THẬT SỰ cho truyện kể từ chương {first}. Mỗi hướng: tên "
        "ngắn, tóm tắt 2-4 câu, và điều được mất nếu chọn nó. "
        'JSON: {"directions":[{"title":"","summary":"","stakes":""}]}',
        style=False,
        context=_shared(bible, canon),
    )


def plan_messages(
    bible: str,
    canon: Any,
    first: int,
    count: int,
    *,
    genre: Genre | None = None,
    position: str = "",
    due: list[str] | None = None,
) -> list[dict[str, str]]:
    g = genre or get_genre(None)
    if first <= 3:
        opening = f"Chương đầu phải hút người đọc ngay từ những dòng đầu. {g.opening} "
    else:
        opening = (
            "Nối tiếp tự nhiên những gì đã xảy ra, đẩy xương sống tiến lên, có bước ngoặt mới, "
            "không lặp kiểu cảnh của các chương trước. "
        )
    ending = f"ĐOẠN CUỐI CHƯƠNG TRƯỚC:\n{canon.tail}\n\n" if canon.tail else ""
    where = f"VỊ TRÍ TRONG DÀN Ý:\n{position}\n\n" if position else ""
    owed = (
        "TUYẾN ĐÃ ĐẾN HẠN, cần giải quyết hoặc đẩy tiến rõ rệt trong đợt này:\n"
        + "\n".join(f"- {t}" for t in due)
        + "\n\n"
        if due
        else ""
    )
    hooks = "; ".join(g.hooks)
    return _build(
        "plan",
        f"{ending}{where}{owed}"
        f"Lập kế hoạch {count} chương, bắt đầu từ chương {first}. {opening}"
        "Mỗi chương có 3-4 cảnh; mỗi cảnh có mục tiêu, xung đột, bước ngoặt. "
        f"{g.payoff} Móc cuối chương nên thuộc kiểu: {hooks}. "
        'JSON: {"chapters":[{"n":1,"title":"","purpose":"","scenes":[{"goal":"","conflict":"",'
        '"turn":""}],"ending_hook":"","state_change":""}]}',
        context=_shared(bible, canon),
        genre=g,
    )


def scene_messages(
    bible: str,
    canon: Any,
    chapter: dict[str, Any],
    idx: int,
    so_far: str,
    genre: Genre | None = None,
) -> list[dict[str, str]]:
    scene = chapter["scenes"][idx]
    last = idx == len(chapter["scenes"]) - 1
    local = (
        f"ĐOẠN CUỐI CHƯƠNG TRƯỚC:\n{canon.tail or '(đây là chương đầu)'}\n\n"
        f"CÁC CẢNH ĐÃ VIẾT TRONG CHƯƠNG NÀY (đoạn cuối):\n{so_far[-SO_FAR_CHARS:] or '(chưa có)'}"
    )
    task = (
        f"Chương {chapter['number']} - {chapter['title']} (mục đích: {chapter['purpose']}).\n"
        f"Viết CẢNH {idx + 1}/{len(chapter['scenes'])}: mục tiêu: {scene['goal']}; "
        f"xung đột: {scene['conflict']}; bước ngoặt: {scene['turn']}.\n"
        + (f"Kết chương cần gài móc: {chapter['ending_hook']}\n" if last else "")
        + f"Dài khoảng {canon.scene_length} từ, không viết dài hơn. Không giải thích lại điều "
        "các cảnh trước đã nói. Chỉ trả về văn bản truyện."
    )
    return _build("scene", local + "\n\n" + task, context=_shared(bible, canon), genre=genre)


def pair_messages(
    facts: list[str], first: str, second: str, genre: Genre | None = None
) -> list[dict[str, str]]:
    g = genre or get_genre(None)
    return _build(
        "pair",
        f"So sánh hai bản cảnh truyện {g.name} dưới đây. Tiêu chí: sức hút, tiếng Việt tự nhiên "
        "(không giọng dịch), không sáo mòn, không mâu thuẫn sự thật đã chốt, cảnh có thay đổi thật. "
        'JSON: {"winner":"1","reason":""} với winner là "1" hoặc "2".\n\n'
        f"SỰ THẬT ĐÃ CHỐT: {_dump(facts)}\n\n=== BẢN 1 ===\n{first}\n\n=== BẢN 2 ===\n{second}",
        style=False,
    )


def edit_messages(text: str, genre: Genre | None = None) -> list[dict[str, str]]:
    return _build(
        "edit",
        "Biên tập lại đoạn truyện giữa hai dấu phân cách: sửa câu gượng, giọng dịch, cliché, từ "
        "lặp; giữ nguyên sự kiện và giọng điệu; không thêm sự kiện mới. Chỉ trả về văn bản đã sửa, "
        f"không kèm dấu phân cách.\n\n{TEXT_OPEN}\n{text}\n{TEXT_CLOSE}",
        genre=genre,
    )


def check_messages(
    facts: list[str],
    body: str,
    threads: list[str] | None = None,
    *,
    compact: bool = False,
    genre: Genre | None = None,
    plan: dict[str, Any] | None = None,
    states: list[str] | None = None,
    scenes: int | None = None,
) -> list[dict[str, str]]:
    """``threads`` are the open story threads; the judge closes them by number, not by text.

    The answer lists contradictions in words, so on a long chapter it can overrun the token ceiling;
    ``compact`` is the next try after that. With ``scenes`` the chapter is shown scene by scene and
    each contradiction names the scene it is in, so only that scene needs rewriting.
    """
    g = genre or get_genre(None)
    size = (
        "TỐI ĐA 5 mâu thuẫn, mỗi mô tả tối đa 25 từ; tối đa 8 sự thật mới. "
        if compact
        else "Tối đa 10 mâu thuẫn, mỗi mô tả tối đa 50 từ; tối đa 15 sự thật mới. "
    )
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(threads or []))
    thread_block = f"TUYẾN ĐANG MỞ (đánh số từ 0):\n{numbered}\n\n" if numbered else ""
    state_block = (
        "TRẠNG THÁI NHÂN VẬT ĐÃ CHỐT:\n" + "\n".join(f"- {s}" for s in states) + "\n\n"
        if states
        else ""
    )
    plan_block = (
        f"KẾ HOẠCH CHƯƠNG: {plan.get('title', '')}: {plan.get('purpose', '')}; móc cuối: "
        f"{plan.get('ending_hook', '')}\n\n"
        if plan
        else ""
    )
    criteria = ", ".join(f'"{k}" ({v})' for k, v in CRITERIA.items())
    scene_hint = (
        f"Chương có {scenes} cảnh, ngăn bởi dòng '* * *'; mỗi mâu thuẫn ghi \"canh\" là số cảnh "
        "(từ 1) chứa lỗi, hoặc 0 nếu lỗi trải nhiều cảnh. "
        if scenes
        else ""
    )
    return _build(
        "check",
        f"SỰ THẬT ĐÃ CHỐT: {_dump(facts)}\n\n{state_block}{thread_block}{plan_block}"
        f"CHƯƠNG MỚI:\n{body}\n\n"
        "Liệt kê mâu thuẫn với sự thật đã chốt hoặc mâu thuẫn nội bộ chương (mức độ nhẹ hoặc nặng; "
        "chỉ ghi nặng khi có lỗi logic rõ ràng; chỗ nào xét lại thấy không mâu thuẫn thì không "
        f"được liệt kê). {scene_hint}Tóm tắt chương trong 3-5 câu. Liệt kê sự thật mới "
        "đã được chốt trong chương (mỗi mục một câu độc lập) và tuyến mở mới (không nhắc lại tuyến "
        'đang mở); mỗi tuyến mới ghi "han" là sau khoảng bao nhiêu chương nên được giải quyết. '
        "threads_closed là danh sách SỐ THỨ TỰ các tuyến đang mở đã được giải quyết trọn "
        "vẹn trong chương này (để trống nếu không có). Cuối "
        "chương có gài móc kéo người đọc đọc tiếp không? "
        f"Chấm điểm 1-10 cho từng tiêu chí: {criteria}. Riêng thể loại {g.name}: {g.judge} "
        + size
        + 'JSON: {"contradictions":[{"mo_ta":"","muc_do":"nhẹ","canh":0}],"summary":"",'
        '"new_facts":[],"threads_opened":[{"tuyen":"","han":10}],"threads_closed":[],'
        '"hook":true,"diem":{"bam_dan_y":7,"luat_the_gioi":7,"giong_va_ngoi_ke":7,'
        '"trang_thai_nhan_vat":7,"moc_cuoi":7,"suc_hut":7}}',
        style=False,
    )


def extract_messages(body: str, known: list[str], *, compact: bool = False) -> list[dict[str, str]]:
    """What the chapter says about people and places, each claim with the words that say it.

    The answer repeats quotes, so on a long chapter it can overrun the token ceiling; ``compact`` is
    the second try after that.
    """
    size = (
        "TỐI ĐA 20 điều quan trọng nhất, mỗi câu trích tối đa 15 từ. "
        if compact
        else "Tối đa 40 điều, mỗi câu trích tối đa 30 từ. "
    )
    return _build(
        "extract",
        f"NHÂN VẬT, ĐỊA DANH ĐÃ BIẾT: {_dump(known)}\n\n{TEXT_OPEN}\n{body}\n{TEXT_CLOSE}\n\n"
        "Ghi lại những gì chương trên chốt về nhân vật, địa danh, thế lực, vật phẩm. Mỗi điều kèm "
        "một câu trích NGUYÊN VĂN từ chương. predicate ngắn, chỉ dùng một trong: ở, tình trạng "
        "(còn sống, bị thương, đã chết...), cảnh giới (cấp bậc sức mạnh), địa vị, sở hữu, quan hệ, "
        "biết (điều nhân vật vừa biết được), đặc điểm. Cùng một người thì dùng đúng tên đã biết. "
        "Không suy đoán. "
        + size
        + 'JSON: {"entities":[{"name":"","type":"CHARACTER","aliases":[]}],'
        '"assertions":[{"subject":"","predicate":"","value":"","quote":""}]}. type là một trong '
        "CHARACTER, LOCATION, FACTION, ARTIFACT, CONCEPT, RULE.",
        style=False,
    )


def revise_messages(
    bible: str,
    facts: list[str],
    body: str,
    issues: list[str],
    genre: Genre | None = None,
) -> list[dict[str, str]]:
    problems = "\n".join(f"- {issue}" for issue in issues)
    return _build(
        "revise",
        f"Viết lại chương dưới đây để khắc phục các vấn đề sau, giữ nguyên sự kiện chính và giọng "
        f"điệu:\n{problems}\n\nNếu chương quá ngắn, hãy mở rộng bằng cảnh cụ thể (không độn chữ). "
        "Chương phải kết bằng một câu hoàn chỉnh, có gài móc. Chỉ trả về toàn bộ văn bản chương "
        f"đã viết lại, không kèm dấu phân cách.\n\n{TEXT_OPEN}\n{body}\n{TEXT_CLOSE}",
        context=f"BIBLE:\n{bible}\n\nSỰ THẬT ĐÃ CHỐT: {_dump(facts)}",
        genre=genre,
    )


def patch_messages(
    bible: str,
    facts: list[str],
    before: str,
    scene: str,
    issues: list[str],
    genre: Genre | None = None,
) -> list[dict[str, str]]:
    """Rewrite one scene to fix what the judge found in it; the rest of the chapter stays."""
    problems = "\n".join(f"- {issue}" for issue in issues)
    return _build(
        "patch",
        f"ĐOẠN TRƯỚC CẢNH NÀY (để nối mạch, không viết lại):\n{before[-1500:] or '(đầu chương)'}\n\n"
        f"Viết lại CHỈ cảnh dưới đây để khắc phục:\n{problems}\n\nGiữ nguyên sự kiện chính, độ "
        "dài và giọng điệu; kết cảnh bằng câu hoàn chỉnh. Chỉ trả về văn bản cảnh đã viết lại, "
        f"không kèm dấu phân cách.\n\n{TEXT_OPEN}\n{scene}\n{TEXT_CLOSE}",
        context=f"BIBLE:\n{bible}\n\nSỰ THẬT ĐÃ CHỐT: {_dump(facts)}",
        genre=genre,
    )


def arc_summary_messages(
    chapters: list[tuple[int, str]], earlier: list[str]
) -> list[dict[str, str]]:
    """One paragraph for a run of chapters, so the long past stays in a few lines of context."""
    listed = "\n".join(f"- Ch{n}: {s}" for n, s in chapters)
    first, last = chapters[0][0], chapters[-1][0]
    before = (
        "CÁC GIAI ĐOẠN TRƯỚC (để không lặp lại):\n" + "\n".join(earlier[-5:]) + "\n\n"
        if earlier
        else ""
    )
    return _build(
        "arc_summary",
        f"{before}TÓM TẮT TỪNG CHƯƠNG {first}-{last}:\n{listed}\n\n"
        f"Viết MỘT đoạn 4-8 câu tóm tắt giai đoạn chương {first}-{last}: điều đã thay đổi không thể "
        "đảo ngược, trạng thái nhân vật chính ở cuối giai đoạn (cảnh giới, địa vị, quan hệ, vết "
        "thương), ai đã chết, bí mật nào đã lộ, tuyến nào còn treo. Chỉ trả về đoạn văn.",
        style=False,
    )
