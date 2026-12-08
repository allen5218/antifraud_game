/** 訊息從哪裡來（劇本的 channel） */
export const CHANNEL_LABELS: Record<string, string> = {
  line: "LINE",
  sms: "簡訊",
  phone: "電話",
  fb: "Facebook",
  ig: "Instagram",
  dating: "交友軟體",
  marketplace: "拍賣平台",
  email: "電子郵件",
}

export function channelLabel(channel: string): string {
  return CHANNEL_LABELS[channel] ?? channel
}

/** 結束後的結局（後端 app/inbox/rules.py 的 OUTCOME_*） */
export const OUTCOME_LABELS: Record<string, string> = {
  reported: "識破並報案",
  ignored: "沒有上當",
  hooked: "差點上當",
  scammed: "被騙了",
  deal: "成交，拿到好處",
  missed: "錯過了好處",
}

export function outcomeLabel(outcome: string | null | undefined): string {
  return outcome ? (OUTCOME_LABELS[outcome] ?? "") : ""
}

/** 「我的手機」裡的地點：畫面上的名字（後端 PHONE_PLACES 的值不變） */
export const PLACE_LABELS: Record<string, string> = {
  來電紀錄: "來電紀錄",
  通訊錄: "通訊錄",
  瀏覽器: "瀏覽器",
  銀行: "銀行",
  購物: "購物",
  錢包: "錢包",
  新聞: "新聞",
  "165": "打 165 問問",
  對話: "看對方傳的東西",
}

export function placeLabel(place: string): string {
  return PLACE_LABELS[place] ?? place
}

/** 聯絡人頭貼：名字的第一個字（所有人同一種底色，看不出是誰） */
export function initialOf(name: string): string {
  return Array.from(name.trim())[0] ?? "?"
}
