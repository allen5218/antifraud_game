# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> 本檔案以繁體中文撰寫，與專案內註解／文件慣例一致。

## 套件管理：一律使用 uv，禁用 pip

本專案是 **uv workspace**（根 `pyproject.toml` 的 `[tool.uv.workspace]`、`uv.lock` 在 repo 根目錄、pre-commit hooks 全部透過 `uv run` 執行）。所有 Python 相關操作都要走 uv，**不要使用 `pip` / `pip install` / `python -m venv`**：

| 目的 | 指令 |
|------|------|
| 安裝/同步依賴 | `uv sync`（在 repo 根或 `backend/` 皆可） |
| 新增依賴 | `uv add <套件>`（會自動更新 `backend/pyproject.toml` 與根 `uv.lock`） |
| 升級單一套件 | `uv lock --upgrade-package <套件>` 後 `uv sync` |
| 執行任何 Python 指令 | `uv run <command>`（例：`uv run pytest`、`uv run alembic ...`、`uv run python ...`） |

依賴宣告在 `backend/pyproject.toml`，但 lockfile 與虛擬環境在 repo 根（`.venv/`）。修改依賴後務必把更新後的 `uv.lock` 一併提交。

> 注意：專案安裝的是**完整版 `pydantic-ai`**，已內建所有 AI 供應商。**不要**加 provider extra（如 `pydantic-ai[google]`）——完整版套件沒有這些 extra，會出現 resolve 警告。

## 常用指令

所有指令預設從 repo 根目錄執行；標註 `cd backend` 者需切到後端目錄。

### 後端（Python / FastAPI）
```bash
cd backend && uv run fastapi dev app/main.py   # 本地啟動後端（需 DB 已起）
cd backend && bash scripts/lint.sh             # mypy + ruff check + ruff format --check
cd backend && bash scripts/format.sh           # ruff 自動修正 + 格式化
cd backend && uv run mypy app                   # 僅型別檢查（strict 模式）
```

### 測試
```bash
cd backend && uv run pytest tests/                               # 全部測試（需 DB）
cd backend && uv run pytest tests/unit/ -v                       # 僅單元測試（免 DB、免網路、免 API 金鑰）
cd backend && uv run pytest tests/unit/test_scenario_agent.py -v  # 單一測試檔
cd backend && bash scripts/test.sh                               # 含 coverage 報表（產出 htmlcov/）
```

- `tests/conftest.py` 的 session-scope autouse fixture 會呼叫 `init_db()`，因此**預設需要 DB**。
- `tests/unit/conftest.py` 覆寫該 fixture 為 `yield None`，所以 `tests/unit/` 免 DB；其中 `test_scenario_agent.py` 以 `pydantic_ai.models.test.TestModel` 取代真實模型。
- `tests/api/conftest.py` 額外以原生 SQL 建立 `game_cases` 表並灌測試資料——**該 DDL 必須與 data_pipeline 的 `ensure_game_cases_schema()` 保持同步**（Alembic 不管這張表，見「資料邊界」）。

### 前端（以 bun 管理，非 npm）
```bash
bun run dev          # 前端開發伺服器（http://localhost:5173）
bun run lint         # Biome
bun run test         # Playwright E2E
bun run test:unit    # bun test
```

### 全套 Docker 環境
```bash
docker compose watch          # 啟動 backend / frontend / mailcatcher
docker compose logs backend   # 看單一服務 log
```
URL：後端 `:8000`（Swagger 在 `/docs`）、前端 `:5173`、mailcatcher `:1080`。

- **compose 內沒有 `db` service**，DB 走本機 Supabase（pooler 預設 `:54323`，見 `.env.example` 的 `POSTGRES_PORT`）。
- `docker compose watch` **只有 `backend` 設定了 `develop.watch`**；前端不熱重載，開發前端請用 `bun run dev`。

### 資料庫遷移（Alembic）
```bash
cd backend && uv run alembic revision --autogenerate -m "描述"   # 僅開發環境
cd backend && uv run alembic upgrade head                        # 套用遷移
```
容器啟動時 `backend/scripts/prestart.sh` 會自動 `alembic upgrade head`，並執行 `app/initial_data.py` → `init_db()`。

### 前端 API 客戶端生成（重要）
修改後端 API／schema 後，必須重新生成前端 TypeScript SDK，否則前端型別會過期：
```bash
bash scripts/generate-client.sh   # uv 匯出 OpenAPI → bun 生成 frontend/src/client
```
pre-commit 有 `generate-frontend-sdk` hook，當 `backend/` 變更時會自動觸發。

## 架構總覽

單一 repo 內含兩個應用，建立在 [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) 之上，**反詐騙遊戲是疊加在 template 上的領域層**：

- `backend/` — FastAPI · Python ≥3.10（實跑 3.13）· SQLModel · Alembic（uv workspace 成員）
- `frontend/` — React 19 · TypeScript · TanStack Router/Query · Tailwind v4 · shadcn/ui（bun workspace）

前端有**兩套殼並存**：`_shell.tsx`（玩家實際走的流程：一般模式的首頁是 Lingvist 式練習首頁 `components/learn/LearnHome.tsx`，手機底部四個分頁練習／訊息／經營／我的（`components/shell/tabs.ts`、`TabBar.tsx`，只在四個分頁本身出現），分頁「經營」（`/room`）是放置經營，房間場景 `components/room/` 是經營頁的「我的家」（新手導覽也在房間）；50 歲以上的年長者介面做好前，年長者的首頁仍是房間、沒有底部分頁；其他頁用頁首的「回首頁」返回；桌機左側 NavRail 是同一份分頁，下面列出和房間漢堡選單同一份 `menuItems`）與 `_layout.tsx`（template 遺留的 sidebar，掛著 admin / items / settings）。

### 前端慣例

