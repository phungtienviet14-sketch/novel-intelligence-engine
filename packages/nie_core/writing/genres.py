"""Genre profiles for the writing pipeline.

A profile tells the prompts how one kind of web novel is written: the writer's voice, what the
bible must hold, the default rank ladder, how often the reader is paid off, what a good chapter
ending looks like, the opening rules for the first chapters and what the judge checks on top of
the usual criteria. ``tien_hiep`` is the default and keeps the prompts the engine always used.

Profiles are code, not data in the database, so the release manifest (which hashes every module)
records exactly which rules wrote a chapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_GENRE = "tien_hiep"

# Turns of phrase that read as machine-translated Chinese or as stock web-novel filler, in any genre.
# Matched as lower-case substrings, so each entry has at least two words.
GENERAL_CLICHES: tuple[str, ...] = (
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
    # added with the genre profiles
    "đối với hắn mà nói",
    "đối với nàng mà nói",
    "nhếch môi",
    "cười lạnh một tiếng",
    "hừ lạnh một tiếng",
    "lạnh lùng nói",
    "trong mắt hiện lên",
    "trong mắt lóe lên",
    "đáy mắt hiện lên",
    "sắc mặt đại biến",
    "sắc mặt khó coi",
    "hít một hơi khí lạnh",
    "hít vào một ngụm khí lạnh",
    "toàn thân chấn động",
    "trong lòng chấn động",
    "trong lòng kinh hãi",
    "không thể tin nổi",
    "không dám tin",
    "con ngươi co rút",
    "đồng tử co rút",
    "chậm rãi mở miệng",
    "thản nhiên nói",
    "nhàn nhạt nói",
    "gật gật đầu",
    "lắc lắc đầu",
    "như có điều suy nghĩ",
    "trầm mặc một lát",
    "im lặng một lúc lâu",
    "thời gian như ngừng trôi",
    "tim đập thình thịch",
    "mồ hôi lạnh túa ra",
    "một luồng sát khí",
    "một cỗ khí thế",
    "một cỗ lực lượng",
    "khí thế ngút trời",
    "chẳng biết từ lúc nào",
    "không biết qua bao lâu",
    "ngay tại lúc này",
    "chỉ trong nháy mắt",
    "vô cùng kinh ngạc",
    "khó có thể tin",
    "trên mặt lộ ra",
    "trên mặt hiện lên",
)


@dataclass(frozen=True, slots=True)
class Genre:
    key: str
    name: str
    writer: str  # who the system prompt says is writing
    style: tuple[str, ...]  # genre rules added to the shared style rules
    world: str  # the bible section for the rules of the world
    ranks: tuple[str, ...]  # default ladder, low to high; the bible may give its own
    rank_word: str  # what one step of the ladder is called
    payoff: str  # how often and how the reader is rewarded
    hooks: tuple[str, ...]  # good chapter endings for this genre
    opening: str  # rules for chapters 1-3
    judge: str  # what the judge checks on top of the usual criteria
    premise: str  # what makes a premise of this genre fresh
    cliches: tuple[str, ...] = field(default_factory=tuple)

    def all_cliches(self) -> tuple[str, ...]:
        seen: dict[str, None] = dict.fromkeys(GENERAL_CLICHES)
        seen.update(dict.fromkeys(self.cliches))
        return tuple(seen)


_TIEN_HIEP = Genre(
    key="tien_hiep",
    name="tiên hiệp",
    writer="tiểu thuyết gia tiên hiệp",
    style=(
        "Tu luyện có cái giá rõ ràng; đột phá phải trả giá hoặc có điều kiện, không tự nhiên mà có.",
        "Cảnh đánh nhau viết bằng chiêu thức, địa hình, tính toán; không kể suông 'mạnh khủng khiếp'.",
    ),
    world="Hệ thống tu luyện (cảnh giới, cái giá, giới hạn, quy tắc cứng)",
    ranks=(
        "Luyện Khí",
        "Trúc Cơ",
        "Kết Đan",
        "Nguyên Anh",
        "Hóa Thần",
        "Luyện Hư",
        "Hợp Thể",
        "Đại Thừa",
        "Độ Kiếp",
    ),
    rank_word="cảnh giới",
    payoff="Cứ 2-3 chương có một phần thưởng: đột phá nhỏ, bảo vật, thắng một trận, hé một bí mật.",
    hooks=(
        "nguy hiểm vừa lộ diện",
        "bí mật hé một nửa",
        "lựa chọn khó chưa kịp quyết",
        "kẻ địch mạnh hơn xuất hiện",
    ),
    opening=(
        "Chương 1-3: mở bằng tình thế bất lợi cụ thể của nhân vật chính trong vài dòng đầu, cho "
        "thấy điều nhân vật muốn; tới hết chương 3 phải có bàn tay vàng hoặc cơ duyên đầu tiên và "
        "một mục tiêu gần. Không mở bằng mô tả thế giới hay lịch sử."
    ),
    judge=(
        "Cảnh giới và sức mạnh có nhất quán với hệ thống đã đặt ra không; đột phá có cái giá không."
    ),
    premise="tránh phế vật nghịch thiên, từ hôn, trùng sinh báo thù kiểu mẫu nếu không có điểm mới",
    cliches=("phế vật", "kiến hôi", "tìm chết", "không biết trời cao đất dày"),
)

_DO_THI_HE_THONG = Genre(
    key="do_thi_he_thong",
    name="đô thị hệ thống",
    writer="tiểu thuyết gia đô thị hệ thống",
    style=(
        "Bối cảnh Việt Nam hoặc đô thị hiện đại có chi tiết đời thường cụ thể: giá cả, công việc, "
        "phương tiện, mạng xã hội.",
        "Bảng hệ thống (nhiệm vụ, phần thưởng) viết ngắn, đặt trong ngoặc vuông, không quá 6 dòng.",
        "Hệ thống có giới hạn và cái giá; nhân vật chính phải tự nghĩ, không để hệ thống làm hết.",
    ),
    world="Hệ thống (cách nhận nhiệm vụ, phần thưởng, cấp độ, giới hạn, cái giá, bí mật về nguồn gốc)",
    ranks=("Cấp 1", "Cấp 2", "Cấp 3", "Cấp 4", "Cấp 5", "Cấp 6", "Cấp 7", "Cấp 8", "Cấp 9"),
    rank_word="cấp độ hệ thống",
    payoff="Gần như mỗi chương có một phần thưởng nhỏ hoặc một lần vả mặt có lý do; mỗi 5-7 chương một bước nhảy lớn về địa vị.",
    hooks=(
        "nhiệm vụ mới với phần thưởng hấp dẫn và cái giá rõ",
        "người coi thường sắp bị lật mặt",
        "hệ thống báo một điều bất thường",
    ),
    opening=(
        "Chương 1: nhân vật chính ở đáy (mất việc, nợ, bị coi thường) bằng một cảnh cụ thể, hệ "
        "thống kích hoạt trước giữa chương. Chương 2-3: nhiệm vụ đầu tiên và phần thưởng đầu tiên "
        "đổi được tình thế thật."
    ),
    judge="Phần thưởng và nhiệm vụ có đúng luật hệ thống đã đặt không; vả mặt có lý do hợp lý không.",
    premise="tránh hệ thống chỉ là máy phát tiền; cần một giới hạn hoặc bí ẩn khiến truyện kéo dài",
    cliches=("đinh! chúc mừng ký chủ", "mặt như đít nồi"),
)

_TONG_TAI_NGON_TINH = Genre(
    key="tong_tai_ngon_tinh",
    name="ngôn tình tổng tài",
    writer="tiểu thuyết gia ngôn tình hiện đại",
    style=(
        "Cảm xúc thể hiện qua hành động, lời thoại có ẩn ý, khoảng lặng; không kể lể 'tim nàng đau'.",
        "Nữ chính có mục tiêu và nghề nghiệp riêng, tự quyết định; không chỉ chờ được cứu.",
        "Không lãng mạn hóa cưỡng ép hay bạo lực; ghen tuông không biến thành kiểm soát.",
    ),
    world="Bối cảnh (thành phố, gia tộc, công ty, quan hệ quyền lực, bí mật quá khứ của hai nhân vật)",
    ranks=(
        "Xa lạ",
        "Va chạm",
        "Hợp tác",
        "Rung động",
        "Hiểu lầm",
        "Thổ lộ",
        "Bên nhau",
        "Thử thách",
        "Gắn bó",
    ),
    rank_word="mức quan hệ",
    payoff="Cứ 2-3 chương có một khoảnh khắc tim đập hoặc một lần hiểu nhau hơn; mỗi 10 chương một bước ngoặt quan hệ.",
    hooks=(
        "một câu nói bỏ lửng",
        "người thứ ba xuất hiện",
        "bí mật quá khứ lộ ra một mảnh",
        "một quyết định có thể đổi quan hệ",
    ),
    opening=(
        "Chương 1: hai nhân vật chính gặp nhau trong một tình huống có va chạm thật, mỗi người "
        "có lý do riêng. Tới hết chương 3: một ràng buộc buộc họ ở gần nhau (hợp đồng, công việc, "
        "lời hứa)."
    ),
    judge="Mức quan hệ giữa hai nhân vật chính có nhảy cóc vô lý không; hành vi có tôn trọng nhau không.",
    premise="tránh hợp đồng hôn nhân và mất trí nhớ kiểu mẫu nếu không có điểm mới",
    cliches=("người phụ nữ này", "ngươi đang đùa với lửa", "cằm bị bóp", "nụ cười tà mị"),
)

_TRONG_SINH = Genre(
    key="trong_sinh",
    name="trọng sinh",
    writer="tiểu thuyết gia trọng sinh",
    style=(
        "Ký ức kiếp trước dùng có chừng mực và đúng chỗ; mỗi lần dùng có rủi ro hoặc thay đổi tương lai.",
        "Hiệu ứng cánh bướm: điều nhân vật chính đổi khiến tương lai lệch khỏi ký ức.",
    ),
    world="Hai dòng thời gian (kiếp trước đã xảy ra gì, mốc thời gian quan trọng, điều đã bị thay đổi)",
    ranks=(
        "Khởi đầu",
        "Gây dựng",
        "Có chỗ đứng",
        "Có tiếng",
        "Có thế lực",
        "Đứng đầu một vùng",
        "Đứng đầu cả nước",
        "Vượt kiếp trước",
        "Đỉnh cao",
    ),
    rank_word="vị thế",
    payoff="Cứ 2-3 chương một lần ký ức kiếp trước đem lại lợi thế; mỗi vài chương một kẻ thù kiếp trước nhận hậu quả.",
    hooks=(
        "một sự kiện kiếp trước sắp xảy ra",
        "tương lai lệch khỏi ký ức",
        "người lẽ ra đã chết xuất hiện",
    ),
    opening=(
        "Chương 1: khoảnh khắc chết hoặc thất bại kiếp trước thật ngắn, rồi tỉnh lại ở một thời "
        "điểm cụ thể có ngày tháng. Tới hết chương 3: một quyết định đầu tiên khác kiếp trước và "
        "hậu quả đầu tiên của nó."
    ),
    judge="Mốc thời gian và ký ức kiếp trước có nhất quán không; điều đã đổi có được tôn trọng không.",
    premise="tránh báo thù đơn thuần; cần câu hỏi lớn ngoài báo thù",
    cliches=("kiếp này ta nhất định", "trời cao có mắt"),
)

_HUYEN_HUYEN = Genre(
    key="huyen_huyen",
    name="huyền huyễn",
    writer="tiểu thuyết gia huyền huyễn",
    style=(
        "Thế giới có luật riêng nhất quán (phép thuật, huyết mạch, thú thần); mỗi sức mạnh có giới hạn.",
        "Mở rộng thế giới dần qua hành trình, không dồn thông tin.",
    ),
    world="Hệ thống sức mạnh (cấp bậc, nguồn sức mạnh, huyết mạch, giới hạn, cái giá) và các đại lục, chủng tộc, thế lực",
    ranks=(
        "Võ Đồ",
        "Võ Sư",
        "Đại Võ Sư",
        "Võ Linh",
        "Võ Vương",
        "Võ Hoàng",
        "Võ Tông",
        "Võ Tôn",
        "Võ Thánh",
        "Võ Đế",
    ),
    rank_word="cấp bậc",
    payoff="Cứ 2-3 chương có một phần thưởng; mỗi tập mở ra một vùng đất hoặc tầng thế giới mới.",
    hooks=(
        "một vùng đất mới hé lộ",
        "huyết mạch thức tỉnh một phần",
        "kẻ địch cấp cao để ý",
    ),
    opening=(
        "Chương 1: nhân vật chính trong một tình thế nguy hiểm cụ thể, cho thấy luật của thế giới "
        "qua hành động. Tới hết chương 3: cơ duyên đầu tiên và mục tiêu đi xa."
    ),
    judge="Cấp bậc, luật phép thuật, huyết mạch có nhất quán với bible không.",
    premise="tránh thiên tài phế vật kiểu mẫu nếu không có điểm mới",
    cliches=("phế vật", "kiến hôi", "tìm chết"),
)

GENRES: dict[str, Genre] = {
    g.key: g for g in (_TIEN_HIEP, _DO_THI_HE_THONG, _TONG_TAI_NGON_TINH, _TRONG_SINH, _HUYEN_HUYEN)
}


def get_genre(key: str | None) -> Genre:
    """The profile for ``key``; unknown or empty keys fall back to the default."""
    return GENRES.get((key or "").strip(), GENRES[DEFAULT_GENRE])


def genre_keys() -> list[str]:
    return list(GENRES)
