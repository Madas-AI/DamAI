export type Lang = 'ru' | 'kk'
export type Heat = 'hot' | 'garnish' | 'tangy' | 'mild'

export interface Dish {
  id: string; name: string; restaurant: string; category: string; price: number; old_price: number | null; portion: string
  weight_g: number | null; volume_ml: number | null; description: string; composition: string; heat: Heat; spiciness_note: string
  kind: string; tags: string[]; proteins: string[]; allergens: string[]; serves: number; serves_source: string; issue: string; issue_level: string
  open: boolean; available_now: boolean; limit?: string          // limit — чем блюдо спорит с ограничениями гостя
}
/** Единое сравнение с лимитом гостя. basis: full — с доставкой или самовывозом, food — способ ещё не выбран. */
export interface LimitInfo {
  limit: number | null; spent: number; left: number | null; over: number; basis: 'full' | 'food'; exact: boolean; with_delivery: number | null; food_only: boolean
}
export interface Line { id: string; name: string; price: number; qty: number; sum: number; kind: string; restaurant: string }
export interface DeliveryQuote { zone: Zone; threshold: number; free: boolean; fee_from: number; gap: number }
export interface Quote {
  groups: { restaurant: string; lines: Line[]; subtotal: number; delivery: DeliveryQuote | null }[]
  count: number; subtotal: number; method: Method | null; zone: Zone | null; delivery_from: number; total_from: number; exact: boolean
}
export type Zone = 'city' | 'suburb'
export type Method = 'delivery' | 'pickup'
export interface SetOption {
  index: number; restaurants: string[]; cuisine: string; address: string; lines: (Dish & { qty: number; sum: number })[]; total: number
  budget: number | null; left: number | null; basis: 'full' | 'food'; with_delivery: number | null; people: number | null; quote: Quote; service: 'now' | 'pickup' | 'later'; earliest: string | null
}
export interface RestaurantInfo {
  name: string; cuisine: string; positions: number; branches: { address: string; opens: string; closes: string }[]; open: boolean
  delivery_now: boolean; earliest_delivery: string
}
export interface OrderInfo {
  quote: Quote; method: Method | null; zone: Zone | null; address: string | null; time_text: string | null; payment_text: string | null
  pickup_addresses: { restaurant: string; address: string }[]; limit: LimitInfo; notes: string[]; number?: string
}
export type Block =
  | { type: 'dishes'; items: Dish[] }
  | { type: 'sets'; options: SetOption[] }
  | { type: 'restaurants'; items: RestaurantInfo[] }
  | ({ type: 'summary' | 'order' } & OrderInfo)
export interface Reply { text: string; plain: string; lang: Lang; blocks: Block[]; quick: { label: string; send: string }[] }
export interface Suggestion { dish: Dish; reason: string; new_total: number; gap: number; over: number; with_delivery: number | null; exact: boolean }
export interface Session {
  lang: Lang; people: number | null; budget: number | null; cart: Quote; limit: LimitInfo; issues: Record<string, { level: 'conflict' | 'unsure'; text: string }>; method: Method | null; zone: Zone | null
  suggestion: Suggestion | null; now_override: string | null; now: string; orders: string[]
}
export interface CartOp { op: 'add' | 'set' | 'remove' | 'clear' | 'add_set' | 'decline_suggestion'; dish_id?: string; qty?: number; lines?: Record<string, number> }

/** Один контракт для двух способов запуска ядра: HTTP-сервер или Python в браузере. */
export interface Transport {
  ready(onProgress: (share: number) => void): Promise<void>
  call<T>(name: string, payload: Record<string, unknown>): Promise<T>
}
export class ApiError extends Error {
  constructor(public code: string) { super(code) }
}
