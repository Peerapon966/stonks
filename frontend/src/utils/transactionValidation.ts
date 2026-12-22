import { HoldingItem, StrategyTag } from '../types';

export const VALID_TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,14}$/;

export interface TransactionValidationParams {
  formMode: 'stock' | 'cash';
  cashEvent: 'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND';
  cashAmount: string;
  stockSide: 'BUY' | 'SELL';
  txTicker: string;
  matchedHolding: HoldingItem | null;
  txShares: string;
  txPrice: string;
  txFee: string;
  txStrategyTag: StrategyTag | '';
  serverError: string | null;
}

export function validateTransactionForm(p: TransactionValidationParams) {
  let inlineError: string | null = null;
  let disabledReason = '';
  const cleanTicker = p.txTicker.trim().toUpperCase();
  const fail = (reason: string, inline?: string) => {
    if (inline && !inlineError) inlineError = inline;
    if (!disabledReason) disabledReason = reason;
  };
  const checkPos = (raw: string, emptyMsg: string, negMsg: string, zeroMsg: string) => {
    const n = Number(raw);
    if (!raw.trim()) fail(emptyMsg);
    else if (!Number.isFinite(n) || n < 0) fail(zeroMsg, negMsg);
    else if (n <= 0) fail(zeroMsg);
    return n;
  };

  if (p.formMode === 'cash') {
    checkPos(p.cashAmount, 'Enter an amount in USD', 'Amount cannot be negative.', 'Amount must be greater than $0');
    if (p.cashEvent === 'DIVIDEND' && cleanTicker && cleanTicker !== 'CASH' && !VALID_TICKER_RE.test(cleanTicker))
      fail('Invalid dividend ticker symbol', `Invalid dividend ticker symbol "${cleanTicker}".`);
  } else {
    if (!cleanTicker) fail(p.stockSide === 'SELL' ? 'Select an owned stock to sell' : 'Enter a valid stock ticker');
    else if (!VALID_TICKER_RE.test(cleanTicker)) fail('Enter a valid stock ticker', `Invalid ticker symbol "${cleanTicker}".`);
    else if (p.stockSide === 'SELL' && !p.matchedHolding)
      fail(`You don't own ${cleanTicker}`, `You don't own ${cleanTicker}. Pick one of your current holdings to sell.`);

    const sh = checkPos(p.txShares, 'Enter share quantity', 'Shares cannot be negative.', 'Shares must be greater than 0');
    if (p.stockSide === 'SELL' && p.matchedHolding && Number.isFinite(sh) && sh > p.matchedHolding.shares + 1e-8)
      fail(`Max sellable shares: ${p.matchedHolding.shares}`, `Cannot sell ${sh} shares — you only hold ${p.matchedHolding.shares} shares of ${p.matchedHolding.ticker}.`);

    checkPos(p.txPrice, 'Enter execution price (USD)', 'Price cannot be negative.', 'Price must be greater than $0');
    if (p.txFee.trim() && (!Number.isFinite(Number(p.txFee)) || Number(p.txFee) < 0))
      fail('Fee cannot be negative', 'Transaction fee cannot be negative.');
    if (p.stockSide === 'BUY' && !p.txStrategyTag) fail('Select a Holding Strategy Tag (Core, Satellite, or Trade)');
  }

  const activeError = inlineError || p.serverError;
  if (!disabledReason && activeError) disabledReason = activeError;
  return { inlineError, isValid: !disabledReason, disabledReason };
}
