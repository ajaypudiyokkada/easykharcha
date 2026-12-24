import React, { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { StockItem } from '../api/stock';
import { ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  EMPTY_STOCK_ITEM_DRAFT,
  lowStockFixedQtyToBaseUnit,
  StockItemForm,
  stockItemToDraft,
  type StockItemDraft,
} from '../forms/StockItemForm';
import { validateStockItemDraft } from '../forms/validateStockItem';
import { strings } from '../strings';
import { packNameToSave } from '../forms/packs';
import { Banner, Button, ConfirmDialog, Sheet } from '../ui';
import { scrollToFirstError } from '../ui/scrollToError';
import { spacing } from '../theme/tokens';

const ss = strings.settings.stock;

function reasonsSentence(labels: string[]): string {
  if (labels.length <= 1) return labels.join('');
  return `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`;
}
const sl = strings.settings.stock.lowStock;

type Props = {
  visible: boolean;
  onClose: () => void;
  /** Called once the save succeeds, with a toast message to show. */
  onSaved: (message: string) => void;
  editingItem: StockItem;
  /** This business's other stock items — for the "you already have X" check and group chips. */
  existingItems: StockItem[];
  /** Step 43b1c2a: 'thresholds' renders only the low-stock threshold section and PATCHes only
   * those fields — for a Manager, who has `stockitems.thresholds_manage` but not
   * `stockitems.manage` and so can't reach the rest of this form. Defaults to the full edit. */
  mode?: 'full' | 'thresholds';
};

/**
 * Edit sheet for one stock item — Settings' "What you buy" list and Stock item detail's "Edit
 * item" button. Sends every field, not just the changed ones, so the form stays a plain controlled
 * component rather than needing to track a dirty subset. *Adding* a new item (Step 19) is inline
 * on the list screen itself now, not a sheet — see settings/stock.tsx and setup/3.tsx.
 */
export function StockItemSheet({
  visible,
  onClose,
  onSaved,
  editingItem,
  existingItems,
  mode = 'full',
}: Props) {
  const { authedFetch, businesses } = useAuth();
  const business = businesses[0];
  const thresholdsOnly = mode === 'thresholds';

  const [draft, setDraft] = useState<StockItemDraft>(EMPTY_STOCK_ITEM_DRAFT);
  const [errors, setErrors] = useState<ReturnType<typeof validateStockItemDraft>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [areas, setAreas] = useState<{ id: number; name: string }[]>([]);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [removing, setRemoving] = useState(false);
  const canRemove = !thresholdsOnly && Boolean(business?.permissions.includes('stockitems.manage'));
  const reasons = editingItem.history_reasons ?? [];
  const lockText = reasons.length
    ? ss.unitLockedBecause(reasonsSentence(reasons.map((r) => ss.historyWords[r] ?? r)))
    : undefined;

  const existingGroups = [...new Set(existingItems.map((item) => item.group).filter(Boolean))];

  useEffect(() => {
    if (!visible) return;
    setDraft(stockItemToDraft(editingItem));
    setErrors({});
    setFormError(null);
    if (business) {
      // The shelves, for the Shelf choice (a person who cannot manage stock never sees the sheet).
      authedFetch<{ areas: { id: number; name: string }[] }>(
        `/businesses/${business.id}/storage-areas/`,
      )
        .then((response) => setAreas(response.areas))
        .catch(() => setAreas([]));
    }
    // Only re-seed when the sheet opens or what it's editing changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, editingItem.id]);

  function mapError(err: unknown) {
    if (err instanceof ApiError && err.rowErrors && err.rowErrors[0]) {
      setFormError(err.rowErrors[0].message);
    } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
      setFormError(ss.errors.network);
    } else if (err instanceof ApiError) {
      setFormError(err.message || ss.errors.generic);
    } else {
      setFormError(ss.errors.generic);
    }
  }

  async function removeOrHide(kind: 'delete' | 'hide' | 'show') {
    if (!business) return;
    setFormError(null);
    setRemoving(true);
    try {
      const path = `/businesses/${business.id}/stock-items/${editingItem.id}/`;
      if (kind === 'delete') await authedFetch(path, { method: 'DELETE' });
      else await authedFetch(path, { method: 'PATCH', body: { active: kind === 'show' } });
      setConfirmDelete(false);
      onSaved(
        kind === 'delete' ? ss.deletedToast : kind === 'hide' ? ss.hiddenToast : ss.shownToast,
      );
    } catch (err) {
      setConfirmDelete(false);
      mapError(err);
    } finally {
      setRemoving(false);
    }
  }

  async function handleSave() {
    setFormError(null);
    const allErrors = validateStockItemDraft(
      draft,
      existingItems.filter((item) => item.id !== editingItem.id),
    );
    const nextErrors: typeof allErrors = thresholdsOnly
      ? {
          lowStockDaysOverride: allErrors.lowStockDaysOverride,
          lowStockFixedQty: allErrors.lowStockFixedQty,
        }
      : allErrors;
    setErrors(nextErrors);
    if (Object.values(nextErrors).some((message) => message)) scrollToFirstError();
    if (Object.values(nextErrors).some((message) => message) || !business) return;

    const thresholdFields = {
      low_stock_category: draft.lowStockCategory,
      low_stock_days_override: draft.lowStockDaysOverride.trim()
        ? Number(draft.lowStockDaysOverride.trim())
        : null,
      low_stock_fixed_qty: lowStockFixedQtyToBaseUnit(draft, editingItem),
    };

    setSaving(true);
    try {
      await authedFetch(`/businesses/${business.id}/stock-items/${editingItem.id}/`, {
        method: 'PATCH',
        body: thresholdsOnly
          ? thresholdFields
          : {
              name: draft.name.trim(),
              unit: draft.unit,
              pack_size_base_qty: draft.packSizeBaseQty.trim() || null,
              pack_name: packNameToSave(draft.packName),
              usual_price: draft.usualPrice.trim() || null,
              supplier: draft.supplier.trim(),
              shared: draft.shared,
              is_consumable: draft.isConsumable ?? undefined,
              count_frequency: draft.countFrequency ?? undefined,
              storage_area: draft.storageArea,
              goes_off: draft.goesOff,
              shelf_life_days:
                draft.goesOff && draft.shelfLifeDays.trim() ? Number(draft.shelfLifeDays) : null,
              group: draft.group.trim(),
              active: draft.active,
              ...thresholdFields,
            },
      });
      onSaved(thresholdsOnly ? sl.savedToast : ss.savedToast);
    } catch (err) {
      mapError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <Sheet
        visible={visible && !confirmDelete}
        onClose={onClose}
        title={thresholdsOnly ? sl.sheetTitle(editingItem.name) : ss.editSheetTitle}
      >
        {formError ? (
          <View style={styles.banner}>
            <Banner kind="error">{formError}</Banner>
          </View>
        ) : null}
        <View style={styles.formWrap}>
          <StockItemForm
            value={draft}
            onChange={(patch) => setDraft((current) => ({ ...current, ...patch }))}
            errors={errors}
            businessType={business?.business_type ?? ''}
            existingGroups={existingGroups}
            unitLocked={editingItem.unit_locked}
            unitLockedText={lockText}
            showActive={!thresholdsOnly}
            canManageThresholds={!thresholdsOnly}
            thresholdsOnly={thresholdsOnly}
            areas={areas}
          />
        </View>
        <Button
          label={thresholdsOnly ? sl.save : ss.save}
          variant="primary"
          onPress={handleSave}
          loading={saving}
        />
        {canRemove ? (
          <View style={styles.removeWrap}>
            {reasons.length === 0 ? (
              <Button
                label={ss.deleteItem}
                variant="secondary"
                onPress={() => setConfirmDelete(true)}
                disabled={removing}
              />
            ) : (
              <>
                <Banner kind="info">{ss.hideHelp}</Banner>
                <View style={styles.removeWrap}>
                  <Button
                    label={editingItem.active ? ss.hideItem : ss.showItem}
                    variant="secondary"
                    onPress={() => removeOrHide(editingItem.active ? 'hide' : 'show')}
                    loading={removing}
                  />
                </View>
              </>
            )}
          </View>
        ) : null}
      </Sheet>
      <ConfirmDialog
        visible={confirmDelete}
        title={ss.deleteTitle(editingItem.name)}
        body={
          editingItem.used_in_dishes_count > 0
            ? `${ss.deleteUsedIn(editingItem.used_in_dishes_count)} ${ss.deleteBody}`
            : ss.deleteBody
        }
        confirmLabel={ss.deleteConfirm}
        cancelLabel={ss.deleteCancel}
        confirmLoading={removing}
        onConfirm={() => removeOrHide('delete')}
        onCancel={() => setConfirmDelete(false)}
      />
    </>
  );
}

const styles = StyleSheet.create({
  banner: {
    marginBottom: spacing.md,
  },
  formWrap: {
    marginBottom: spacing.lg,
  },
  removeWrap: {
    marginTop: spacing.md,
  },
});
