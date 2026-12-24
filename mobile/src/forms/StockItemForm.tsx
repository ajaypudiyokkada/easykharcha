import React, { useRef, useState } from 'react';
import { Pressable, StyleSheet, View, type TextInput } from 'react-native';

import type { StockItem } from '../api/stock';
import type { UnitValue } from '../constants/units';
import {
  LOW_STOCK_CATEGORIES,
  LOW_STOCK_CATEGORY_DEFAULT_DAYS,
  type LowStockCategoryValue,
} from '../constants/lowStockCategories';
import { sectorCopyFor } from '../sectorCopy';
import { strings } from '../strings';
import { convertEntryQuantity, displayQuantity, unitFamily } from '../units';
import { QuantityInput } from './QuantityInput';
import { guessStockGroup, guessUnit, stockGroupChoices } from './unitGuess';
import { PackSizeField } from './PackSizeField';
import { LOOSE_PACK } from './packs';
import { UnitPicker } from './UnitPicker';
import { Banner, Small, TextField, Toggle } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { colours, fonts, radii, spacing } from '../theme/tokens';

const s3 = strings.setup.step3;
const ss = strings.settings.stock;
const sl = strings.settings.stock.lowStock;

export type StockItemDraft = {
  name: string;
  unit: UnitValue | '';
  /** "1 pack = N base units" (e.g. 500 for "1 packet = 500 g") — set once, never locked. */
  packSizeBaseQty: string;
  /** crate, box, case, carton or pack — what one pack is called. */
  packName: string;
  usualPrice: string;
  supplier: string;
  shared: boolean;
  /** Kitchen consumable (salt, spices, oil...). null on a new item: the name decides, and the
   * toggle only appears once the item exists. */
  isConsumable: boolean | null;
  /** C1: counted every day or once a week; null on a new item (it joins the list when set up). */
  countFrequency: 'daily' | 'weekly' | null;
  /** C2: the shelf (storage area id); undefined on a new item. */
  storageArea: number | null | undefined;
  goesOff: boolean;
  shelfLifeDays: string;
  group: string;
  active: boolean;
  lowStockCategory: LowStockCategoryValue;
  lowStockDaysOverride: string;
  lowStockFixedQty: string;
  /** null means "the item's own base unit" — same convention as every other QuantityInput field. */
  lowStockFixedQtyEntryUnit: string | null;
};

export const EMPTY_STOCK_ITEM_DRAFT: StockItemDraft = {
  name: '',
  unit: '',
  packSizeBaseQty: '',
  packName: LOOSE_PACK,
  usualPrice: '',
  supplier: '',
  shared: false,
  isConsumable: null,
  countFrequency: null,
  storageArea: undefined,
  goesOff: false,
  shelfLifeDays: '',
  group: '',
  active: true,
  lowStockCategory: 'dry_staples',
  lowStockDaysOverride: '',
  lowStockFixedQty: '',
  lowStockFixedQtyEntryUnit: null,
};

export function stockItemToDraft(item: StockItem): StockItemDraft {
  const [fixedQtyValue, fixedQtyUnit] =
    item.low_stock_fixed_qty != null
      ? displayQuantity(Number(item.low_stock_fixed_qty), item.unit)
      : [null, null];
  return {
    name: item.name,
    unit: item.unit as UnitValue,
    packSizeBaseQty: item.pack_size_base_qty ?? '',
    packName: item.pack_size_base_qty ? item.pack_name || 'pack' : LOOSE_PACK,
    usualPrice: item.usual_price ?? '',
    supplier: item.supplier,
    shared: item.shared,
    isConsumable: item.is_consumable,
    countFrequency: item.count_frequency,
    storageArea: item.storage_area,
    goesOff: item.goes_off,
    shelfLifeDays: item.shelf_life_days != null ? String(item.shelf_life_days) : '',
    group: item.group,
    active: item.active,
    lowStockCategory: (item.low_stock_category || 'dry_staples') as LowStockCategoryValue,
    lowStockDaysOverride:
      item.low_stock_days_override != null ? String(item.low_stock_days_override) : '',
    lowStockFixedQty: fixedQtyValue != null ? String(fixedQtyValue) : '',
    lowStockFixedQtyEntryUnit: fixedQtyUnit,
  };
}

