import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Any

import sqlalchemy.types as types
from pydantic import EmailStr, StringConstraints, computed_field, field_validator
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Relationship, SQLModel

from app.core.age import check_birth_year, is_elder
from app.scenario.config import MAX_TURNS


class SqlBigInt(types.TypeDecorator[int]):
    """PostgreSQL NUMERIC(78, 0) type decorator that maps to arbitrary-precision Python int.
    Ensures that values read from and written to DB never undergo float conversion.
    """

    impl = types.Numeric(78, 0, asdecimal=True)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, (float, bool)):
            raise ValueError("資源禁止經過浮點數或布林值")
        number = Decimal(str(value))
        if (
            not number.is_finite()
            or number != number.to_integral_value()
            or number.copy_abs() >= Decimal("1e78")
        ):
            raise ValueError("資源必須是 78 位範圍內的精確整數")
        return number

    def process_result_value(self, value: Any, dialect: Any) -> int | None:
        if value is None:
            return None
        return int(Decimal(str(value)))


def get_datetime_utc() -> datetime:
    return datetime.now(timezone.utc)


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    # 團隊成員可以看團隊題庫(全部題目與答案)並留言討論；由管理員設定
    is_team: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    full_name: str | None = Field(default=None, max_length=255)


# EmailStr 拒絕 .invalid 保留網域，但訪客與 LINE／Google 登入的帳號用的是系統產生的
# 固定內部格式（invite.py、oauth.py）。讀出與更新都要接受，否則管理員改不了這些帳號；
# 能不能改成另一個內部格式由路由擋（users.py 的 reject_new_internal_email）。
INTERNAL_EMAIL_PATTERN = (
    r"^(guest-[0-9a-f]{32}@participants|(line|google)-[0-9a-f]{32}@oauth)\.invalid$"
)
InternalEmail = Annotated[str, StringConstraints(pattern=INTERNAL_EMAIL_PATTERN)]
AccountEmail = EmailStr | InternalEmail


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)
    birth_year: int | None = None


class BirthYearIn(SQLModel):
    """第一次進來補填出生年（西元）。"""

    birth_year: int

    @field_validator("birth_year")
    @classmethod
    def _valid_year(cls, value: int) -> int:
        return check_birth_year(value)


