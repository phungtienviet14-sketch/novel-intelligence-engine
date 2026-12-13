"""Deterministic offline LLM used by tests and dry runs (NIE_LLM_PROVIDER=mock).

Prompts carry a ``[[TASK:name]]`` marker; the default responder answers each task with
valid JSON or Vietnamese-looking prose that passes the hard gates.
"""

from __future__ import annotations

import json
import random
import re
import zlib
from collections.abc import Callable

from nie_core.llm.types import LlmResult

_TASK = re.compile(r"\[\[TASK:(\w+)\]\]")
_TEXT = re.compile(r"<<<VĂN BẢN>>>\s*(.*?)\s*<<<HẾT>>>", re.DOTALL)
_FIRST_THREAD = re.compile(r"^0\. \S", re.MULTILINE)
_VOCAB = [
    "gió",
    "núi",
    "đêm",
    "kiếm",
    "linh",
    "khí",
    "đạo",
    "sương",
    "thạch",
    "mộc",
    "tâm",
    "hồn",
    "lửa",
    "băng",
    "rừng",
    "suối",
    "mây",
    "trăng",
    "sấm",
    "đá",
    "cổ",
    "thư",
    "đan",
    "dược",
    "trận",
    "pháp",
    "sư",
    "huynh",
    "đệ",
    "trưởng",
    "lão",
    "môn",
    "phái",
    "tông",
    "đỉnh",
    "vực",
    "hang",
    "động",
    "bí",
    "cảnh",
    "kinh",
    "mạch",
    "điền",
    "giới",
    "phá",
    "kiếp",
    "nghiệp",
    "duyên",
    "phận",
    "lặng",
    "bước",
    "chậm",
    "nhìn",
    "nghe",
    "thở",
    "run",
    "siết",
    "buông",
    "chạm",
    "mở",
    "khép",
    "tối",
    "sáng",
    "xa",
    "gần",
]


def task_of(messages: list[dict[str, str]]) -> str:
    match = _TASK.search(messages[-1]["content"]) if messages else None
    return match.group(1) if match else ""


def make_prose(rng: random.Random, words: int = 600) -> str:
    paragraphs: list[str] = []
    para: list[str] = []
    count = 0
    while count < words:
        n = rng.randint(10, 14)
        sentence = " ".join(rng.choice(_VOCAB) for _ in range(n))
        para.append(sentence[0].upper() + sentence[1:] + ".")
        count += n
        if len(para) >= 4:
            paragraphs.append(" ".join(para))
            para = []
    if para:
        if paragraphs and len(para) < 2:
            paragraphs[-1] += " " + para[0]
        else:
            paragraphs.append(" ".join(para))
    return "\n\n".join(paragraphs)


