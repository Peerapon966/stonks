import { HoldingItem, StrategyTag } from '../types';

export const VALID_TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,14}$/;

export interface ClientValidationParams {
  formMode: 'stock' | 'cash';
  cashEvent: 'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND';
  cashAmount: string;
  stockSide: 'BUY' | 'SELL';
  txTicker: string;
  matchedHolding: HoldingItem | null;
  txShares: string;
  txPrice: string;
  txFee: string;
}

/**
 * Returns an immediate inline error message only when a non-empty field has
 * explicitly invalid input (e.g. negative number, invalid ticker characters,
 * unowned stock on SELL, or share quantity exceeding owned shares).
 * Empty or intermediate '0' values (while typing '0.75') return null so we
 * don't flash red banners mid-typing while still keeping the submit button disabled.
 */
export function getClientValidationError(params: ClientValidationParams): string | null {
  const {
    formMode,
    cashEvent,
    cashAmount,
    stockSide,
    txTicker,
    matchedHolding,
    txShares,
    txPrice,
    txFee,
  } = params;

  if (formMode === 'cash') {
    if (cashAmount.trim() !== '') {
      const amt = Number(cashAmount);
      if (!Number.isFinite(amt) || amt < 0) return 'Amount cannot be negative.';
    }
    if (cashEvent === 'DIVIDEND' && txTicker.trim() !== '') {
      const cleanDiv = txTicker.trim().toUpperCase();
      if (cleanDiv !== 'CASH' && !VALID_TICKER_RE.test(cleanDiv)) {
        return `Invalid dividend ticker symbol "${cleanDiv}".`;
      }
    }
    return null;
  }

  const clean = txTicker.trim().toUpperCase();
  if (clean) {
    if (!VALID_TICKER_RE.test(clean)) return `Invalid ticker symbol "${clean}".`;
    if (stockSide === 'SELL' && !matchedHolding) {
      return `You don't own ${clean}. Pick one of your current holdings to sell.`;
    }
  }
  if (txShares.trim() !== '') {
    const numShares = Number(txShares);
    if (!Number.isFinite(numShares) || numShares < 0) return 'Shares cannot be negative.';
    if (stockSide === 'SELL' && matchedHolding && numShares > matchedHolding.shares + 1e-8) {
      return `Cannot sell ${numShares} shares — you only hold ${matchedHolding.shares} shares of ${matchedHolding.ticker}.`;
    }
  }
  if (txPrice.trim() !== '') {
    const numPrice = Number(txPrice);
    if (!Number.isFinite(numPrice) || numPrice < 0) return 'Price cannot be negative.';
  }
  if (txFee.trim() !== '') {
    const numFee = Number(txFee);
    if (!Number.isFinite(numFee) || numFee < 0) return 'Transaction fee cannot be negative.';
  }
  return null;
}

export function validateStockOrderForm(params: {
  txTicker: string;
  stockSide: 'BUY' | 'SELL';
  matchedHolding: HoldingItem | null;
  txShares: string;
  txPrice: string;
  txFee: string;
  txStrategyTag: StrategyTag | '';
  activeError: string | null;
}): { isValid: boolean; disabledReason: string } {
  const {
    txTicker,
    stockSide,
    matchedHolding,
    txShares,
    txPrice,
    txFee,
    txStrategyTag,
    activeError,
  } = params;

  const cleanTicker = txTicker.trim().toUpperCase();
  if (!cleanTicker || !VALID_TICKER_RE.test(cleanTicker)) {
    return {
      isValid: false,
      disabledReason:
        stockSide === 'SELL' ? 'Select an owned stock to sell' : 'Enter a valid stock ticker',
    };
  }
  if (stockSide === 'SELL' && !matchedHolding) {
    return { isValid: false, disabledReason: `You don't own ${cleanTicker}` };
  }
  if (txShares.trim() === '') {
    return { isValid: false, disabledReason: 'Enter share quantity' };
  }
  const numShares = Number(txShares);
  if (!Number.isFinite(numShares) || numShares <= 0) {
    return { isValid: false, disabledReason: 'Shares must be greater than 0' };
  }
  if (stockSide === 'SELL' && matchedHolding && numShares > matchedHolding.shares + 1e-8) {
    return {
      isValid: false,
      disabledReason: `Max sellable shares: ${matchedHolding.shares}`,
    };
  }
  if (txPrice.trim() === '') {
    return { isValid: false, disabledReason: 'Enter execution price (USD)' };
  }
  const numPrice = Number(txPrice);
  if (!Number.isFinite(numPrice) || numPrice <= 0) {
    return { isValid: false, disabledReason: 'Price must be greater than $0' };
  }
  if (txFee.trim() !== '') {
    const numFee = Number(txFee);
    if (!Number.isFinite(numFee) || numFee < 0) {
      return { isValid: false, disabledReason: 'Fee cannot be negative' };
    }
  }
  if (stockSide === 'BUY' && !txStrategyTag) {
    return {
      isValid: false,
      disabledReason: 'Select a Holding Strategy Tag (Core, Satellite, or Trade)',
    };
  }
  if (activeError) {
    return { isValid: false, disabledReason: activeError };
  }
  return { isValid: true, disabledReason: '' };
}

export function validateCashEventForm(params: {
  cashAmount: string;
  cashEvent: 'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND';
  txTicker: string;
  activeError: string | null;
}): { isValid: boolean; disabledReason: string } {
  const { cashAmount, cashEvent, txTicker, activeError } = params;

  if (cashAmount.trim() === '') {
    return { isValid: false, disabledReason: 'Enter an amount in USD' };
  }
  const amt = Number(cashAmount);
  if (!Number.isFinite(amt) || amt <= 0) {
    return { isValid: false, disabledReason: 'Amount must be greater than $0' };
  }
  if (cashEvent === 'DIVIDEND' && txTicker.trim() !== '') {
    const cleanDiv = txTicker.trim().toUpperCase();
    if (cleanDiv !== 'CASH' && !VALID_TICKER_RE.test(cleanDiv)) {
      return { isValid: false, disabledReason: 'Invalid dividend ticker symbol' };
    }
  }
  if (activeError) {
    return { isValid: false, disabledReason: activeError };
  }
  return { isValid: true, disabledReason: '' };
}
