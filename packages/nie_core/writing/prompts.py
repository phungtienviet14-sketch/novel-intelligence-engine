"""Vietnamese prompts for the writing pipeline.

Every user prompt starts with a ``[[TASK:name]]`` marker (used by the mock client and for
triage). Prose given back to the model sits between TEXT_OPEN and TEXT_CLOSE.
"""

from __future__ import annotations

import json
from typing import Any

STYLE = """Bạn là tiểu thuyết gia tiên hiệp viết tiếng Việt. Yêu cầu văn:
- Tiếng Việt tự nhiên như người Việt viết, KHÔNG giọng dịch từ tiếng Trung. Tránh "đối với ... mà nói", "một cách ...", lạm dụng "không khỏi", "khóe miệng nhếch lên", "ánh mắt lóe lên".
- Cho thấy bằng hành động, giác quan, chi tiết cụ thể; hạn chế giải thích cảm xúc trực tiếp.
- Câu dài ngắn đan xen; mỗi nhân vật nói một giọng riêng; không mở đầu hay kết chương theo khuôn mẫu.
- Mỗi cảnh phải thay đổi ít nhất một thứ: thông tin, quan hệ, nguy hiểm, mục tiêu, tài nguyên.
- Không tóm tắt thay cho cảnh; không lặp lại ý đã nói.
- Chỉ trả về nội dung được yêu cầu, không lời dẫn, không ghi chú, không tiêu đề."""

CLICHES = [
    "không khỏi",
    "khóe miệng",
    "ánh mắt lóe",
    "một cách",
    "trong lòng thầm",
    "hít sâu một hơi",
    "đột nhiên",
    "bỗng nhiên",
    "chợt thấy",
    "nhàn nhạt",
    "khí tức",
    "không nói nên lời",
]

SO_FAR_CHARS = 6000  # enough to see what the earlier scenes already revealed
TEXT_OPEN = "<<<VĂN BẢN>>>"
TEXT_CLOSE = "<<<HẾT>>>"

_BRIEF_LABELS = {
    "idea": "Ý tưởng gốc",
    "protagonist": "Nhân vật chính",
    "tone": "Tông giọng",
    "wants": "Điều muốn có",
    "avoids": "Điều muốn tránh",
}


def brief_text(brief: dict[str, Any]) -> str:
    lines = [f"- {label}: {brief[key]}" for key, label in _BRIEF_LABELS.items() if brief.get(key)]
    head = "Thể loại: tiên hiệp\nNgôn ngữ: tiếng Việt\n"
    return head + ("\n".join(lines) if lines else "(Không có yêu cầu cụ thể; hãy tự quyết định.)")


def _build(task: str, body: str, *, style: bool = True) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    if style:
        messages.append({"role": "system", "content": STYLE})
    messages.append({"role": "user", "content": f"[[TASK:{task}]]\n{body}"})
    return messages


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


def premises_messages(brief: str) -> list[dict[str, str]]:
    return _build(
        "premises",
        f"BRIEF:\n{brief}\n\nĐề xuất 3 premise tiên hiệp khác nhau rõ rệt, tránh mô-típ sáo mòn. "
        'JSON: {"premises":[{"logline":"","nhan_vat_chinh":"","khao_khat":"","khuyet_diem":"",'
        '"hook":"","diem_moi":""}]}',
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
    brief: str, premise: dict[str, Any], *, compact: bool = False
) -> list[dict[str, str]]:
    # A bible that runs past the token ceiling is cut off and thrown away, so the length is asked for
    # in the prompt. ``compact`` is the second try after a cut-off.
    length = (
        "Viết NGẮN GỌN: tối đa khoảng 900 từ, mỗi mục vài câu, không giải thích thêm. "
        if compact
        else "Giữ toàn bộ dưới khoảng 1800 từ. "
    )
    return _build(
        "bible",
        f"BRIEF:\n{brief}\n\nPREMISE ĐÃ CHỌN:\n{_dump(premise)}\n\n{length}"
        "Viết bible truyện bằng markdown với các mục: Premise và câu hỏi lớn; Nhân vật chính "
        "(khao khát, khuyết điểm, nỗi sợ, giọng nói); Phản diện/đối trọng (có lý do hợp lý); "
        "Nhân vật phụ chủ chốt; Hệ thống tu luyện (cảnh giới, cái giá, giới hạn, quy tắc cứng); "
        "Thế giới và thế lực; Xương sống 5 giai đoạn (mỗi giai đoạn: mục tiêu, nguy cơ, bước "
        "ngoặt, thay đổi không thể đảo ngược); Chủ đề; Giọng văn.",
    )