def default_responder(model: str, messages: list[dict[str, str]]) -> str:
    prompt = "\n".join(m["content"] for m in messages)
    rng = random.Random(zlib.crc32(prompt.encode("utf-8")))
    task = task_of(messages)
    if task == "study":
        return json.dumps(
            {
                "tom_tat": "Tóm tắt giả lập.",
                "nhan_vat": [{"ten": "Nhân vật giả lập", "trang_thai": "còn sống"}],
                "the_gioi": ["Luật giả lập"],
                "tuyen_mo": ["Tuyến giả lập"],
                "tuyen_dong": [],
            },
            ensure_ascii=False,
        )
    if task == "study_tail":
        numbers = [int(n) for n in re.findall(r"=== Chương (\d+):", messages[-1]["content"])]
        return json.dumps(
            {"chapters": [{"n": n, "summary": f"Tóm tắt chương {n}."} for n in numbers]},
            ensure_ascii=False,
        )
    if task == "arc":
        return "Tổng kết giả lập của một giai đoạn."
    if task == "source_bible":
        return "# Bible giả lập từ truyện gốc\n\n## Tình thế\nMọi việc đang dang dở.\n"
    if task == "source_canon":
        return json.dumps(
            {"facts": ["Sự thật từ truyện gốc."], "threads": ["Tuyến từ truyện gốc"]},
            ensure_ascii=False,
        )
    if task == "premises":
        return json.dumps(
            {
                "premises": [
                    {
                        "logline": f"Premise giả lập {i}",
                        "nhan_vat_chinh": "Nhân vật giả lập",
                        "khao_khat": "Trường sinh",
                        "khuyet_diem": "Đa nghi",
                        "hook": "Một bí mật cổ xưa",
                        "diem_moi": "Cái giá của tu luyện",
                    }
                    for i in range(3)
                ]
            },
            ensure_ascii=False,
        )
    if task == "pick_premise":
        return json.dumps({"pick": 1, "reason": "giả lập"}, ensure_ascii=False)
    if task == "bible":
        return (
            "# Bible giả lập\n\n## Premise\nMột tu sĩ nhỏ bé tìm đường trường sinh.\n\n"
            "CẤP_BẬC: Luyện Khí | Trúc Cơ | Kết Đan | Nguyên Anh\n"
        )
    if task == "outline":
        return json.dumps(
            {
                "volumes": [
                    {
                        "title": f"Tập giả lập {v}",
                        "stage": v,
                        "goal": "Mục tiêu tập",
                        "arcs": [
                            {
                                "title": f"Arc giả lập {v}.{a}",
                                "chapters": 20,
                                "goal": "mục tiêu arc",
                                "climax": "cao trào",
                                "change": "thay đổi",
                            }
                            for a in (1, 2, 3)
                        ],
                    }
                    for v in (1, 2)
                ]
            },
            ensure_ascii=False,
        )
    if task == "arc_summary":
        return "Tóm tắt giả lập của một giai đoạn: nhân vật chính mạnh hơn, một tuyến còn treo."
    if task == "patch":
        match = _TEXT.search(messages[-1]["content"])
        return match.group(1) if match else make_prose(rng, 600)
    if task == "plan":
        chapters = [
            {
                "n": i,
                "title": f"Chương giả lập {i}",
                "purpose": "Đẩy cốt truyện tiến lên",
                "scenes": [
                    {"goal": "mục tiêu", "conflict": "xung đột", "turn": "bước ngoặt"}
                    for _ in range(3)
                ],
                "ending_hook": "Một tiếng động lạ vang lên.",
                "state_change": "Nhân vật chính mạnh hơn.",
            }
            for i in range(1, 6)
        ]
        return json.dumps({"chapters": chapters}, ensure_ascii=False)
    if task == "scene":
        return make_prose(rng, 600)
    if task == "extract":
        found = _TEXT.search(messages[-1]["content"])
        quote = " ".join(found.group(1).split())[:60] if found else ""
        return json.dumps(
            {
                "entities": [{"name": "Lâm", "type": "CHARACTER", "aliases": []}],
                "assertions": [
                    {
                        "subject": "Lâm",
                        "predicate": "tình trạng",
                        "value": "đang đi",
                        "quote": quote,
                    }
                ],
            },
            ensure_ascii=False,
        )
    if task == "directions":
        return json.dumps(
            {
                "directions": [
                    {"title": f"Hướng {i}", "summary": f"Tóm tắt hướng {i}.", "stakes": "được mất"}
                    for i in (1, 2, 3)
                ]
            },
            ensure_ascii=False,
        )
    if task == "pair":
        return json.dumps({"winner": "1", "reason": "giả lập"}, ensure_ascii=False)
    if task == "edit":
        match = _TEXT.search(messages[-1]["content"])
        return match.group(1) if match else make_prose(rng, 600)
    if task == "check":
        has_open_thread = _FIRST_THREAD.search(messages[-1]["content"]) is not None
        return json.dumps(
            {
                "contradictions": [],
                "summary": "Tóm tắt giả lập của chương.",
                "new_facts": [f"Sự thật giả lập {rng.randint(1, 10**6)}"],
                "threads_opened": [{"tuyen": f"Tuyến giả lập {rng.randint(1, 10**6)}", "han": 8}],
                "threads_closed": [0] if has_open_thread else [],
                "hook": True,
                "diem": {
                    "bam_dan_y": 8,
                    "luat_the_gioi": 8,
                    "giong_va_ngoi_ke": 7,
                    "trang_thai_nhan_vat": 8,
                    "moc_cuoi": 7,
                    "suc_hut": 7,
                },
            },
            ensure_ascii=False,
        )
    if task == "revise":
        match = _TEXT.search(messages[-1]["content"])
        base = match.group(1) if match else ""
        return base + "\n\n" + make_prose(rng, 400)
    return "OK"


class MockLlm:
    def __init__(self, responder: Callable[[str, list[dict[str, str]]], str] | None = None) -> None:
        self.responder = responder or default_responder
        self.calls: list[tuple[str, str]] = []  # (task, model)

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> LlmResult:
        self.calls.append((task_of(messages), model))
        text = self.responder(model, messages)
        prompt_chars = sum(len(m["content"]) for m in messages)
        return LlmResult(text, prompt_chars // 3, len(text) // 3, model)

    def tasks(self, name: str) -> int:
        return sum(1 for task, _ in self.calls if task == name)
