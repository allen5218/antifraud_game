"""訊息分頁：玩家隨時會收到的訊息事件（新版情境對抗）。

- `content`：讀 `backend/content/scenarios/` 的劇本與人格
- `rules`：純規則（動作卡效果、165 追回、結算），不碰 DB，免 DB 單元測試
- `schedule`：一天 1～3 則事件的排程與抽劇本、人格（純函式）
- `agent`：Gemini 扮演對方，用工具函式唯讀玩家財產
- `service`：DB 編排（排程、送達、作答、結算）
- `push`／`worker`：PWA 網頁推播與背景送達

是不是詐騙由劇本的 `role` 決定，結果由玩家按的動作卡決定，AI 不判分。
"""