- **介面不用表情符號。** 文字旁的小圖示用 lucide（與頁首的 coin／flame／star 一致）；圖片用 `public/assets/` 的插圖（Codex 內建生圖產生，暖色手繪的可愛居家畫風，WebP）：`room/<0～6>/`（房間外觀跟著擁有的最高房產；每間是一整張 941×1672 畫好家具的房間圖 `bg.webp`，加上從同一張圖剪下的書櫃、月曆、信件架、電視、手機，位置在 `components/room/roomArtLayout.ts`）、`mascot/<動物>/{base,point,cheer,think}`（512px，預設柴犬，商店可買其他動物；房間裡的姿勢由 `room/logic.ts` 的 `mascotPose` 依狀態決定）、`badge/`、`property/`、`avatar/`（情境頭貼，代號 `<類型>-1..3`）、`outcome/`（情境結局）、`misc/`（後五類 256px）。聊天內容裡角色打的表情符號是模擬真實對話，不算。
- **日常卡片插圖**（`components/cards/`）：固定班底拼畫面，不每題各畫一張。`public/assets/cast/` 的場景、角色（10 人 × 5 種姿勢）、道具都是 `frontend/scripts/cast/` 用程式畫的二頭身向量圖（不是 AI 生圖），**不要手改 SVG**，改程式後 `cd frontend && bun scripts/cast/build.ts` 重新產生。id 清單只在 `cardArtManifest.ts`（題庫 `art` 欄位共用，不改名；`CAST_LOOKS` 寫了每個角色的性別外觀，題目文字要對得上）。`CardArt` 吃 `{scene, cast, props, pose}`：`pose` 只套主角，`"grandma:worried"` 個別指定；清單外的 id 略過。插圖用固定暖色，不跟深色模式換色（使用者之後要拿掉深色模式）。
- **首頁資料**：`GET /home/summary`（`api/routes/home.py`）唯讀彙整房間要的狀態（房間階段、吉祥物、前測、收件匣、每日訓練、檢測、補考、練習重點、徽章），不建立任何牌局。前端 `useHomeSummary` 每次回到房間都重讀；狀態在房間裡就改變的（放棄檢測、買賣房產）要另外讓 `HOME_SUMMARY_KEY` 重讀。
- **出生年與年長者模式**（`backend/app/core/age.py`、`components/shell/BirthYearGate.tsx`、`lib/birthYear.ts`）：註冊表單必填出生年（民國、西元都收，前端換成西元）；訪客、LINE／Google、舊帳號沒有出生年，進 `_shell` 先被蓋住問一次（`POST /users/me/birth-year`，只能填一次，換年份回 400 `birth_year_locked`，填錯由管理員改）。依台灣日期算今年幾歲，50 歲以上 `UserPublic.elder_mode` 為 true，兩種模式都不能切換。E2E 建的帳號預設 1990（`private.py`），共用管理員在 `auth.setup.ts` 填好。
- **新手導覽與新手任務**（`components/room/tour.ts`、`OnboardingTour.tsx`、`StarterTasksCard.tsx`，後端 `app/onboarding/service.py`、`api/routes/onboarding.py`、表 `user_onboarding`）：還沒玩過任何東西（沒有入門前測、練習作答、檢測）又沒看過導覽的帳號，進房間先看十一步導覽（`HomeSummary.tour_pending`）：畫面變暗一次亮一件（家具、頁首的錢、頁首的經營（只講一句，細節在經營頁的玩法說明）、購物、選單），結尾帶試測帳號去綜合檢測、其他帳號去入門前測；看完或跳過 `POST /onboarding/tour`。選單與側欄「重看導覽」用 `/?tour=1`。試測帳號交完問卷（導覽上線前就交卷的也算）、其他帳號看過導覽又做完入門前測，房間右下角出現新手任務（卡片寬度抓房間 53% 扣邊距，手機上不蓋到電視；獎勵數字 `reward_cash／reward_xp` 由後端給）（`HomeSummary.starter_tasks`：滑卡、訊息判讀（不含每日訓練）、練習情境各完成一輪、進過商店（商店頁打 `POST /onboarding/shop`）），四項完成 `POST /onboarding/claim` 領 500 元與 100 經驗值，鎖列只發一次。
- **房間舞台**（`components/room/stage.ts`、`RoomStage.tsx`）：房間圖與圖層在固定大小的世界裡一起縮放，最寬 3:4（平板直放）到最長 9:21（長手機）都鋪滿畫面；更寬的畫面把中央核心完整放進來、兩側露出底色。**可以點的東西在最窄的畫面也要看得到**：手機完整落在核心裡，其他家具中心在核心裡、至少七成面積看得到（`roomArt.test.ts` 會擋）。可點的家具是從同一張房間圖剪下來疊回原位的圖層（一定對齊），墊一份在底下做呼吸光（`index.css` 的 `.room-glow`，只動透明度）；不要另外畫家具再貼到背景上（透視與落地會對不上）。有數量的顯示紅色數字、只是「有新的」顯示紅點（`logic.ts` 的 `roomBadges`）。每件可點家具下緣常駐模式名稱標籤（`RoomStage` 的 `room-label-<id>`，文字取 `hotspotLinks.ts`，跨在點擊範圍下緣，所以跟著留在畫面內）。桌機滑鼠移到可點的家具會出現「物件・模式：狀態」提示（`logic.ts` 的 `roomHints`，狀態和選單同一份；Tailwind 的 hover 只在有滑鼠的裝置生效）。家具上不放圖示泡泡，要去哪裡靠呼吸光（推薦的那件比較快）、紅色標記與選單。點擊範圍與標記放在舞台外一層，用換算後的位置擺，不跟著縮小，物件被裁到一點時會移回畫面內。房間圖在 `antifraud_video` 生成：兩房公寓（`gen_rooms_from_collage.py`）當構圖，其他六間照它換裝潢（`gen_rooms_restyle.py`）；`cut_room_layers.py` 沿墨線剪圖層並重寫 `roomArtLayout.ts`。
- **換頁要先載入**：正式環境從台灣連線每個請求往返要零點幾秒到一秒，點下去才抓資料會很遲鈍。查詢設定用 `queryOptions` 匯出（例：`economyMeQuery`），頁面路由的 `loader` 用 `lib/prefetch.ts` 的 `warmQueries` 先抓（不等結果）；路由 context 帶 `queryClient`、`defaultPreload: "intent"`，房間圖出現後會先載入各入口頁。**loader 只能做唯讀查詢**，會建立牌局或開始計時的 API（例：`/daily/today`）不要放進 loader。
- **PWA**（`vite-plugin-pwa`，`vite.config.ts`）：App 殼預快取、`/assets/` 圖片先用快取再背景更新、API 不經過 service worker。新版本由玩家按「重新整理」套用（`components/Common/UpdatePrompt.tsx`），不自動重載。Playwright 設定封鎖 service worker。
- **顏色只用主題 token**（`scam`／`legit`／`warning`／`primary`／`surface-2`／`surface-3`／`muted`…，定義在 `src/index.css`）。不要寫死 `bg-green-50`、`text-red-600`、`bg-white` 這類淺色，深色模式下會變成突兀的亮塊。遮罩層的 `bg-black/50` 例外。
- **文案用白話中文**，不夾英文、不用破折號與 AI 腔；template 帳號 API 回的英文錯誤訊息在 `src/utils.ts` 的 `BACKEND_MESSAGES` 翻譯。
- 詐騙類型的中文名只用 `src/lib/fraudTypes.ts`（與後端 `app/core/fraud_types.py` 一致）。

