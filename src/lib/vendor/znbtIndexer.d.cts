export interface IndexedCoin {
  curve: string;
  creator: string;
  salt: string;
  name: string;
  symbol: string;
  description: string;
  image: string;
  supply: string;
  creatorFeeBps: number;
  createdAt: number;
  features?: { shape: number; maxBuyBps: number; buyback: boolean; split: boolean };
  minter?: string;
  state?: number;
  raisedNano?: string;
  thresholdNano?: string;
  tokensPerTon?: string;
  statsAt?: number;
  tradeLt?: string;
  tradesFor?: string;
}
export interface Trade {
  curve: string;
  lt: string;
  ts: number;
  side: "buy" | "sell";
  wallet: string;
  ton: string;
  base: string;
  tokens: string;
}
export interface Snapshot {
  coins: IndexedCoin[];
  updatedAt: number;
  scannedTo?: string;
  newTrades?: Trade[];
}
export function refreshIndex(opts: {
  master: string;
  prev: Snapshot | null;
  apiKey?: string;
  budgetMs: number;
}): Promise<Snapshot>;