def _canon_block(canon: Any) -> str:
    summaries = "\n".join(f"- Ch{n}: {s}" for n, s in canon.summaries) or "(chưa có)"
    facts = "\n- ".join(canon.facts) if canon.facts else "(chưa có)"
    threads = ", ".join(canon.threads) or "(chưa có)"
    return (
        f"TÓM TẮT CÁC CHƯƠNG TRƯỚC:\n{summaries}\n\n"
        f"SỰ THẬT ĐÃ CHỐT (không được mâu thuẫn):\n- {facts}\n\n"
        f"TUYẾN ĐANG MỞ: {threads}"
    )


def directions_messages(bible: str, canon: Any, first: int) -> list[dict[str, str]]:
    """Ways the story could go from here, for the owner to pick one."""
    ending = f"ĐOẠN CUỐI CHƯƠNG TRƯỚC:\n{canon.tail}\n\n" if canon.tail else ""
    return _build(
        "directions",
        f"BIBLE:\n{bible}\n\n{_canon_block(canon)}\n\n{ending}"
        f"Đề xuất 3 hướng đi KHÁC NHAU THẬT SỰ cho truyện kể từ chương {first}. Mỗi hướng: tên "
        "ngắn, tóm tắt 2-4 câu, và điều được mất nếu chọn nó. "
        'JSON: {"directions":[{"title":"","summary":"","stakes":""}]}',
        style=False,
    )


def plan_messages(bible: str, canon: Any, first: int, count: int) -> list[dict[str, str]]:
    opening = (
        "Chương đầu phải hút người đọc ngay từ những dòng đầu. "
        if first == 1
        else "Nối tiếp tự nhiên những gì đã xảy ra, đẩy xương sống tiến lên, có bước ngoặt mới, "
        "không lặp kiểu cảnh của các chương trước. "
    )
    ending = f"ĐOẠN CUỐI CHƯƠNG TRƯỚC:\n{canon.tail}\n\n" if canon.tail else ""
    return _build(
        "plan",
        f"BIBLE:\n{bible}\n\n{_canon_block(canon)}\n\n{ending}"
        f"Lập kế hoạch {count} chương, bắt đầu từ chương {first}. {opening}"
        "Mỗi chương có 3-4 cảnh; mỗi cảnh có mục tiêu, xung đột, bước ngoặt. Cứ vài chương có một "
        "phần thưởng nhỏ cho người đọc (một thắng lợi hoặc bí mật hé lộ). "
        'JSON: {"chapters":[{"n":1,"title":"","purpose":"","scenes":[{"goal":"","conflict":"",'
        '"turn":""}],"ending_hook":"","state_change":""}]}',
    )