## 三種玩法，三種形態（理解本專案的關鍵）

**AI 只負責兩件事：扮演情境對抗裡的角色，以及在背景分析作答紀錄、調整出題比例。對錯永遠由規則判定，AI 不出題、不判分。**
題組、滑卡、前測的發牌與判定都沒有 LLM 呼叫（分析器見下方「練習重點」）。

### 1. 題組 quiz／滑卡 swipe — 判定純資料庫比對，無 AI

- `backend/app/core/cases.py` — `game_cases` 的**唯一讀取層**。以原生 SQL 查詢，刻意不入 SQLModel / Alembic（見「資料邊界」）。
- `backend/app/api/routes/quick.py` — 六個端點。`quiz_deck` 發牌時建立一次性的 `QuizSession`（鎖定 `case_ids`）；`quiz_complete` 以 `SELECT … FOR UPDATE` 鎖住它，且只認發牌時那批 case，防止重放刷分。
- 判定純比對 `guess_is_scam == case.is_scam`，全檔沒有任何 `pydantic_ai` import。
- swipe 讀 `swipe_card` 表，結構同構、獎勵係數較低。
- 滑卡也有一次性牌局 `SwipeSession`（原本直接吃前端送的答案，可以重送刷獎勵）：
  - `swipe_deck` 記下發出的卡。
  - `swipe_answer` 只接受這一局的卡，第一次作答存成快照（對錯、類型、話術、解說）；重送同樣答案回傳快照，換答案 400。
  - `swipe_complete` 鎖住該局，只讀快照計分，發獎與存結果（`result`）同一個 commit；重送結算原樣回傳 `result`，不會再發獎。
- 兩者發牌都照「練習重點」的比例偏重玩家最弱的類型。

### 2. 情境模擬 scenario — 三層：確定性規則 / LLM / 編排

1. **`backend/app/scenario/manager.py`** — 純函式、**不碰 DB** 的規則層：裁決（`resolve_judgment`）、獎懲、回合上限、揭曉卡 flags。
   **真相來自 `ScenarioSession.persona_role`，絕不由 LLM 判定。** 這層完全可單元測試。
2. **`backend/app/scenario/agent.py`** — Pydantic AI Agent，模型字串 `"google:gemini-3.8-flash"`（思考等級 low，`GoogleModelSettings.google_thinking_config`），`output_type=ScenarioReply`，`defer_model_check=True`（換 provider 不會在 import 期報錯）。唯一 LLM 入口是 `generate_reply()`。
3. **`backend/app/api/routes/scenario.py`** — 編排層。`POST /scenario/{id}/message` 呼叫 LLM，失敗回 502 且**不寫入、不扣回合**；`POST /scenario/{id}/judge` 是確定性裁決，不呼叫 LLM。

對話歷史存在 `ScenarioSession.conversation_history`（JSON list），`role` 為 `"npc"` / `"player"`。
設定集中在 `backend/app/scenario/config.py`：`MAX_TURNS=10`、`SCENARIO_DAILY_LIMIT_PER_TYPE=3`（練習重點那一類 `SCENARIO_DAILY_LIMIT_FOCUS=5`）、`SCAM_RATIO=0.5`。

舊的練習情境（收件匣、每日上限）已由下面的「訊息分頁」取代：前端 `/scenarios` 轉到 `/messages`，後端 `/scenario/inbox|new|judge` 前端不再呼叫；`ScenarioSession` 與 `/scenario/{id}`、`/message` 留給檢測的情境關。

### 訊息分頁（2026-11 改版）— agent 找上門，結果看玩家按的動作卡

