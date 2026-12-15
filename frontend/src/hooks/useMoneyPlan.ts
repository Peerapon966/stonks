import { useCallback, useEffect, useState } from 'react';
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

  const loadMoneyPlan = useCallback(
    async (forceRefresh = false, showInitialSpinner = false) => {
      if (!isAuthenticated) return;
      if (showInitialSpinner) setIsLoading(true);
      if (forceRefresh) setIsRefreshing(true);
      try {
        const res = await api.getMoneyPlan(forceRefresh);
        setData(res);
        setError(null);
      } catch (err) {
        console.error('Error loading Money Plan:', err);
        setError(err instanceof Error ? err.message : 'Failed to load Money Plan');
      } finally {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    },
    [isAuthenticated]
  );

  useEffect(() => {
    if (!isAuthenticated) return;
    loadMoneyPlan(false, data === null);
  }, [isAuthenticated, refreshVersion, loadMoneyPlan]);

  const saveProfile = useCallback(async (payload: Partial<MoneyPlanProfile>) => {
    setIsSaving(true);
    try {
      const updated = await api.updateMoneyPlanProfile(payload);
      setData(updated);
      setError(null);
      return updated;
    } finally {
      setIsSaving(false);
    }
  }, []);

  const createAccount = useCallback(
    async (payload: {
      bucket: ManualWealthBucketId;
      asset_type?: WealthAssetType;
      name: string;
      currency: Currency;
      balance: number;
      is_liquid?: boolean;
      notes?: string;
      initial_event_type?: 'INIT' | 'BUY';
      tx_date?: string;
    }) => {
      setIsSaving(true);
      try {
        const res = await api.createWealthAccount(payload);
        setData(res.money_plan);
        setError(null);
        return res;
      } finally {
        setIsSaving(false);
      }
    },
    []
  );

  const updateAccount = useCallback(
    async (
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
    ) => {
      setIsSaving(true);
      try {
        const res = await api.updateWealthAccount(accountId, payload);
        setData(res.money_plan);
        setError(null);
        return res;
      } finally {
        setIsSaving(false);
      }
    },
    []
  );

  const deleteAccount = useCallback(async (accountId: number) => {
    setIsSaving(true);
    try {
      const res = await api.deleteWealthAccount(accountId);
      setData(res.money_plan);
      setError(null);
      return res;
    } finally {
      setIsSaving(false);
    }
  }, []);

  const addWealthTransaction = useCallback(
    async (payload: {
      account_id: number;
      event_type: Exclude<WealthTxEventType, 'INIT'>;
      amount: number;
      remaining_balance?: number;
      tx_date?: string;
      notes?: string;
    }) => {
      setIsSaving(true);
      try {
        const res = await api.createWealthTransaction(payload);
        setData(res.money_plan);
        setError(null);
        return res;
      } finally {
        setIsSaving(false);
      }
    },
    []
  );

  const undoLastWealthTransaction = useCallback(async () => {
    setIsSaving(true);
    try {
      const res = await api.undoLastWealthTransaction();
      setData(res.money_plan);
      setError(null);
      return res;
    } finally {
      setIsSaving(false);
    }
  }, []);

  const submitCheckIn = useCallback(
    async (
      accounts: Array<{ account_id: number; balance: number; notes?: string }>,
      snapshotDate?: string
    ) => {
      setIsSaving(true);
      try {
        const res = await api.submitMonthlyCheckIn({
          accounts,
          snapshot_date: snapshotDate,
        });
        setData(res.money_plan);
        setError(null);
        return res;
      } finally {
        setIsSaving(false);
      }
    },
    []
  );

  const runCfoReview = useCallback(async (sendLine = false) => {
    setIsRunningCfo(true);
    try {
      const res = await api.runCfoReview(sendLine);
      setData(res.money_plan);
      setError(null);
      return res;
    } finally {
      setIsRunningCfo(false);
    }
  }, []);

  return {
    data,
    isLoading,
    isRefreshing,
    isSaving,
    isRunningCfo,
    error,
    refresh: () => loadMoneyPlan(true, false),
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