/** `low_stock_fixed_qty` converted from the draft's chosen entry unit down to the item's base
 * unit — the field the backend stores and expects (no `entry_unit` companion field there, unlike
 * purchases/counts/wastage/ingredients). null if left blank. */
export function lowStockFixedQtyToBaseUnit(
  draft: StockItemDraft,
  stockItem: { unit: string; unit_family: string; pack_size_base_qty: string | number | null },
): number | null {
  const trimmed = draft.lowStockFixedQty.trim();
  if (!trimmed) return null;
  return convertEntryQuantity(Number(trimmed), draft.lowStockFixedQtyEntryUnit, stockItem);
}

/** A fresh draft pre-filled with this business type's default unit — used everywhere a brand-new
 * stock item is started (not editing an existing one, which keeps its own unit). */
export function emptyStockItemDraft(businessType: string): StockItemDraft {
  return { ...EMPTY_STOCK_ITEM_DRAFT, unit: sectorCopyFor(businessType).defaultUnit };
}

type Props = {
  value: StockItemDraft;
  onChange: (patch: Partial<StockItemDraft>) => void;
  errors?: {
    name?: string;
    unit?: string;
    usualPrice?: string;
    packSizeBaseQty?: string;
    shelfLifeDays?: string;
    lowStockDaysOverride?: string;
    lowStockFixedQty?: string;
  };
  /** Drives every sector-varying placeholder, unit list and toggle wording — see sectorCopy.ts. */
  businessType: string;
  /** True once this item has purchase/count/wastage/sale history — picking a different unit
   * *family* (not just its kg/g/tonne-style alias) would be rejected on save, so this shows a
   * heads-up instead of only an error after the fact. Never set for a brand-new item. */
  unitLocked?: boolean;
  /** Overrides the default locked-unit sentence with one naming the real reasons. */
  unitLockedText?: string;
  /** Settings' edit sheet shows this; the wizard's "add your own" form never does. */
  showActive?: boolean;
  /** This business's existing stock-item groups (from whatever list the caller already loaded),
   * offered as quick-pick chips alongside the business type's own starter set shown when there are
   * none yet. */
  existingGroups?: string[];
  /** Attached to the name field so a caller (see hooks/useInstantAdd.ts) can refocus it after a
   * successful add, ready for the next item with no extra tap. */
  nameFieldRef?: React.Ref<TextInput>;
  /** Step 20's starter-pack picker "Add your own": name, unit and group only — a catalogue entry
   * has no price/supplier/shared/perishable guess worth asking for up front, so those stay editable
   * later from Stock instead. */
  minimal?: boolean;
  /** Step 43b1c2a: shows the low-stock threshold section — only with `stockitems.thresholds_manage`
   * (Owner always has it; Manager has it without `stockitems.manage`, so sees this section alone,
   * via `thresholdsOnly` below, not the rest of this form). */
  canManageThresholds?: boolean;
  /** Renders ONLY the threshold section, nothing else — the Manager's "Low-stock alert" sheet,
   * which can set thresholds but not rename/re-price/deactivate the item. */
  thresholdsOnly?: boolean;
  /** The business's shelves, for the Shelf choice on an existing item. */
  areas?: { id: number; name: string }[];
};

/** The stock-item fields shared by setup/3's "add your own" and Settings' "What you buy" add/edit
 * sheet — name, unit, usual price, supplier, shared, perishable (+ shelf life), group, and
 * optionally active. No Save/Add button here — the caller owns that, since the two contexts save
 * differently. */