`backend/app/inbox/`（路由 `api/routes/inbox.py`，前端 `components/inbox/`、`/messages`、`/messages/$eventId`）。
- **內容**：`backend/content/scenarios/` 的劇本 150、人格 20（格式見該資料夾 README），程式第一次用到才讀（`inbox/content.py`）。劇本與人格各自隨機抽。
- **排程**（`schedule.py`，純函式）：每位玩家一天 1～3 則（台灣日期），第一則在開始玩之後幾分鐘內，詐騙與正當看最近 20 則平衡成各半；練習重點那一類比較常出、年長者只出 `elder_ok`、`legit-other-011` 要報過案才出。玩家打開訊息分頁或分頁紅點每分鐘輪詢（`GET /inbox/unread`）時補排程、送達、結束閒置（`service.housekeeping`）。
- **AI**（`inbox/agent.py`）：Gemini 拿劇本、人格、玩家名字，財產用工具函式 `view_player_assets` 唯讀（只有現金與房產，房產用 P1、P2 代號）。AI 只能在 `offer` 填劇本允許的動作與金額、房產代號，**卡片文字由程式產生**（`rules.card_label`），兩種角色同一種格式。
- **規則層**（`rules.py`，純函式、免 DB 測試）：真相是劇本的 `role`。流出（付錢、交房、給驗證碼或卡片）按下就發生；流入（退款、房租、成交價、投資漲跌）**等對話結束才入帳**，否則看現金變化就知道答案。按成交卡不會馬上揭曉；結束只有打 165、封鎖、閒置（沒動過 24 小時、聊過後 2 小時）。165 追回看被騙後多久報（10 分鐘八成、30 分鐘五成、2 小時兩成），房子 30 分鐘內可擋下過戶。起家雅房不會被拿走（放置經營的 `transferable`）。`sell_property` 在劇本沒盯上房產時是賣東西。
- **結算**：詐騙什麼都沒按算對（不理也算對），正當成交才算對；看過才寫 `practice_answer`（`mode="scenario"`，`other` 類不寫），有互動才算連續天數，經驗值走 `economy.service`。揭曉卡列出破綻或可信的地方、話術、「我的手機」藏的線索有沒有看到。
- **財產**：用放置經營的介面（`economy/service.py`）。`asset_snapshot()` 給 AI 看（一次一間，代號 `property:<tier_id>`）；詐騙拿走錢或房子用 `transfer_asset()`（防重送鍵 `inbox:<事件>:<卡>`），165 用 `recover_transfer()` 照比例還；賣給真買家也用 `transfer_asset()` 讓那間離開。正當的好處結束時用 `estate.service.credit()` 入帳（算進歷來租金與信譽），房租是那一間一天的產量；年長者沒有經營，只有錢的卡。讀財產會鎖玩家並結算租金，路由組完 AI 要的資料就先 commit，不要拿著鎖等 AI。
- **推播**：PWA Web Push（`inbox/push.py`，VAPID 金鑰沒設就不推），service worker 用 `public/push-sw.js`（`vite.config.ts` 的 `importScripts`）。背景程式 `python -m app.inbox.worker --watch`（正式環境 `deploy/compose.prod.yml` 的 `inbox-worker`）到時間送達並推播。產生金鑰：`cd backend && uv run python -m app.inbox.push --gen-keys`。本機與管理員可用 `POST /inbox/trigger` 馬上來一則。

### 日常卡片流（2026-11 改版）— 一次一張卡、間隔重複，一樣無 AI

`backend/app/cards/`、`api/routes/cards.py`，前端 `/learn`（`components/cards/`）。會逐步取代滑卡、訊息判讀、每日訓練。
- 題庫是資料檔 `backend/content/cards/*.jsonl`（816 張，`tests/unit/test_content_cards.py` 守門），程式第一次用到才讀、留在記憶體，**改題庫要重啟後端**；映像要 `COPY ./backend/content`。只出 `pool='practice'`，年長者只出 `elder_ok`。
- 出題時選項、句子、配對、步驟都換成「這一局才有效」的代號（伺服器金鑰的 HMAC，`grading.py`），前端看不出哪個是正解；判斷題固定「是詐騙」在左。
- 牌局 `card_round` 照 `SwipeSession` 的防重送做法：只認發出去的卡、每張第一次的答案存快照，重送同答案回快照、換答案 400，結算只發一次。
- 間隔重複 `card_progress`（Leitner，`srs.py`）：答對升一盒、間隔 1／3／7／14／30 天，答錯回第一盒隔天再出，第三盒算學會；「學會幾招」以原料句 `source_key` 計。發牌 `deal.py`：到期複習 → 新卡（練習重點比例、簡單的先出）→ 提早練，**同一句原料變出來的卡不會同一輪**。一般一輪 8 張、每日目標 20；年長者 3 張、目標 6。
- 結算走 `economy.service` 與信譽倍率（`source_kind="card"`），另外讓放置經營加速（`estate.service.practice_boost`），作答寫 `practice_answer`（`mode="card"`，共通類 `general` 不寫）。

### 每日訓練與排行榜（Lv.5 解鎖）— 題組的變形，一樣無 AI

`backend/app/daily/`。**每日訓練是「所有人同一份題目」的題組**：
- 台灣日期（固定 UTC+8，`daily/dates.py` 的 `taipei_today()`）當天第一個請求時，用 `quick.build_quiz_deck`（10 題、不限難度、**不套練習重點**）產生題目存進 `daily_challenge`，之後所有人讀同一份。
- 每人每天一個 `QuizSession(daily_date=今天)`（部分唯一索引擋重複），作答與結算沿用 `/quick/quiz/answer`、`/quick/quiz/complete`；結算時 `daily_date` 有值就加發完成獎勵並寫 `daily_result`（答對、用時）。
- `GET /daily/today` 第一次呼叫才建立牌局並開始計時，**首頁不要呼叫它**。
- 排行榜 `GET /leaderboard?period=today|week` 只讀 `daily_result`；名字是 `user.nickname`，沒設定顯示 `玩家 #NNNN`（`daily/names.py`，暱稱擋 email、網址、LINE、連續數字）。
- 等級不足回 **400** `level_required`，不要用 403：前端 `main.tsx` 收到 401／403 會直接登出。

**連續天數**：題組、滑卡、情境對抗結算時呼叫 `economy.service.touch_streak()`（同日不變、昨天有練 +1、中斷重設 1）。

### 3. economy — 唯一入口原則

`backend/app/economy/service.py` 的 `adjust_cash()` / `add_xp()` 是變更 `User.cash` / `User.xp` 的**唯一入口**。任何新玩法要發獎勵都必須經過它們，不要直接改欄位。

> `score`（`user_score`，積分等級）與 `economy`（`xp`，經濟等級）是**兩套不同的等級體系**，別混用。

### 放置經營與兩週競技（`backend/app/estate/`、`backend/app/progression/`）— 練習之外的收入，不碰判分