def scene_messages(
    bible: str, canon: Any, chapter: dict[str, Any], idx: int, so_far: str
) -> list[dict[str, str]]:
    scene = chapter["scenes"][idx]
    last = idx == len(chapter["scenes"]) - 1
    context = (
        f"BIBLE:\n{bible}\n\n{_canon_block(canon)}\n\n"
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
    return _build("scene", context + "\n\n" + task)


def pair_messages(facts: list[str], first: str, second: str) -> list[dict[str, str]]:
    return _build(
        "pair",
        "So sánh hai bản cảnh truyện tiên hiệp dưới đây. Tiêu chí: sức hút, tiếng Việt tự nhiên "
        "(không giọng dịch), không sáo mòn, không mâu thuẫn sự thật đã chốt, cảnh có thay đổi thật. "
        'JSON: {"winner":"1","reason":""} với winner là "1" hoặc "2".\n\n'
        f"SỰ THẬT ĐÃ CHỐT: {_dump(facts)}\n\n=== BẢN 1 ===\n{first}\n\n=== BẢN 2 ===\n{second}",
        style=False,
    )


def edit_messages(text: str) -> list[dict[str, str]]:
    return _build(
        "edit",
        "Biên tập lại đoạn truyện giữa hai dấu phân cách: sửa câu gượng, giọng dịch, cliché, từ "
        "lặp; giữ nguyên sự kiện và giọng điệu; không thêm sự kiện mới. Chỉ trả về văn bản đã sửa, "
        f"không kèm dấu phân cách.\n\n{TEXT_OPEN}\n{text}\n{TEXT_CLOSE}",
    )


def check_messages(
    facts: list[str], body: str, threads: list[str] | None = None, *, compact: bool = False
) -> list[dict[str, str]]:
    """``threads`` are the open story threads; the judge closes them by number, not by text.

    The answer lists contradictions in words, so on a long chapter it can overrun the token ceiling;
    ``compact`` is the next try after that.
    """
    size = (
        "TỐI ĐA 5 mâu thuẫn, mỗi mô tả tối đa 25 từ; tối đa 8 sự thật mới. "
        if compact
        else "Tối đa 10 mâu thuẫn, mỗi mô tả tối đa 50 từ; tối đa 15 sự thật mới. "
    )
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(threads or []))
    thread_block = f"TUYẾN ĐANG MỞ (đánh số từ 0):\n{numbered}\n\n" if numbered else ""
    return _build(
        "check",
        f"SỰ THẬT ĐÃ CHỐT: {_dump(facts)}\n\n{thread_block}CHƯƠNG MỚI:\n{body}\n\n"
        "Liệt kê mâu thuẫn với sự thật đã chốt hoặc mâu thuẫn nội bộ chương (mức độ nhẹ hoặc nặng; "
        "chỉ ghi nặng khi có lỗi logic rõ ràng; chỗ nào xét lại thấy không mâu thuẫn thì không "
        "được liệt kê). Tóm tắt chương trong 3-5 câu. Liệt kê sự thật mới "
        "đã được chốt trong chương (mỗi mục một câu độc lập) và tuyến mở mới (không nhắc lại tuyến "
        "đang mở). threads_closed là danh sách SỐ THỨ TỰ các tuyến đang mở đã được giải quyết trọn "
        "vẹn trong chương này (để trống nếu không có). Cuối "
        "chương có gài móc kéo người đọc đọc tiếp không? "
        + size
        + 'JSON: {"contradictions":[{"mo_ta":"",'
        '"muc_do":"nhẹ"}],"summary":"","new_facts":[],"threads_opened":[],"threads_closed":[],'
        '"hook":true}',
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
        "một câu trích NGUYÊN VĂN từ chương. predicate ngắn, ví dụ: ở, tình trạng, cảnh giới, quan "
        "hệ, sở hữu, biết (điều nhân vật vừa biết được). Cùng một người thì dùng đúng tên đã biết. "
        "Không suy đoán. "
        + size
        + 'JSON: {"entities":[{"name":"","type":"CHARACTER","aliases":[]}],'
        '"assertions":[{"subject":"","predicate":"","value":"","quote":""}]}. type là một trong '
        "CHARACTER, LOCATION, FACTION, ARTIFACT, CONCEPT, RULE.",
        style=False,
    )


def revise_messages(
    bible: str, facts: list[str], body: str, issues: list[str]
) -> list[dict[str, str]]:
    problems = "\n".join(f"- {issue}" for issue in issues)
    return _build(
        "revise",
        f"BIBLE:\n{bible}\n\nSỰ THẬT ĐÃ CHỐT: {_dump(facts)}\n\n"
        f"Viết lại chương dưới đây để khắc phục các vấn đề sau, giữ nguyên sự kiện chính và giọng "
        f"điệu:\n{problems}\n\nNếu chương quá ngắn, hãy mở rộng bằng cảnh cụ thể (không độn chữ). "
        "Chương phải kết bằng một câu hoàn chỉnh, có gài móc. Chỉ trả về toàn bộ văn bản chương "
        f"đã viết lại, không kèm dấu phân cách.\n\n{TEXT_OPEN}\n{body}\n{TEXT_CLOSE}",
    )
