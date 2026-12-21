import { useCallback, useEffect, useRef, useState } from 'react';
import {
  api,
  Currency,
  ManualWealthBucketId,
  MoneyPlanDashboard,
  MoneyPlanProfile,
  WealthAssetType,
  WealthTxEventType,
} from '../api';

export function useMoneyPlan(refreshVersion: number, isAuthenticated: boolean) {
  const [data, setData] = useState<MoneyPlanDashboard | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isRunningCfo, setIsRunningCfo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadMoneyPlan = useCallback(
    async (forceRefresh = false, showInitialSpinner = false) => {
      if (!isAuthenticated) return;
      if (showInitialSpinner) setIsLoading(true);
      if (forceRefresh) setIsRefreshing(true);
      try {
        const res = await api.getMoneyPlan(forceRefresh);
        if (!mountedRef.current) return;
        setData(res);
        setError(null);
      } catch (err) {
        if (!mountedRef.current) return;
        console.error('Error loading Money Plan:', err);
        setError(err instanceof Error ? err.message : 'Failed to load Money Plan');
      } finally {
        if (mountedRef.current) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [isAuthenticated]
  );

  useEffect(() => {
    if (!isAuthenticated) return;
    loadMoneyPlan(false, data === null);
  }, [isAuthenticated, refreshVersion, loadMoneyPlan]);

  const runMutation = useCallback(
    async <T,>(
      fn: () => Promise<T>,
      extractDashboard: (res: T) => MoneyPlanDashboard,
      setBusy: (b: boolean) => void = setIsSaving
    ): Promise<T> => {
      setBusy(true);
      try {
        const res = await fn();
        if (mountedRef.current) {
          setData(extractDashboard(res));
          setError(null);
        }
        return res;
      } finally {
        if (mountedRef.current) setBusy(false);
      }
    },
    []
  );

  const saveProfile = useCallback(
    (payload: Partial<MoneyPlanProfile>) =>
      runMutation(() => api.updateMoneyPlanProfile(payload), (u) => u),
    [runMutation]
  );

  const createAccount = useCallback(
    (payload: {
      bucket: ManualWealthBucketId;
      asset_type?: WealthAssetType;
      name: string;
      currency: Currency;
      balance: number;
      is_liquid?: boolean;
      notes?: string;
      initial_event_type?: 'INIT' | 'BUY';
      tx_date?: string;
    }) => runMutation(() => api.createWealthAccount(payload), (r) => r.money_plan),
    [runMutation]
  );

  const updateAccount = useCallback(
    (
      accountId: number,
      payload: Partial<{
        bucket: ManualWealthBucketId;
        asset_type: WealthAssetType;
        name: string;
        currency: Currency;
        balance: number;
        is_liquid: boolean;
        notes: string;
      }>
    ) => runMutation(() => api.updateWealthAccount(accountId, payload), (r) => r.money_plan),
    [runMutation]
  );

  const deleteAccount = useCallback(
    (accountId: number) =>
      runMutation(() => api.deleteWealthAccount(accountId), (r) => r.money_plan),
    [runMutation]
  );

  const addWealthTransaction = useCallback(
    (payload: {
      account_id: number;
      event_type: Exclude<WealthTxEventType, 'INIT'>;
      amount: number;
      remaining_balance?: number;
      tx_date?: string;
      notes?: string;
    }) => runMutation(() => api.createWealthTransaction(payload), (r) => r.money_plan),
    [runMutation]
  );

  const undoLastWealthTransaction = useCallback(
    () => runMutation(() => api.undoLastWealthTransaction(), (r) => r.money_plan),
    [runMutation]
  );

  const submitCheckIn = useCallback(
    (accounts: Array<{ account_id: number; balance: number; notes?: string }>, snapshotDate?: string) =>
      runMutation(
        () => api.submitMonthlyCheckIn({ accounts, snapshot_date: snapshotDate }),
        (r) => r.money_plan
      ),
    [runMutation]
  );

  const runCfoReview = useCallback(
    (sendLine = false) =>
      runMutation(() => api.runCfoReview(sendLine), (r) => r.money_plan, setIsRunningCfo),
    [runMutation]
  );

  const refresh = useCallback(() => loadMoneyPlan(true, false), [loadMoneyPlan]);

  return {
    data,
    isLoading,
    isRefreshing,
    isSaving,
    isRunningCfo,
    error,
    refresh,
    saveProfile,
    createAccount,
    updateAccount,
    deleteAccount,
    addWealthTransaction,
    undoLastWealthTransaction,
    submitCheckIn,
    runCfoReview,
  };
}