2026-11 把舊養成（核心等級、配裝、鍛造能量、圖紙）重做成像 AdVenture Capitalist 的放置經營。**規則與數值只在 `estate/config.py`**，純計算在 `estate/engine.py`（免 DB 測試 `tests/unit/test_estate_engine.py`），資料庫操作在 `estate/service.py`，路由 `api/routes/estate.py`，表 `player_estate`／`estate_industry`／`asset_transfer`。
- 六種產業就是原本六種房產（`property_tier` id 1～6）：雅房對共通類（165、查證），套房、兩房、三房、別墅、豪宅各對一類詐騙。每種有自己的收租秒數，同一種買到 25／50／100／200／300／400 間產量各翻倍；對應那一類累積答對 25／50／100／200／400 題也各翻倍（五類看 `practice_answer`，共通類看 `card_progress`）。人人有一間起家雅房，不能被轉走。
- 吉祥物當經理（`estate_industry.manager_item_id`，一隻只管一種）：有經理自動收租、離線最多收 24 小時；沒經理收完一次就停在「收租」。結算是懶惰的：`load_state` 先鎖 User 再把經理該收的入帳，**任何經營操作都要先 `load_state`**。
- 升級卡（舊配裝工具換來的）每張讓一種產業翻倍、搬家不會不見；搬家換信譽（舊核心等級換來的）：房產回一間雅房、錢回 1,000，信譽 = floor(sqrt(歷來租金 ÷ 100 萬)) − 已拿。每點信譽讓所有收入多 2%，**練習拿的錢也乘**：發牌時 `create_reward_context` 鎖定信譽，`settle_reward` 只發差額（舊的養成經驗、能量、核心升級都拿掉了）。
- 卡片練習結算（`/cards/rounds/{id}/complete`）另外呼叫 `practice_boost`：每答對一張，所有產業照現在的產量多賺 20 分鐘，`ProgressionLedger` 的 `estate_boost:` 鍵防重送。錢只能靠答題加速，不做花真錢的東西。
- 買房帶 `expected_owned`、買升級卡帶 `expected_level`、搬家帶 `expected_moves`，對不上回 409，重送不會多買。
- **舊資料換算**（`estate/legacy.py`）：玩家第一次碰到經營時做一次（`player_estate` 那一列存在就代表換算過），原則是不虧：房產照間數、工具幾階給幾張升級卡、核心等級＋吉祥物等級換成倍率不低於原本的信譽、剩下的能量與圖紙換信譽、收藏升級花的錢退回。舊表（`player_growth`、`player_equipment` 等）只剩換算時讀，沒有程式再寫。
- 年長者（`elder_mode`）沒有經營：`GET /estate` 回一間房子＋存款，變更回 400 `elder_mode`，練習不加速。
- **給 agent 情境對抗的財產介面在 `economy/service.py`**：`asset_snapshot`（一般模式的錢叫現金、年長者叫存款，都是 `User.cash`；房產列出間數、價值、可轉走幾間）、`transfer_asset`（被騙走：錢給多少沒多少、房產過戶幾間，`idempotency_key` 防重送）、`recover_transfer`（165 照比例追回，一筆一次）。都不 commit。
- **金額是 NUMERIC(78,0)**（`models.SqlBigInt`，Python 端是 int）。API 用 `schemas.DecimalStr`：在 JavaScript 安全整數（2^53-1）內回 JSON 數字（舊版 PWA 照常可用），超過才回十進位字串；前端一律經 `utils/money.ts` 的 `parseBigIntSafe`／`formatMoney` 用 BigInt 算。餘額超過安全整數時，沒帶 `X-ScamGym-Client-Version: 2` 的舊畫面會收到 426 要求重新整理（`deps.get_current_user`）。
- 兩週一期的競技榜（正確率、速度、養成），到期由 `season-worker`（`python -m app.progression.close_seasons --watch`，映像裡直接用 `python`，不要用 `uv run`（映像沒有 uv 專案環境，會找不到套件），正式環境在 `deploy/compose.prod.yml`）凍結名次、發獎。回滾到沒有這支程式的舊版映像時，這個服務會一直重啟，回滾後用 `docker compose -f deploy/compose.prod.yml --project-directory . stop season-worker` 停掉。
- 賽季獎改發信譽（`estate/config.SEASON_REPUTATION`），獎盃、稱號、吉祥物外觀照舊；養成競技積分 = floor(1000 × 答對比例) × 開局鎖定的信譽倍率。
- 前端：分頁「經營」（`/room`）平常是 `components/estate/EstatePage.tsx`（總資產、每秒收入、一列列房產、搬家、榮譽）；年長者、新手導覽、「我的家」（`/room?view=house`）仍是房間（判斷在 `estate/roomView.ts`，外框和路由共用）。兩次重讀之間畫面自己推進度條與現金（`estateClock.ts`），大數字用 `estate/format.ts` 的萬、億、兆，不用英文的 K、M。第一次進經營頁自動打開玩法說明 `ProgressionGuide`（文字在 `components/progression/guideSteps.ts`，規則改了說明要一起改）。舊的 `/progression`、`/assets` 轉到 `/room`。

## Skills 與 Personas 機制

```
backend/skills/fraud-<type>/
├─ SKILL.md                      領域知識（手法、話術、案例）
└─ personas/
   ├─ scammer.soul.md            詐騙者人格
   └─ legit.soul.md              正當對照人格
```

**production 不使用 `SkillsToolset`。** `scenario/agent.py` 直接 `open()` 讀檔，把人格與領域知識注入 instructions——因為**人格必須每一回合都在場**，不能依賴模型主動呼叫 `load_skill` 的 progressive disclosure。

`discover_skills` / `SkillsToolset` 只出現在 `backend/tests/unit/test_skills_loading.py`，用來驗證技能目錄佈局可被解析、`description` 不超過 1024 字。

以唯讀 Docker volume 掛載（`./backend/skills:/app/backend/skills:ro`），**修改後不需重建映像**，只要 `docker compose restart backend`。