def clean_required_text(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("不能空白")
    return value


class TeacherApplication(SQLModel):
    """申請成為老師：學校與任教科目，給管理員判斷要不要核准。"""

    school: str = Field(min_length=1, max_length=100)
    subject: str = Field(min_length=1, max_length=100)

    _clean = field_validator("school", "subject")(clean_required_text)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    # 註冊時勾「我是老師」才有；送出後是申請中，管理員核准才算老師
    teacher: TeacherApplication | None = None
    # 註冊表單一定會送；舊版畫面沒有這格，沒送就等第一次進來再問
    birth_year: int | None = None

    @field_validator("birth_year")
    @classmethod
    def _valid_year(cls, value: int | None) -> int | None:
        return None if value is None else check_birth_year(value)


# Properties to receive via API on update, all are optional
class UserUpdate(UserBase):
    email: AccountEmail | None = Field(default=None, max_length=255)  # type: ignore
    password: str | None = Field(default=None, min_length=8, max_length=128)
    # 玩家自己不能改出生年（模式不能切換），填錯只能由管理員修
    birth_year: int | None = None

    @field_validator("birth_year")
    @classmethod
    def _valid_year(cls, value: int | None) -> int | None:
        return None if value is None else check_birth_year(value)


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: AccountEmail | None = Field(default=None, max_length=255)


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    items: list["Item"] = Relationship(back_populates="owner", cascade_delete=True)

    # ── economy fields ──
    cash: int = Field(
        default=1000,
        sa_column=Column(SqlBigInt, nullable=False, server_default=text("1000")),
    )
    xp: int = Field(default=0)
    streak_days: int = Field(default=0)
    streak_last_day: date | None = Field(default=None)
    pending_accrual: int = Field(
        default=0,
        sa_column=Column(SqlBigInt, nullable=False, server_default=text("0")),
    )
    last_settled_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    bankruptcy_pending: bool = Field(default=False)
    bankruptcy_count: int = Field(default=0)
    # 排行榜上顯示的名字；沒設定時顯示由帳號 id 算出的匿名名稱（app/daily/names.py）
    nickname: str | None = Field(default=None, max_length=12)
    # 試測訪客不收聯絡資料；受試編號跨梯次唯一，與排行榜暱稱分開。
    cohort_id: uuid.UUID | None = Field(
        default=None, foreign_key="cohort.id", ondelete="SET NULL", index=True
    )
    participant_code: str | None = Field(default=None, max_length=32, unique=True)
    is_guest: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    # 老師身分：none／pending（申請中）／approved／rejected／suspended。管理員核准才算老師
    teacher_status: str = Field(
        default="none", max_length=16, sa_column_kwargs={"server_default": "none"}
    )
    teacher_school: str | None = Field(default=None, max_length=100)
    teacher_subject: str | None = Field(default=None, max_length=100)
    teacher_applied_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    # 西元出生年。50 歲以上用年長者介面（app/core/age.py），玩家自己不能改
    birth_year: int | None = Field(default=None)

    properties: list["UserProperty"] = Relationship(
        back_populates="owner", cascade_delete=True
    )


# Properties to return via API, id is always required
class UserPublic(UserBase):
    email: AccountEmail
    id: uuid.UUID
    created_at: datetime | None = None
    is_guest: bool = False
    participant_code: str | None = None
    cohort_id: uuid.UUID | None = None
    teacher_status: str = "none"
    birth_year: int | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def elder_mode(self) -> bool:
        """50 歲以上用年長者介面；還沒填出生年是 false，前端會先問。"""
        return is_elder(self.birth_year)


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


class Cohort(SQLModel, table=True):
    """試測梯次。停用只停止建立訪客，不影響既有玩家繼續練習。"""

    # 延後建立這條外鍵，解除 cohort 與 user 互相參照的建表循環。
    __table_args__ = (
        ForeignKeyConstraint(
            ["created_by"],
            ["user.id"],
            name="fk_cohort_created_by_user",
            ondelete="SET NULL",
            use_alter=True,
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=100)
    token: str = Field(max_length=64, unique=True, index=True)
    is_active: bool = True
    # 名額（None 是不限）與到期時間；QR code 外流時管理員可以隨時設上限或停用
    max_members: int | None = Field(default=None, ge=1)
    expires_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    created_by: uuid.UUID | None = Field(default=None)


def clean_cohort_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("梯次名稱不能是空白")
    return value


class CohortCreate(SQLModel):
    name: str = Field(min_length=1, max_length=100)
    # 沒填就是不限名額、不限期限
    max_members: int | None = Field(default=None, ge=1, le=5000)
    expires_at: datetime | None = None

    _clean_name = field_validator("name")(clean_cohort_name)


class CohortUpdate(SQLModel):
    """只改有送的欄位；max_members、expires_at 送 null 是不限。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None
    max_members: int | None = Field(default=None, ge=1, le=5000)
    expires_at: datetime | None = None

    _clean_name = field_validator("name")(clean_cohort_name)


class CohortPublic(SQLModel):
    id: uuid.UUID
    name: str
    token: str
    is_active: bool
    max_members: int | None
    expires_at: datetime | None
    created_at: datetime
    created_by: uuid.UUID | None
    member_count: int = 0


class CohortProgressMember(SQLModel):
    """管理頁上每位成員的試測進度；判定和成員 CSV 的 payout_eligible 相同。"""

    user_id: uuid.UUID
    participant_code: str | None
    created_at: datetime | None
    pretest_done: bool
    pretest_correct: int | None
    pretest_total: int | None
    pretest_seconds: int | None
    exam_completed: bool
    best_exam_score: int | None
    exam_seconds: int | None
    survey_done: bool
    survey_seconds: int | None
    survey_attention_ok: bool | None
    payout_eligible: bool
    payout_reasons: list[str]


class CohortProgress(SQLModel):
    member_count: int
    pretest_done: int
    exam_completed: int
    survey_done: int
    payout_eligible: int
    members: list[CohortProgressMember]


class CohortMemberPublic(SQLModel):
    id: uuid.UUID
    participant_code: str | None
    nickname: str | None
    created_at: datetime | None
    is_active: bool
    answer_count: int = 0
    correct_count: int = 0


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(ItemBase):
    title: str | None = Field(default=None, min_length=1, max_length=255)  # type: ignore


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


# ── Game Models ──────────────────────────────────────────────


class FraudType(str, enum.Enum):
    INVESTMENT = "investment"
    SHOPPING = "shopping"
    FAKE_SALE = "fake-sale"
    ROMANCE = "romance"
    ATM = "atm"


class PretestQuestion(SQLModel, table=True):
    __tablename__ = "pretest_question"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # 種子資料的穩定代號。init_db 依它同步題目(改寫措詞、新增題目都會進到既有資料庫);
    # 沒有這個欄位時,種子只在空表時灌一次,改稿永遠到不了 production。
    seed_key: str | None = Field(default=None, max_length=64, unique=True)
    fraud_type: str = Field(max_length=32, index=True)
    # 情境本身是不是詐騙。出題時每類各抽一半,避免「選最保守的就對」
    is_scam: bool | None = Field(default=None)
    question_text: str
    options: list[dict] = Field(default=[], sa_column=Column(JSONB, nullable=False))  # type: ignore
    explanation: str = ""
    difficulty: int = Field(default=1)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class PretestResult(SQLModel, table=True):
    __tablename__ = "pretest_result"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    fraud_type: str = Field(max_length=32)
    question_id: uuid.UUID = Field(
        foreign_key="pretest_question.id", nullable=False, ondelete="CASCADE"
    )
    selected_option: str = Field(max_length=4)
    is_correct: bool = False
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class PretestAttempt(SQLModel, table=True):
    """一次前測作答的結論。題組發牌與情境收件匣讀它來決定優先練哪一類。

    不從 `pretest_result` 反推:那張表一題一列、沒有「第幾次作答」的欄位,
    要靠 created_at 把 15 列湊回一次作答,玩家重做前測時很容易湊錯。
    """

    __tablename__ = "pretest_attempt"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    weakest_type: str = Field(max_length=32)
    # 前端從題目載入到交卷的秒數；試測用來排除亂按的人。舊紀錄沒有。
    duration_seconds: float | None = Field(default=None)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class PracticeAnswer(SQLModel, table=True):
    """所有玩法共用的作答紀錄,一題一列。練習重點(PracticeProfile)從這裡算。

    前測、滑卡、題組、情境對抗原本各存各的(滑卡甚至完全不存),
    「任何玩法的弱項都要影響所有玩法」就需要一份統一的紀錄。
    """

    __tablename__ = "practice_answer"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    # pretest / swipe / quiz / scenario
    mode: str = Field(max_length=16)
    fraud_type: str = Field(max_length=32)
    correct: bool
    # 答錯時漏掉的話術標籤(weakness tag);答對或沒有標籤時為空
    missed_tags: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )


class PracticeProfile(SQLModel, table=True):
    """每位玩家目前的練習重點:各類詐騙的出題比例,由分析器在每輪結束後更新。

    發牌只讀這張表,**不在請求當下呼叫 AI**。見 app/practice/。
    """

    __tablename__ = "practice_profile"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    # {fraud_type: 比例},五類合計 1
    weights: dict[str, float] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    focus_type: str = Field(max_length=32)
    # 給玩家看的一句話(為什麼接下來多練這一類)
    note: str = Field(default="", max_length=200)
    # gemini / rule:這次的比例是誰決定的
    source: str = Field(max_length=16)
    answers_seen: int = 0
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class UserScore(SQLModel, table=True):
    __tablename__ = "user_score"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", unique=True
    )
    total_score: int = Field(default=0)
    games_played: int = Field(default=0)
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class MascotItem(SQLModel, table=True):
    __tablename__ = "mascot_item"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=64)
    category: str = Field(max_length=32)
    cost: int = Field(default=0)
    image_url: str = Field(default="", max_length=512)


class UserMascotItem(SQLModel, table=True):
    __tablename__ = "user_mascot_item"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    item_id: uuid.UUID = Field(
        foreign_key="mascot_item.id", nullable=False, ondelete="CASCADE"
    )
    is_equipped: bool = Field(default=False)


# ── Economy Models ────────────────────────────────────────────


class PropertyTier(SQLModel, table=True):
    __tablename__ = "property_tier"

    id: int = Field(primary_key=True)
    name: str = Field(max_length=32)
    svg_key: str = Field(max_length=32)
    price: int
    daily_income: int
    unlock_level: int = Field(default=1)


class UserProperty(SQLModel, table=True):
    __tablename__ = "user_property"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    tier_id: int = Field(
        foreign_key="property_tier.id", nullable=False, ondelete="RESTRICT"
    )
    purchased_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    sold_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    sold_price: int | None = Field(default=None)

    owner: User | None = Relationship(back_populates="properties")


# ── Swipe（快速模式滑卡） ────────────────────────────────────


class SwipeCard(SQLModel, table=True):
    __tablename__ = "swipe_card"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # 種子資料的穩定代號,理由同 PretestQuestion.seed_key
    seed_key: str | None = Field(default=None, max_length=64, unique=True)
    pool: str = Field(
        default="practice",
        max_length=16,
        sa_column_kwargs={"server_default": "practice"},
    )
    scenario: str
    source_label: str = Field(max_length=64)
    is_scam: bool
    fraud_type: str = Field(max_length=32, index=True)
    weakness_tags: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    explanation: str = ""
    difficulty: int = Field(default=1)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


# ── Scenario（情境模擬） ─────────────────────────────────────


class ScenarioStatus(str, enum.Enum):
    ACTIVE = "active"
    COMPLETED = "completed"


class ScenarioSession(SQLModel, table=True):
    __tablename__ = "scenario_session"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    pool: str = Field(
        default="practice",
        max_length=16,
        sa_column_kwargs={"server_default": "practice"},
    )
    max_turns: int = Field(
        default=MAX_TURNS, sa_column_kwargs={"server_default": str(MAX_TURNS)}
    )
    exam_attempt_id: uuid.UUID | None = Field(
        default=None, foreign_key="exam_attempt.id", ondelete="CASCADE", index=True
    )
    last_agent_ok_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )  # type: ignore
    fraud_type: str = Field(max_length=32, index=True)
    # ground truth（scam|legit）；judge 之前絕不出現在任何 API response
    persona_role: str = Field(max_length=8)
    display_name: str = Field(max_length=64)
    avatar: str = Field(max_length=16)
    status: str = Field(default=ScenarioStatus.ACTIVE, max_length=16)
    conversation_history: list[dict] = Field(  # type: ignore
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    player_turns: int = Field(default=0)
    tactics_seen: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # G2:注入的 game_cases 素材(管線表,無 FK 約束——跨管理域引用);null = 純人格
    case_id: int | None = Field(default=None, sa_type=BigInteger())  # type: ignore
    # 經濟數值於建場時自 config 複製（比照 SwipeCard 自帶資料）
    stake_loss: int
    reward_win: int
    reward_legit: int
    penalty_misreport: int
    outcome: str | None = Field(default=None, max_length=16)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class QuizSession(SQLModel, table=True):
    """D 題組的一次性結算 token:發牌時建立、結算時標記 completed。

    防跨請求重放刷獎——同一 session 只能結算一次；結算只認發牌時鎖定的
    items 與逐題首次寫入的 answers（server-authoritative）。
    """

    __tablename__ = "quiz_session"
    # 每日訓練：同一人同一天只能有一份（一般題組的 daily_date 是 NULL，不受限）
    __table_args__ = (
        Index(
            "uq_quiz_session_user_daily",
            "user_id",
            "daily_date",
            unique=True,
            postgresql_where=text("daily_date IS NOT NULL"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    # 發牌時鎖定的 game_cases id(管線表,無 FK 約束——跨管理域引用)
    case_ids: list[int] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 發牌時生成的最小題目描述；正解仍於結算時從 game_cases 重新推導
    items: list[dict] = Field(  # type: ignore
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # 玩家第一次提交的原始答案；與不可變的發牌內容分開保存。
    answers: dict[str, object] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    completed: bool = Field(default=False)
    # 每日訓練的牌局才有值（台灣日期）；結算時據此加發完成獎勵並寫 daily_result
    daily_date: date | None = Field(default=None)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class SwipeSession(SQLModel, table=True):
    """滑卡的一次性牌局:發牌時建立、結算時標記 completed。

    理由同 QuizSession。原本結算直接吃前端送來的卡片與答案:同一批卡可以重送
    無限次刷獎勵、灌練習紀錄;/swipe/answer 又會先告訴你答案,等於能先查答案
    再交一份全對的。現在只認發牌時的卡片、每張卡第一次的作答(存在伺服器端),
    同一局只能結算一次。
    """

    __tablename__ = "swipe_session"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    # 發牌順序的 swipe_card id(字串)
    card_ids: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # {card_id: 第一次作答的快照}:guess、correct、is_scam、fraud_type、
    # weakness_tags、explanation。重送作答與結算都只讀快照,不再讀題庫,
    # 卡片之後被改或被刪,結果也和玩家當時看到的一樣。
    answers: dict[str, dict[str, Any]] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    completed: bool = Field(default=False)
    # 第一次結算的回應。重送結算時原樣回傳,不重新計分(之後卡片被改或刪也不影響)
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB))
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class CardProgress(SQLModel, table=True):
    """日常卡片流：每位玩家每張卡的間隔重複進度（`app/cards/srs.py`）。

    沒有這一列就是還沒見過。卡片本身在 `backend/content/cards/`，這裡只存代號。
    """

    __tablename__ = "card_progress"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    card_key: str = Field(primary_key=True, max_length=64)
    fraud_type: str = Field(max_length=32)
    source_key: str = Field(max_length=64)
    # 0 沒答過、1 剛答錯或第一次答對、越大越熟；到 3 算學會
    box: int = Field(default=0)
    due_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    seen_count: int = Field(default=0)
    correct_count: int = Field(default=0)
    last_answered_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class CardRound(SQLModel, table=True):
    """日常卡片流的一次性牌局，理由同 SwipeSession。

    只認發牌時的卡、每張卡第一次的作答（快照存在這裡），同一局只能結算一次。
    選項代號是用這一局的 id 算出來的（`app/cards/grading.py`），別局的代號對不上。
    """

    __tablename__ = "card_round"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    # 只練某一類時的 fraud_type；沒指定是 None
    topic: str | None = Field(default=None, max_length=32)
    card_keys: list[str] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    # {card_key: 第一次作答的快照}：ids、correct、正解代號、類型、話術、解說
    answers: dict[str, dict[str, Any]] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    completed: bool = Field(default=False)
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB))
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class DailyChallenge(SQLModel, table=True):
    """某一天所有人共用的每日訓練題目，當天第一個請求時產生。

    items 是結算用的題目描述（與 QuizSession.items 同格式），public_items 是發給
    前端的題目（選項順序也固定），所有人看到的完全一樣，排行榜才公平。
    """

    __tablename__ = "daily_challenge"

    day: date = Field(primary_key=True)
    case_ids: list[int] = Field(
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    items: list[dict] = Field(  # type: ignore
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    public_items: list[dict] = Field(  # type: ignore
        default=[], sa_column=Column(JSONB, nullable=False, server_default="[]")
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class DailyResult(SQLModel, table=True):
    """每日訓練的成績，一人一天一列；排行榜只讀這張表。"""

    __tablename__ = "daily_result"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    day: date = Field(primary_key=True, index=True)
    correct: int
    total: int
    # 從拿到題目到結算的秒數（伺服器計時），同分時用時短的排前面
    duration_seconds: int
    completed_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


# ── 檢測 ──────────────────────────────────────────────────


class ExamAttempt(SQLModel, table=True):
    """一次檢測的伺服器快照；題目正解與各關分數不直接序列化給玩家。"""

    __tablename__ = "exam_attempt"
    __table_args__ = (
        Index(
            "uq_exam_attempt_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        CheckConstraint(
            "mode IN ('comprehensive', 'specialized')", name="ck_exam_attempt_mode"
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'expired', 'abandoned', 'voided')",
            name="ck_exam_attempt_status",
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    mode: str = Field(max_length=16)
    # 題目與配分的版本（`app/exam/config.py` 的 VERSIONS）；改版前的卷都是 1
    version: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    fraud_type: str | None = Field(default=None, max_length=32)
    status: str = Field(default="active", max_length=16)
    stage: str = Field(default="pretest", max_length=16)
    items: dict[str, list[dict[str, Any]]] = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False)
    )
    answers: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False)
    )
    scenario_ids: list[str] = Field(
        default_factory=list, sa_column=Column(JSONB, nullable=False)
    )
    stage_scores: dict[str, float] = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False)
    )
    total_score: float = 0.0
    passed: bool = False
    pretest_by_type: dict[str, int] = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False)
    )
    missed_tactics: list[str] = Field(
        default_factory=list, sa_column=Column(JSONB, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )  # type: ignore
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    completed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    ai_error_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    counted: bool = True


class ExamBadge(SQLModel, table=True):
    __tablename__ = "exam_badge"
    __table_args__ = (
        Index(
            "uq_exam_badge_type",
            "user_id",
            "kind",
            "fraud_type",
            unique=True,
            postgresql_where=text("kind = 'type'"),
        ),
        Index(
            "uq_exam_badge_comprehensive",
            "user_id",
            unique=True,
            postgresql_where=text("kind = 'comprehensive'"),
        ),
        CheckConstraint(
            "(kind = 'type' AND fraud_type IS NOT NULL) OR (kind = 'comprehensive' AND fraud_type IS NULL)",
            name="ck_exam_badge_kind",
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    kind: str = Field(max_length=16)
    fraud_type: str | None = Field(default=None, max_length=32)
    tested_type: str | None = Field(default=None, max_length=32)
    first_passed_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    last_passed_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    last_score: float
    last_attempt_id: uuid.UUID = Field(
        foreign_key="exam_attempt.id", ondelete="CASCADE"
    )
    is_public: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    public_slug: str | None = Field(default=None, max_length=64, unique=True)


class TeamComment(SQLModel, table=True):
    """團隊題庫每一題底下的討論。題目用 (類別, 代號) 指認，不綁題庫的流水號。"""

    __tablename__ = "team_comment"
    __table_args__ = (Index("ix_team_comment_item", "item_kind", "item_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    item_kind: str = Field(max_length=16)
    item_key: str = Field(max_length=128)
    body: str = Field(max_length=1000)
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )  # type: ignore


class UserIdentity(SQLModel, table=True):
    """第三方登入(Google、LINE)的帳號對應。用供應商給的使用者代號對,不用 email。"""

    __tablename__ = "user_identity"
    __table_args__ = (
        UniqueConstraint(
            "provider", "subject", name="uq_user_identity_provider_subject"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    provider: str = Field(max_length=16)
    subject: str = Field(max_length=255)
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )  # type: ignore


class TrialSurvey(SQLModel, table=True):
    """試測問卷，一人一份。開始時間由伺服器記，交卷時算作答秒數。

    題目定義在 `app/trial/survey.py`，這裡只存答案。
    """

    __tablename__ = "trial_survey"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    answers: dict[str, Any] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    started_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )  # type: ignore
    submitted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    duration_seconds: float | None = Field(default=None)
    attention_ok: bool | None = Field(default=None)
    # 開始作答時的判定條件（做過檢測、練過哪幾種…），送出時照這份決定題目；舊列沒有
    context: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB))


class UserOnboarding(SQLModel, table=True):
    """新手導覽與新手任務：導覽看完（或跳過）、看過商店、領過獎勵的時間。"""

    __tablename__ = "user_onboarding"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE"
    )
    tour_done_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    shop_visited_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    reward_claimed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class Classroom(SQLModel, table=True):
    """老師的班級。學生掃 QR（token）或輸入代碼（code）加入；停止加入不影響已加入的人。"""

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=100)
    teacher_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    token: str = Field(max_length=64, unique=True, index=True)
    code: str = Field(max_length=6, unique=True, index=True)
    is_open: bool = Field(default=True, sa_column_kwargs={"server_default": "true"})
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class ClassMember(SQLModel, table=True):
    """班級成員。學號、名字由學生填來認領，只給該班老師與管理員看。"""

    __tablename__ = "class_member"

    classroom_id: uuid.UUID = Field(
        foreign_key="classroom.id", primary_key=True, ondelete="CASCADE"
    )
    user_id: uuid.UUID = Field(
        foreign_key="user.id", primary_key=True, ondelete="CASCADE", index=True
    )
    student_number: str | None = Field(default=None, max_length=32)
    student_name: str | None = Field(default=None, max_length=50)
    joined_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class ClassAssignment(SQLModel, table=True):
    """老師出的作業。進度不存，從檢測、練習、前測紀錄即時算（app/classroom/progress.py）。"""

    __tablename__ = "class_assignment"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    classroom_id: uuid.UUID = Field(
        foreign_key="classroom.id", ondelete="CASCADE", index=True
    )
    # comprehensive／specialized／practice／pretest
    kind: str = Field(max_length=16)
    title: str = Field(max_length=100)
    params: dict[str, Any] = Field(
        default={}, sa_column=Column(JSONB, nullable=False, server_default="{}")
    )
    due_at: datetime = Field(sa_type=DateTime(timezone=True))  # type: ignore
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


# Register progression tables into SQLModel metadata
# Register estate (放置經營) tables into SQLModel metadata
from app.estate.models import (  # noqa: E402, F401
    AssetTransfer,
    EstateIndustry,
    PlayerEstate,
)

# 訊息分頁（新版情境對抗）的資料表
from app.inbox.models import InboxEvent, PushSubscription  # noqa: E402, F401
from app.progression.models import (  # noqa: E402, F401
    CollectionGrowth,
    CompetitionEntry,
    CompetitionSeason,
    EquipmentDefinition,
    EquipmentLoadout,
    GrowthMilestoneClaim,
    LoadoutPreset,
    PlayerCollectible,
    PlayerEquipment,
    PlayerGrowth,
    PlayerShowcase,
    PlayerUnlock,
    ProgressionLedger,
    RewardContext,
    RewardReceipt,
    SeasonAward,
    SeasonFinalRow,
)
