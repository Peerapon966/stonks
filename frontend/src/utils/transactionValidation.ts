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

export interface TransactionValidationResult {
  inlineError: string | null;
  isValid: boolean;
  disabledReason: string;
}

/**
 * Single-pass validator:
 * - `inlineError` surfaces only explicit invalid non-empty inputs (so mid-typing '0' won't flash red).
 * - `isValid` & `disabledReason` govern submit button readiness.
 */
export function validateTransactionForm(
  p: TransactionValidationParams
): TransactionValidationResult {
  let inlineError: string | null = null;
  let disabledReason = '';
  const cleanTicker = p.txTicker.trim().toUpperCase();

  const fail = (reason: string, inline?: string) => {
    if (inline && !inlineError) inlineError = inline;
    if (!disabledReason) disabledReason = reason;
  };

  if (p.formMode === 'cash') {
    const amt = Number(p.cashAmount);
    if (p.cashAmount.trim() === '') {
      fail('Enter an amount in USD');
    } else if (!Number.isFinite(amt) || amt < 0) {
      fail('Amount must be greater than $0', 'Amount cannot be negative.');
    } else if (amt <= 0) {
      fail('Amount must be greater than $0');
    }

    if (p.cashEvent === 'DIVIDEND' && cleanTicker && cleanTicker !== 'CASH' && !VALID_TICKER_RE.test(cleanTicker)) {
      fail('Invalid dividend ticker symbol', `Invalid dividend ticker symbol "${cleanTicker}".`);
    }
  } else {
    if (!cleanTicker) {
      fail(p.stockSide === 'SELL' ? 'Select an owned stock to sell' : 'Enter a valid stock ticker');
    } else if (!VALID_TICKER_RE.test(cleanTicker)) {
      fail('Enter a valid stock ticker', `Invalid ticker symbol "${cleanTicker}".`);
    } else if (p.stockSide === 'SELL' && !p.matchedHolding) {
      fail(
        `You don't own ${cleanTicker}`,
        `You don't own ${cleanTicker}. Pick one of your current holdings to sell.`
      );
    }

    const numShares = Number(p.txShares);
    if (p.txShares.trim() === '') {
      fail('Enter share quantity');
    } else if (!Number.isFinite(numShares) || numShares < 0) {
      fail('Shares must be greater than 0', 'Shares cannot be negative.');
    } else if (numShares <= 0) {
      fail('Shares must be greater than 0');
    } else if (p.stockSide === 'SELL' && p.matchedHolding && numShares > p.matchedHolding.shares + 1e-8) {
      fail(
        `Max sellable shares: ${p.matchedHolding.shares}`,
        `Cannot sell ${numShares} shares — you only hold ${p.matchedHolding.shares} shares of ${p.matchedHolding.ticker}.`
      );
    }

    const numPrice = Number(p.txPrice);
    if (p.txPrice.trim() === '') {
      fail('Enter execution price (USD)');
    } else if (!Number.isFinite(numPrice) || numPrice < 0) {
      fail('Price must be greater than $0', 'Price cannot be negative.');
    } else if (numPrice <= 0) {
      fail('Price must be greater than $0');
    }

    if (p.txFee.trim() !== '') {
      const numFee = Number(p.txFee);
      if (!Number.isFinite(numFee) || numFee < 0) {
        fail('Fee cannot be negative', 'Transaction fee cannot be negative.');
      }
    }

    if (p.stockSide === 'BUY' && !p.txStrategyTag) {
      fail('Select a Holding Strategy Tag (Core, Satellite, or Trade)');
    }
  }

  const activeError = inlineError || p.serverError;
  if (!disabledReason && activeError) disabledReason = activeError;
  return { inlineError, isValid: !disabledReason, disabledReason };
}
