// The persistent spend ledger (OpenHuman's web3::wallet::ledger).
//
// Every execute writes one record BEFORE anything is signed (`pending`) and
// updates it afterwards (`broadcast` with the signature, or `in_doubt` with
// the error). A refused execute is recorded `refused` for the audit trail.
// The spend policy sums these records for its rolling caps, so a crash
// between the two writes leaves a `pending` record that still counts.
//
// Records are one JSON file (mode 0600), rewritten atomically; reserve() holds
// an in-process mutex and a cross-process lock file across read, decide and
// write, so two cores cannot both pass the same cap.
import { join } from "node:path";
import { readJsonFile, withFileLock, withMutex, writeFileAtomic } from "./util.js";

export type LedgerStatus = "pending" | "broadcast" | "in_doubt" | "refused";
export type LedgerKind = "transfer" | "program" | "swap" | "bridge" | "dapp";

export interface LedgerRecord {
  id: string;
  quoteId: string;
  createdAtMs: number;
  updatedAtMs: number;
  origin: string;
  originClass: string;
  policyApplied: boolean;
  chain: string;
  evmNetwork?: string;
  assetSymbol: string;
  tokenAddress?: string;
  toAddress: string;
  amountRaw: string;
  status: LedgerStatus;
  transactionHash?: string;
  error?: string;
  /** Absent for a transfer. */
  kind?: LedgerKind;
  /** Absent for the primary account. */
  accountIndex?: number;
}

export function countsAgainstCaps(status: LedgerStatus): boolean {
  return status !== "refused";
}

/**
 * The amount as an integer. Leading zeros do not count toward the
 * significant-digit limit, so a zero-padded debit of 1 counts as 1. A truly
 * overlong or unparseable amount refuses the cap check outright: no finite
 * sentinel stays conservative against a cap configured above it.
 */
export function recordAmount(record: LedgerRecord): bigint {
  const text = record.amountRaw.trim();
  const significant = /^\d+$/.test(text) ? text.replace(/^0+/, "") : undefined;
  if (significant === undefined || significant.length > 78) {
    throw new Error("a spend-ledger amount is not a plain integer of at most 78 significant digits; refusing the cap check");
  }
  return significant === "" ? 0n : BigInt(significant);
}

export class SpendLedger {
  private readonly file: string;

  constructor(dir: string) {
    this.file = join(dir, "spend-ledger.json");
  }

  records(): LedgerRecord[] {
    const doc = readJsonFile<{ records?: unknown }>(this.file);
    if (!doc) return [];
    if (!Array.isArray(doc.records)) throw new Error("spend-ledger.json has no records list; restore it before the wallet can spend");
    return doc.records as LedgerRecord[];
  }

  /** The newest LIMIT records, newest first. */
  recent(limit: number): LedgerRecord[] {
    return this.records().slice().reverse().slice(0, limit);
  }

  private write(records: LedgerRecord[]): void {
    writeFileAtomic(this.file, JSON.stringify({ records }, null, 1));
  }

  /** Insert or replace RECORD (by id). */
  async put(record: LedgerRecord): Promise<void> {
    await this.locked(() => {
      const all = this.records();
      const at = all.findIndex((r) => r.id === record.id);
      if (at >= 0) all[at] = record;
      else all.push(record);
      all.sort((a, b) => a.createdAtMs - b.createdAtMs);
      this.write(all);
    });
  }

  /**
   * Decide and reserve as one step. DECIDE sees every record and returns the
   * `pending` record to reserve, or throws to refuse. Nothing may be signed
   * before this returns.
   */
  async reserve(decide: (records: LedgerRecord[]) => LedgerRecord): Promise<LedgerRecord> {
    return this.locked(() => {
      const all = this.records();
      const record = decide(all);
      all.push(record);
      all.sort((a, b) => a.createdAtMs - b.createdAtMs);
      this.write(all);
      return record;
    });
  }

  private locked<T>(body: () => T): Promise<T> {
    return withMutex(this.file, () => withFileLock(this.file, body));
  }
}

/**
 * Marks RECORD `broadcast` with HASH after the transaction went out. The transaction is already on its way, so a
 * failed write is retried once and then reported (false), never thrown: the caller must still hand the hash back,
 * and must not send again. The record stays `pending`, which keeps counting against the caps.
 */
export async function recordBroadcast(ledger: SpendLedger, record: LedgerRecord, hash: string, updatedAtMs: number): Promise<boolean> {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      await ledger.put({ ...record, status: "broadcast", transactionHash: hash, updatedAtMs });
      return true;
    } catch {
      /* try once more */
    }
  }
  return false;
}