撰寫新的 SKILL.md（依 [Agent Skills 規範](https://agentskills.io/specification)）：

```markdown
---
name: fraud-xxx          # 必填，小寫 + 連字號（^[a-z0-9]+(-[a-z0-9]+)*$），≤64 字，禁用保留字 anthropic/claude
description: 一句話描述  # 必填，≤1024 字
---

# 技能標題
...角色設定、手法、案例...
```

對應的 `personas/*.soul.md` 需含 `name` / `teaser` / `primary_tactics` frontmatter（由 `scenario/agent.py` 解析）。

## 弱點模型

五個 `weakness_tag`：`time_pressure` / `authority` / `greed` / `social_proof` / `trust_building`。
**單一真相在 `backend/app/core/weakness.py`**（tags、中文 labels、建議文案）。

三處消費：

- quiz — `game_cases.red_flags[].tag`，結算時對「答錯且 `is_scam=True`」的題累計
- swipe — `swipe_card.weakness_tags`
- scenario — `ScenarioReply.tactics_used`，模型被硬性要求只能從這五個裡選

中文名稱是白話的「催你快點決定／冒充官方或專家／用好處引誘你／說大家都在做／先跟你套交情」，不要改回「時間壓力、權威服從」這種四字術語。

> **前測不使用 `weakness_tag`。** `pretest.py` 只計算每種 `fraud_type` 的正確率並取最低者（`weakest_type`），存進 `pretest_attempt`。

## 練習重點（每輪分析、調整出題比例）

`backend/app/practice/`。玩家在任何玩法答錯最多的詐騙類型，接下來所有玩法都會多練。

1. **作答紀錄** `practice_answer`：前測、滑卡、題組、情境結算時各自寫入（`service.record_answers`），一題一列（類型、對錯、漏掉的話術）。
2. **每輪結算後在背景重算**（FastAPI `BackgroundTasks` → `service.refresh_profile`）：最近 80 題的統計交給 `analyzer.py`（Gemini，`google:gemini-3.8-flash`，思考等級 low）決定五類比例與一句給玩家看的說明。
   比例先過 `profile.apply_rules`：表現完全一樣的類型取平均；表現明顯比較差的類型（`worse_than`：錯的不比較少、對的不比較多）比例比較低，就整份改用規則版。
   之後一律經過 `profile.clamp_weights`（每類 8%–50%、合計 1）與 `settle_focus`；說明夾英文、太長、或出現統計表裡沒有的數字，就換成規則版。沒有金鑰、逾時、格式錯 → `profile.rule_plan`。少於 5 題不調整。結果存 `practice_profile`（一位玩家一列）。
   `refresh_profile` 是 async（在主事件迴圈上跑，分析器的 HTTP 連線池綁定事件迴圈，不要改回同步 `run_sync`），同一位玩家同時只跑一次、期間的結算合併成跑完後補一次，呼叫 Gemini 時兩次至少隔 `REFRESH_COOLDOWN` 秒；`save_profile` 比對作答筆數，分析期間有新作答就不存（晚回來的舊結果不會蓋掉新的）。
3. **發牌只讀存好的 profile，路徑上沒有 AI 呼叫**：題組 `prioritize_fraud_type()`（約六成，**不改 `select_quiz_material` 的約束**，只調候選順序）、滑卡 `weighted_order()`（依類型比例加權抽樣）、收件匣依比例排序；情境對抗的練習重點那一類每日上限較高，結束卡有「再練一場」直接開這一類。
4. 沒有 profile 的玩家退回最近一次前測（`app/core/pretest.py` 的 `latest_weakest_type()`）；兩者都沒有就全隨機。
5. `GET /practice/profile` 供前端的練習重點卡（首頁、個人頁）與「本輪加強」小標（題組、滑卡、收件匣）。

測試注意：`tests/conftest.py` 以 autouse fixture 關閉分析器（`.env` 有金鑰時，否則每次交卷都會真的呼叫 Gemini）；`tests/api/conftest.py` 每個測試後清空作答紀錄與練習重點（superuser 是共用帳號，不清會讓後面的發牌測試被偏重）。

## 檢測（exam）— 一樣由規則判分，AI 只演情境角色

`backend/app/exam/`（路由 `api/routes/exam.py`，前端 `components/exam/`、`/exam`、`/exam/$attemptId`、公開查驗頁 `/badge/$slug`）。

- **兩種模式**：綜合 `comprehensive`（前測 10 題 → 最弱一類的滑卡 1+1、卡片題 5、訊息判讀 1+1＋話術複選 1、情境 1 場最多 5 回合）；專項 `specialized`（自選一類：滑卡 1+1、卡片題 5、訊息判讀 2+2＋話術 1、情境 2 場一真一假各最多 8 回合）。題數、關卡順序、配分都在 `config.py` 的 `VERSIONS`，**用四捨五入後的整數判定 70 分過關**（和結果頁一致）。
- **版本**：`ExamAttempt.version`，2026-11 改版前的卷是 1（前測 20 題、沒有卡片題），之後開考是 2（`EXAM_VERSION`）。舊卷照舊版關卡與配分考完、重算；改題數或配分要開新版本，不要改舊版本的數字。試測成效分析（`trial/effect.py` 的 `exams`）依版本分開算，匯出 CSV 有 `exam_version`。
- **卡片題**：日常卡片題庫裡 `pool: "exam"` 的卡（練習不會出），同一類、一句原料只出一張（`picking.pick_cards`），年長者只出 `elder_ok`。出題與判定都用 `app/cards/grading.py`（代號範圍是 `exam-<attempt_id>`），畫面重用 `CardQuestion`，作答後直接換下一張、不揭曉。
- **檢測專用題庫**：`game_cases.pool`（`practice`／`exam_message`／`exam_tactics`／`exam_scenario`）與 `pattern_key`；`swipe_card.pool`（`practice`／`exam`）；人格 `personas/exam-{scammer,legit}.soul.md`。**所有練習讀取都只讀 `pool='practice'`**。抽題 `picking.py`：一份卷內不出現鏡像對、同一關 `pattern_key` 不重複、優先沒看過的。檢測案例不在種子裡：先跑 `deploy/sql/2026-10-09-game-cases-pool.sql` 加欄位，再跑 `deploy/sql/2026-10-16-exam-cases.sql`（110 則，依 `case_key` upsert，可重複執行）；檢測滑卡在 `core/db.py`，啟動時同步。
- **開考鎖定**：`ExamAttempt.items` 存題目快照，正解只在快照裡、交卷前不送前端；結果頁不分關、不揭曉（只給總分、是否通過、弱項合計、漏掉的話術）。1 小時期限（`config.py`），到期懶惰結算；情境關 AI 出錯且到期就作廢 `voided`、不算次數。每日 ①② 合計 3 次（台灣日期）。
- **檢測中暫停三種訓練**：`lifecycle.require_no_active_exam()` 擋所有練習的發牌、**作答**、收件匣、開新情境、練習情境的送訊息與判斷、入門前測與每日訓練，回 400 `exam_in_progress`（前端換成 `ExamInProgress`）。要先取這把檢測鎖、再鎖牌局，不要反過來。
- **補考期**：沒過（含放棄、到期）就進該類補考期，兩種檢測都鎖住；練夠 `gate.py`（該類滑卡 6、訊息判讀 5、情境 1 場，且滑卡＋訊息判讀最近 10 題對 7）才能再考。補考期間練習重點強制換成那一類（比例拉到上限）。**檢測作答不寫 `practice_answer`**。
- **徽章**：第一次通過給獎勵（走 `economy.service`）；預設不公開，公開頁只有暱稱、徽章名、通過條件、日期（`badges.py`；noindex 設在 `routes/badge.$slug.tsx`）。

**試測梯次與訪客**：`api/routes/invite.py`（掃 QR code 兌換成訪客帳號，`User.is_guest`、`cohort_id`、受試編號 `participant_code` T-NNNN）、`api/routes/admin_cohorts.py`（superuser：建梯次；名額與期限預設都不限，名稱、名額、期限隨時可改（`PATCH` 只改有送的欄位，送 null 是不限）；成員；`progress` 每人檢測／問卷與能不能領錢，和成員 CSV 同一套判定（`cohort_rows`）；`members/{user_id}` 個人詳情（`app/trial/detail.py`：前測每題、每次檢測各關、練習量、問卷答案）；`analytics` 試測數據與問卷分析（`app/trial/analytics.py`，不給 `cohort_id` 是全部梯次合計；交了問卷的全部列入分析，注意力題答錯的也算，注意力題本身不列；五類答對率看綜合檢測的前測關；最上面的「成效」在 `app/trial/effect.py`：綜合檢測前測關最弱一類對後三關、考兩次以上、入門前測對檢測前測關（同題庫）、日常練習對起點與學習曲線、練習量，只讀、純函式可免 DB 測）；`export.csv` 一人一列、`exam.csv` 檢測一題一列，`exam/export.py`；`survey.csv` 問卷一人一列）。管理頁 `/admin/cohorts`（元件在 `components/trialAdmin/`）的入口：房間頁首「試測管理」、「我」頁、房間選單，都只給管理員。分析圖的顏色是 `index.css` 的 `--chart-after`、`--likert-1..5`。訪客不能重設密碼；登出要清 `lib/inviteSession.ts` 的暫存憑證。

**試測流程**：掃 QR code 直接進房間（**不做入門前測**，綜合檢測第一關就是前測）→ 吉祥物帶去綜合檢測（`HomeSummary.trial`，`room/logic.ts` 的 `trialStep`；試測帳號的檢測頁只有綜合檢測）→ 結果頁跳出問卷（`SurveyNextDialog`）→ 交完顯示受試編號與能不能領錢（`components/survey/TrialDone.tsx`，`TrialSurveyPublic.participant_code／payout_eligible／payout_reasons`，和進度表同一套判定），受試者截圖或出示給工作人員；房間選單「試測完成」可再打開。掃碼進房間的第一件事是新手導覽（介紹完整玩法再去檢測），交完問卷回房間出現新手任務，之後自由玩。

**系統產生的 email**：訪客 `guest-<hex>@participants.invalid`、LINE／Google 登入 `<provider>-<hex>@oauth.invalid`。`EmailStr` 不收 `.invalid`，所以 `models.py` 的 `AccountEmail` 另外放行這兩種固定格式；更新帳號時 email 沒改就當沒送，不能改成另一個內部格式（`users.py`）。

**老師與班級**：`User.teacher_status`（none／pending／approved／rejected／suspended）。註冊時勾「我是老師」或「我」頁申請（`POST /users/me/teacher-application`，學校＋任教科目）→ 管理員在試測管理頁的「老師管理」分頁核准（`api/routes/admin_teachers.py`）。`deps.require_teacher`：核准的老師或管理員，否則 400 `teacher_required`；不是自己的班 404 `class_not_found`（管理員看得到全部）。班級 `api/routes/classes.py`：老師建班（`token` 給 QR、6 碼 `code`，可停止加入）、名單、作業（`comprehensive`／`specialized`／`practice`／`pretest`，只能改名稱與期限）、總覽（`app/classroom/overview.py`：全班五類答對率取每人最近一次綜合檢測前測關，沒有就最近一次入門前測；每份作業還沒完成與遲交名單）、學生詳情、CSV。學生 `/class/$token`（已登入加入；沒登入 `POST /invite/class/{token}/redeem` 開免註冊帳號，沒有梯次與受試編號）或「班級作業」頁輸入代碼，**填學號名字才看得到作業**。作業進度不存，`app/classroom/progress.py` 每次從檢測、練習、前測紀錄即時算，**只算作業建立之後的紀錄**，完成晚於期限是遲交、過期沒完成是已過期。學號名字只在該班老師與管理員的 API 出現。前端 `components/classroom/`（API 都經 `classroomApi.ts`，測試 spy 這一層）、`/classes`、`/classes/$classId`、`/classwork`；房間頁首「班級管理」、選單「班級管理」「班級作業」、吉祥物提醒（`HomeSummary.class_count／classwork_pending／classwork_next`，排在補考之後、練習重點之前）。

**問卷與發錢條件**：題目只定義在 `app/trial/survey.py`（前端 `/survey` 照 `GET /trial/survey` 畫），一人只能交一次，誰能填看 `routes/trial.py` 的 `survey_state`（房間首頁共用）。試測帳號（有 `cohort_id`）**做完一次正常交卷的綜合檢測才能開始填**；一般玩家（`app/trial/audience.py`：沒有梯次、不是管理員或訪客、沒加入班級，班級學生可能未成年所以不發）帳號滿 24 小時又玩過才出現，交完只說謝謝，沒有受試編號與禮券。**問卷只問做過的事**（`SurveyContext`＋`questions_for`）：檢測難度與兌換點數要做過綜合檢測、練習重點兩題要完成過一輪練習、遊戲化要練過或買過東西、徽章要拿過、AI 對話安全要聊過情境（綜合檢測也算）、「最喜歡的功能」只列用過的（只剩「其他」就不問）；開始作答時把條件存進 `trial_survey.context`，送出照這份驗證。條件題都是必填，所以分析頁「沒被問到」＝交卷人數減作答人數（`not_asked`）。題目的 `construct` 是科技接受模式四個構面（`TAM_CONSTRUCTS`），沿用舊題再補題，分析頁算構面平均與 α（舊問卷缺新題，α 只算全部答過的人）。數據分析的範圍可選梯次、一般玩家（`general=true`），不選是全部梯次加一般玩家；一般玩家永遠不算「可以領錢」。開始時間由伺服器記（`POST /trial/survey/start`，會開始計時，不能放進 loader）。入門前測由前端計時（`elapsed_ms` → `pretest_attempt.duration_seconds`）。成員 CSV 的 `payout_eligible` 由 `app/trial/payout.py` 判定：至少一次正常交卷的綜合檢測 ≥ 3 分鐘（取最長那次；專項檢測不算）、問卷交了、注意力題答對、作答 ≥ 60 秒（入門前測不檢查）；不合格的原因寫在 `payout_reasons`。

## 五種詐騙類型

`FraudType`（`backend/app/models.py`）：

| slug | 中文 | 畫面上的名稱 | 技能目錄 |
|------|------|------|----------|
| `investment` | 投資詐欺 | 投資詐騙 | `fraud-investment` |
| `fake-sale` | 假網路拍賣 | 假網拍 | `fraud-fake-sale` |
| `shopping` | 一般購物詐欺（偽稱買賣） | 購物詐騙 | `fraud-shopping` |
| `romance` | 假愛情交友詐騙 | 假交友 | `fraud-romance` |
| `atm` | 解除分期付款（ATM）詐騙 | 解除分期 | `fraud-atm` |

## 資料邊界（重要）

`game_cases` / `documents` / `document_chunks` 等**管線表**由 `data_pipeline/` 產生與策展，被 `backend/app/alembic/env_filters.py` 的 `include_object` 白名單**排除在 Alembic 之外**。

- **Alembic 永遠不會建立或修改它們。** 正式環境只跑 `upgrade head`，絕不 `autogenerate` 這些表。
- backend 只透過 `backend/app/core/cases.py` **唯讀** `game_cases`；`documents` / `document_chunks` 在 backend 程式碼中一次都沒被讀取。
- **全新 DB 上 `game_cases` 不存在**（`init_db()` 只 seed `pretest_question` / `swipe_card` / `mascot_item` / `property_tier` 與 superuser）。不灌的話 quiz 與 scenario 會 500：
  `relation "game_cases" does not exist`。
- 灌入：`bash deploy/scripts/seed-game-cases.sh`（種子為 `deploy/seed/game_cases.sql`，120 筆 published、34 題查證題）。
- **已上線的環境改題庫文字要另跑 UPDATE**：`seed-game-cases.sh` 遇到表已存在會跳過。做法見 `deploy/sql/`（例：`2026-09-25-question-bank-wording.sql`，可重複執行）。原稿 `data_pipeline/data/manual/*.jsonl` 與兩份種子要一起改；`tests/unit/test_player_text.py` 會擋下中文旁的半形標點與破折號。
- **新題目**由 `data_pipeline/.agents/skills/scam-knowledge-pipeline` 產生（`references/curation.md`）。它的驗證器（`scripts/common.py` 的 `WRITING_RULES`）會擋半形標點、破折號、AI 腔、公文用語、出處沒寫「改編自：」／「依據：」、選項寫理由；規則改了兩邊要一起改。
- `status='draft' → 'published'` 是 Supabase Studio 上的人工策展步驟，不在部署路徑內。

## API 金鑰

Pydantic AI **自動從環境變數讀取金鑰**（Gemini 用 `GOOGLE_API_KEY`），程式中不需手動傳入。`backend/app/core/config.py` 的 `GOOGLE_API_KEY` 欄位主要用於設定驗證與文件化，並未寫回 `os.environ`。

**情境對抗與練習重點分析器需要金鑰。** 沒有金鑰時分析器自動改用規則版，發牌照常；只有情境對抗的 `POST /scenario/{id}/message` 會回 502。quiz / swipe / pretest / economy / mascot 的請求路徑上都沒有 LLM 呼叫。

## CI / 部署

`.github/workflows/`：`test-backend.yml`（起 pgvector Postgres 跑 pytest）、`playwright.yml`（E2E）、`pre-commit.yml`、`build.yml`（amd64 + arm64 分建，合併多架構 manifest 推 GHCR）、`validate.yml`（PR 閘門）、`smokeshow.yml`（coverage）、`detect-conflicts.yml`。

部署採自托管 Supabase + 遊戲 compose（`deploy/compose.prod.yml`）+ Cloudflare Tunnel，由部署 skill（`.claude/skills/deploy/SKILL.md`）與 `deploy/scripts/deploy.sh` 引導；細節見 `deployment.md`。

**部署時容易漏的三件事**（都在 deploy skill 裡）：

1. `seed-game-cases.sh` 是 `prestart` 之外的**必要步驟**，否則 quiz 與 scenario 全掛。
2. `api.<domain>` 的 DNS 必須存在——`VITE_API_URL` 是前端 build 時 baked 進去的，runtime 改不了。
3. **絕不要刪除 GHCR 的 "untagged" 版本**——多架構鏡像的各架構子 manifest 永遠 untagged，刪掉會讓所有 tag（含歷史 tag）變成懸空 index，`docker pull` 報 `manifest unknown`。用 `.claude/skills/deploy/scripts/check-image.sh` 檢查。