export function StockItemForm({
  value,
  onChange,
  errors,
  businessType,
  unitLocked,
  unitLockedText,
  showActive,
  existingGroups,
  nameFieldRef,
  minimal,
  canManageThresholds,
  thresholdsOnly,
  areas,
}: Props) {
  const cfg = sectorCopyFor(businessType);
  // A guess from the name only fills what the owner hasn't chosen themselves (new items only).
  const unitTouched = useRef(false);
  const autoGroup = useRef('');
  const [showMoreOptions, setShowMoreOptions] = useState(() => cfg.goesOffDefault || value.goesOff);

  const groupSuggestions = stockGroupChoices(existingGroups);

  function handleChange(patch: Partial<StockItemDraft>) {
    const next = { ...patch };
    if (!showActive && 'name' in patch) {
      const name = patch.name ?? '';
      if (!unitTouched.current) {
        const unit = guessUnit(name, value.group);
        if (unit) next.unit = unit;
      }
      if (!value.group.trim() || value.group === autoGroup.current) {
        const group = guessStockGroup(name);
        autoGroup.current = group;
        next.group = group;
      }
    }
    onChange(withPackReset(next));
  }

  // A different kind of unit (Count → Weight) makes the old pack meaningless: back to loose.
  function withPackReset(patch: Partial<StockItemDraft>): Partial<StockItemDraft> {
    if (
      patch.unit !== undefined &&
      value.unit &&
      unitFamily(patch.unit) !== unitFamily(value.unit)
    ) {
      return { ...patch, packName: LOOSE_PACK, packSizeBaseQty: '' };
    }
    return patch;
  }

  // "Bought in": Loose (the default) or a named pack, for every kind of unit. The pack question
  // ("1 crate = how many cans / kg") is only asked once a pack is picked.
  const canSetPackSize = !!value.unit;

  const thresholdStockItem = {
    unit: value.unit || 'g',
    unit_family: value.unit ? unitFamily(value.unit) : 'weight',
    pack_size_base_qty: value.packSizeBaseQty || null,
  };
  const effectiveDays = value.lowStockDaysOverride.trim()
    ? Number(value.lowStockDaysOverride.trim())
    : LOW_STOCK_CATEGORY_DEFAULT_DAYS[value.lowStockCategory];
  const fixedQtyTrimmed = value.lowStockFixedQty.trim();
  const effectiveThresholdText = fixedQtyTrimmed
    ? sl.effectiveFixed(fixedQtyTrimmed, value.lowStockFixedQtyEntryUnit || value.unit || '')
    : sl.effectiveDays(effectiveDays);

  const lowStockSection =
    canManageThresholds || thresholdsOnly ? (
      <View style={styles.field}>
        <Small style={styles.unitLabel}>{sl.title}</Small>
        <View style={styles.field}>
          <Small style={styles.unitFamilyLabel}>{sl.categoryLabel}</Small>
          <View style={styles.unitRow}>
            {LOW_STOCK_CATEGORIES.map((cat) => {
              const selected = value.lowStockCategory === cat.value;
              return (
                <Pressable
                  key={cat.value}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: selected }}
                  onPress={() => onChange({ lowStockCategory: cat.value })}
                  style={[styles.unitChip, selected ? styles.unitChipSelected : null]}
                >
                  <Small style={selected ? styles.unitChipTextSelected : styles.unitChipText}>
                    {cat.label}
                  </Small>
                </Pressable>
              );
            })}
          </View>
        </View>
        <TextField
          label={sl.overrideLabel}
          value={value.lowStockDaysOverride}
          onChangeText={(lowStockDaysOverride) => onChange({ lowStockDaysOverride })}
          placeholder={sl.overridePlaceholder}
          keyboardType="number-pad"
          error={errors?.lowStockDaysOverride}
        />
        <QuantityInput
          label={sl.fixedQtyLabel}
          quantity={value.lowStockFixedQty}
          onQuantityChange={(lowStockFixedQty) => onChange({ lowStockFixedQty })}
          entryUnit={value.lowStockFixedQtyEntryUnit}
          onEntryUnitChange={(lowStockFixedQtyEntryUnit) => onChange({ lowStockFixedQtyEntryUnit })}
          stockItem={thresholdStockItem}
          error={errors?.lowStockFixedQty}
        />
        <Banner kind="info">{effectiveThresholdText}</Banner>
      </View>
    ) : null;

  if (thresholdsOnly) {
    return <View style={styles.field}>{lowStockSection}</View>;
  }

  return (
    <View style={styles.field}>
      <TextField
        ref={nameFieldRef}
        label={s3.nameLabel}
        value={value.name}
        onChangeText={(name) => handleChange({ name })}
        placeholder={cfg.stockNamePlaceholder}
        maxLength={120}
        error={errors?.name}
      />

      <View style={styles.field}>
        <UnitPicker
          value={value.unit}
          onChange={(unit) => {
            unitTouched.current = true;
            onChange(withPackReset({ unit }));
          }}
          error={errors?.unit}
        />
        {unitLocked ? (
          <View style={styles.lockBanner}>
            <Banner kind="info">{unitLockedText ?? s3.unitLockedMessage}</Banner>
          </View>
        ) : null}
      </View>

      {!minimal && canSetPackSize ? (
        <PackSizeField
          packName={value.packName}
          onPackName={(packName) => onChange({ packName })}
          size={value.packSizeBaseQty}
          onSize={(packSizeBaseQty) => onChange({ packSizeBaseQty })}
          unit={value.unit}
          error={errors?.packSizeBaseQty}
        />
      ) : null}

      {!minimal ? (
        <>
          <TextField
            label={s3.priceLabel}
            value={value.usualPrice}
            onChangeText={(usualPrice) => onChange({ usualPrice })}
            placeholder={s3.pricePlaceholder}
            keyboardType="decimal-pad"
            error={errors?.usualPrice}
          />

          <TextField
            label={s3.supplierLabel}
            value={value.supplier}
            onChangeText={(supplier) => onChange({ supplier })}
            placeholder={s3.supplierPlaceholder}
          />

          <Toggle
            title={s3.sharedToggle}
            helpText={s3.sharedHelp(cfg.sharedToggleHelp)}
            value={value.shared}
            onChange={(shared) => onChange({ shared })}
          />

          {value.countFrequency !== null ? (
            <View style={styles.choiceBlock}>
              <Small style={styles.choiceLabel}>{strings.countingSetup.countFrequency}</Small>
              <View style={styles.choiceRow}>
                {(['daily', 'weekly'] as const).map((frequency) => {
                  const on = value.countFrequency === frequency;
                  return (
                    <Pressable
                      key={frequency}
                      accessibilityRole="radio"
                      accessibilityState={{ selected: on }}
                      onPress={() => onChange({ countFrequency: frequency })}
                      style={[styles.choice, on && styles.choiceOn]}
                    >
                      <Small style={styles.choiceText}>{strings.countingSetup[frequency]}</Small>
                    </Pressable>
                  );
                })}
              </View>
            </View>
          ) : null}

          {value.storageArea !== undefined && areas && areas.length > 0 ? (
            <View style={styles.choiceBlock}>
              <Small style={styles.choiceLabel}>{strings.countingSetup.shelf}</Small>
              <View style={styles.choiceRow}>
                {areas.map((area) => {
                  const on = value.storageArea === area.id;
                  return (
                    <Pressable
                      key={area.id}
                      accessibilityRole="radio"
                      accessibilityState={{ selected: on }}
                      onPress={() => onChange({ storageArea: area.id })}
                      style={[styles.choice, on && styles.choiceOn]}
                    >
                      <Small style={styles.choiceText}>{area.name}</Small>
                    </Pressable>
                  );
                })}
              </View>
            </View>
          ) : null}

          {value.isConsumable !== null ? (
            <Toggle
              title={strings.mainItems.consumableToggle}
              helpText={strings.mainItems.consumableHelp}
              value={value.isConsumable}
              onChange={(isConsumable) => onChange({ isConsumable })}
            />
          ) : null}

          {cfg.goesOffDefault ? (
            <>
              <Toggle
                title={cfg.goesOffQuestion}
                value={value.goesOff}
                onChange={(goesOff) => onChange({ goesOff })}
              />
              {value.goesOff ? (
                <TextField
                  label={s3.shelfLifeLabel}
                  value={value.shelfLifeDays}
                  onChangeText={(shelfLifeDays) => onChange({ shelfLifeDays })}
                  placeholder={s3.shelfLifePlaceholder}
                  keyboardType="number-pad"
                  error={errors?.shelfLifeDays}
                />
              ) : null}
            </>
          ) : (
            <View style={styles.field}>
              <Pressable accessibilityRole="button" onPress={() => setShowMoreOptions((s) => !s)}>
                <Small style={styles.disclosureText}>
                  {showMoreOptions ? s3.fewerOptions : s3.moreOptions}
                </Small>
              </Pressable>
              {showMoreOptions ? (
                <>
                  <Toggle
                    title={cfg.goesOffQuestion}
                    value={value.goesOff}
                    onChange={(goesOff) => onChange({ goesOff })}
                  />
                  {value.goesOff ? (
                    <TextField
                      label={s3.shelfLifeLabel}
                      value={value.shelfLifeDays}
                      onChangeText={(shelfLifeDays) => onChange({ shelfLifeDays })}
                      placeholder={s3.shelfLifePlaceholder}
                      keyboardType="number-pad"
                      error={errors?.shelfLifeDays}
                    />
                  ) : null}
                </>
              ) : null}
            </View>
          )}
        </>
      ) : null}

      <View style={styles.field}>
        <TextField
          label={s3.groupLabel}
          value={value.group}
          onChangeText={(group) => onChange({ group })}
          placeholder={cfg.stockGroupPlaceholder}
          maxLength={40}
        />
        <View style={styles.unitRow}>
          {groupSuggestions.map((group) => {
            const selected = group.toLowerCase() === value.group.trim().toLowerCase();
            return (
              <Pressable
                key={group}
                accessibilityRole="radio"
                accessibilityState={{ checked: selected }}
                onPress={() => onChange({ group })}
                style={[styles.groupChip, selected ? styles.groupChipSelected : null]}
              >
                <Small style={selected ? styles.groupChipTextSelected : styles.groupChipText}>
                  {group}
                </Small>
              </Pressable>
            );
          })}
        </View>
      </View>

      {showActive ? (
        <Toggle
          title={ss.activeToggle}
          value={value.active}
          onChange={(active) => onChange({ active })}
        />
      ) : null}

      {lowStockSection}
    </View>
  );
}

const styles = StyleSheet.create({
  choiceBlock: { gap: spacing.xs },
  choiceLabel: { fontFamily: fonts.bodyExtraBold },
  choiceRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  choice: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  choiceOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  choiceText: { fontFamily: fonts.bodyBold },
  field: {
    minWidth: 0,
    maxWidth: '100%',
    gap: spacing.sm,
  },
  unitLabel: {
    fontFamily: fonts.bodyExtraBold,
  },
  unitFamilyBlock: {
    gap: spacing.xs,
  },
  unitFamilyLabel: {
    color: colours.muted,
  },
  lockBanner: {
    marginTop: spacing.xs,
  },
  disclosureText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    minHeight: MIN_TOUCH_TARGET,
    textAlignVertical: 'center',
  },
  unitRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  unitChip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  unitChipSelected: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  unitChipText: {
    color: colours.text,
  },
  unitChipTextSelected: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
  },
  groupChip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.md,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  groupChipSelected: { borderColor: colours.primary, backgroundColor: colours.mint },
  groupChipText: {
    color: colours.muted,
  },
  groupChipTextSelected: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  errorText: {
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
  },
});
