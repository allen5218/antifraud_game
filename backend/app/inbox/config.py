"""訊息事件的數值設定（集中一處，調平衡只改這裡）。"""

from datetime import timedelta
from fractions import Fraction

# ── 排程 ──────────────────────────────────────────────
EVENTS_PER_DAY = (1, 2, 3)
"""一天幾則（台灣日期），平均抽。"""
SCAM_RATIO = 0.5
ROLE_BALANCE_WINDOW = 20
"""看最近幾則來平衡詐騙與正當，讓長期接近各半。"""
ROLE_BALANCE_STEP = 0.1
ROLE_PROB_RANGE = (0.25, 0.75)
FIRST_DELAY = (timedelta(minutes=1), timedelta(minutes=6))
"""當天第一則：玩家開始玩之後幾分鐘內就來，讓人在遊玩中收到。"""
NEXT_GAP = timedelta(minutes=30)
"""後面幾則至少隔多久。"""
DAY_END_HOUR = 22
"""台灣時間幾點以後不排新的（太晚還來的就排進接下來兩小時）。"""
LATE_SPAN = timedelta(hours=2)
MAX_OPEN = 3
"""同時進行中的事件上限，滿了今天就不再排。"""
RECENT_SCRIPTS = 60
"""最近幾則用過的劇本不重抽（用完了才重來）。"""
RECENT_PERSONAS = 3
ACTIVE_DAYS = 3
"""背景排程只排最近幾天玩過的人（開了推播的玩家）。"""

# ── 對話 ──────────────────────────────────────────────
MAX_TURNS = 10
"""玩家最多回幾則（按動作卡也算一次）。"""
UNTOUCHED_CLOSE = timedelta(hours=24)
"""送達後玩家完全沒動作，多久後自動結束（對方會等你回）。"""
IDLE_CLOSE = timedelta(hours=2)
"""聊過之後多久沒動作就自動結束。"""

# ── 動作卡效果 ────────────────────────────────────────
SECRET_DRAIN_RATIO = 0.6
"""給了驗證碼或卡片資料，對方能從帳戶轉走多少比例的現金。"""
DEFAULT_ASK_RATIO = 0.2
"""AI 沒寫金額時，付款卡用現金的多少比例。"""
REFUND_CAP_RATIO = 0.03
REFUND_CAP_MIN = 2000
REFUND_DEFAULT = 500
RENT_HOURS = 24
"""租給真房客：那一間一天的租金（照放置經營現在的產量）。"""
RENT_MIN = 500
SELL_PREMIUM = 0.15
"""正當買家出合理價，比牌價多一點（跟急著變賣的六成比起來就是好處）。"""
DEAL_GAIN = 0.3
"""正當的付款（補繳、真的買東西）結束時拿回的價值，比付出去的多三成。"""
INVEST_RETURN = (-0.25, 0.45)
"""正當投資商品的報酬，有漲有跌，平均賺一成。"""

# ── 165 追回（像警示帳戶凍結）──────────────────────────
RECOVERY_STEPS = (
    (timedelta(minutes=10), Fraction(4, 5)),
    (timedelta(minutes=30), Fraction(1, 2)),
    (timedelta(hours=2), Fraction(1, 5)),
)
"""從被騙到打 165 隔多久 → 追回幾成。超過最後一段就拿不回來。"""
PROPERTY_FREEZE = timedelta(minutes=30)
"""房子過戶後多久內報案，還來得及把過戶擋下來。"""

# ── 獎勵（走 economy.service）──────────────────────────
XP_BY_OUTCOME = {
    "reported": 15,
    "ignored": 10,
    "deal": 12,
}

# ── 我的手機 ──────────────────────────────────────────
PHONE_PLACES = (
    "來電紀錄",
    "通訊錄",
    "瀏覽器",
    "銀行",
    "購物",
    "錢包",
    "新聞",
    "165",
    "對話",
)
CLUES_PLACED = 2
# 沒放線索的地方照常顯示平常的內容，不標「這是線索」
PLACE_DEFAULTS = {
    "來電紀錄": "最近的來電都是平常會打來的號碼，沒看到跟這件事有關的紀錄。",
    "通訊錄": "翻了一下通訊錄，沒有人知道這件事。",
    "瀏覽器": "搜尋了一下，沒找到跟這件事有關的消息。",
    "銀行": "帳戶和卡片都正常，最近的交易都是自己做的。",
    "購物": "最近的訂單都已經收到了，沒有異常。",
    "錢包": "錢包裡只有平常用的卡和幾張發票。",
    "新聞": "今天的新聞沒有提到這件事。",
    "165": "165 的人說：不確定的事先停下來，用自己查到的官方電話問清楚再決定。",
    "對話": "把對方傳的東西點開放大看了一遍，看不出什麼特別的。",
}
ASK_THEM_LABEL = "用對方給的方式問"
ASK_THEM_LEGIT = "對方給的聯絡方式：接起來的人說，就是他們沒錯，請你放心。"
