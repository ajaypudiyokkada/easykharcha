import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { CountsTodayStatus } from '../../src/api/counts';
import type { EkApplyResult, EkSetupRun } from '../../src/api/ekSetup';
import type { SellItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { QuantityInput } from '../../src/forms/QuantityInput';
import {
  addBaseLine,
  addBestSeller,
  addCustomBase,
  addFamilyOtherLine,
  blankAmountLines,
  addUsedInDish,
  bestSellerKeyForDish,
  buildApplyPayload,
  draftFromResult,
  ekAppliedCoverageStorage,
  ekSetupDraftStorage,
  removeBaseLine,
  removeFamilyOtherLine,
  removeUsedInDish,
  setStep,
  toggleBaseKeep,
  baseIsUsed,
  ekRemovedBases,
  toggleBestSeller,
  unitStockItemFor,
  updateBaseLine,
  updateFamilyBaseUse,
  updateFamilyMainQty,
  updateFamilyOtherLine,
  updateUsedInPortion,
  type EkBaseDraft,
  type EkRecipeIngredientDraft,
  type EkFamilyDraft,
  type EkSetupDraft,
  matchTypedIngredient,
  setFamilyMain,
  type ExistingStockItem,
} from '../../src/screens/ekSetupStore';
import { sectorCopyFor } from '../../src/sectorCopy';
import { strings } from '../../src/strings';
import {
  Banner,
  Body,
  Button,
  Checkbox,
  GroupedList,
  Heading,
  Icon,
  Screen,
  Sheet,
  Small,
  StepHeader,
  TextField,
} from '../../src/ui';
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';

const sek = strings.menuScan.ek;

const POLL_INTERVAL_MS = 2000;
// Step EK-4c-1b: a real run takes 100+ seconds (longer for a bigger menu) — the plain progress
// screen alone covers that. SLOW_AFTER_MS only adds a reassuring line once a run runs long even by
// that standard; STUCK_AFTER_MS is the much later point (minutes, not seconds) where something has
// likely actually gone wrong and Retry / Continue without EK suggestions are offered. Both are
// env-overridable so a test can shrink them instead of waiting for real.
const SLOW_AFTER_MS = Number(process.env.EXPO_PUBLIC_EK_SETUP_SLOW_AFTER_MS) || 60_000;
const STUCK_AFTER_MS = Number(process.env.EXPO_PUBLIC_EK_SETUP_STUCK_AFTER_MS) || 360_000;

type Phase = 'starting' | 'progress' | 'ready';

const STAGE_ORDER = ['reading', 'best_sellers', 'recipes', 'ingredients'] as const;

export default function MenuScanEk() {
  const router = useRouter();
  const { status, businesses, authedFetch, refreshMe } = useAuth();
  const params = useLocalSearchParams<{
    businessId?: string;
    scanId?: string;
    returnTo?: string;
    count?: string;
  }>();
  const returnTo = params.returnTo === 'settings' ? 'settings' : 'onboarding';
  const business = businesses.find((b) => String(b.id) === params.businessId) ?? businesses[0];
  const scanId = Number(params.scanId);
  const dishCount = Number(params.count ?? '0');

  const [phase, setPhase] = useState<Phase>('starting');
  const [run, setRun] = useState<EkSetupRun | null>(null);
  const [startError, setStartError] = useState<'unavailable' | 'limit' | 'failed' | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [draft, setDraft] = useState<EkSetupDraft | null>(null);
  const [draftReady, setDraftReady] = useState(false);
  const [sellItems, setSellItems] = useState<SellItem[] | null>(null);
  // The business's own stock items, so a typed-in "new" ingredient can be matched to one it has.
  const [existingItems, setExistingItems] = useState<ExistingStockItem[] | null>(null);
  const [editingBase, setEditingBase] = useState<EkBaseDraft | null>(null);
  const [addingBase, setAddingBase] = useState(false);
  const [newBaseName, setNewBaseName] = useState('');
  // Step EK-4c-1b: bumped by retryStart to re-run the effect below from scratch — Retry restarts
  // the whole start-and-poll cycle instead of issuing its own separate POST, so a run that failed
  // (or is stuck) resumes exactly the same way a first attempt would, including picking up a
  // "done" result returned instantly by the retried start call.
  const [attempt, setAttempt] = useState(0);
  const [showApply, setShowApply] = useState(false);
  const stopped = useRef(false);

  // Start (idempotent — a repeat POST just returns the existing run) then poll GET until the run
  // leaves queued/running. Re-runs from scratch whenever `attempt` changes (see retryStart).
  useEffect(() => {
    if (!business || !scanId) return;
    stopped.current = false;
    const startedAt = Date.now();
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      if (stopped.current) return;
      try {
        const latest = await authedFetch<EkSetupRun>(
          `/businesses/${business!.id}/ai/menu-scans/${scanId}/ek-setup/`,
        );
        if (stopped.current) return;
        setRun(latest);
        setPhase('progress');
        if (latest.status === 'done' || latest.status === 'failed') return;
      } catch {
        // A transient hiccup mid-poll isn't a failure — just try again next tick.
      }
      setElapsedMs(Date.now() - startedAt);
      timer = setTimeout(poll, POLL_INTERVAL_MS);
    }

    async function start() {
      try {
        const started = await authedFetch<EkSetupRun>(
          `/businesses/${business!.id}/ai/menu-scans/${scanId}/ek-setup/`,
          { method: 'POST' },
        );
        if (stopped.current) return;
        setRun(started);
        setPhase('progress');
        if (started.status === 'done' || started.status === 'failed') return;
        timer = setTimeout(poll, POLL_INTERVAL_MS);
      } catch (err) {
        if (stopped.current) return;
        if (err instanceof ApiError && err.status === 429) setStartError('limit');
        else if (err instanceof ApiError && err.status === 503) setStartError('unavailable');
        else setStartError('failed');
        setPhase('progress');
      }
    }

    start();
    return () => {
      stopped.current = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business?.id, scanId, attempt]);

  // Once the run is done, resume a saved draft or seed a fresh one from the result.
  useEffect(() => {
    if (!business || !scanId || !run || run.status !== 'done' || draftReady) return;
    setDraftReady(true);
    ekSetupDraftStorage.load(business.id, scanId).then(async (saved) => {
      if (saved) {
        setDraft(saved);
      } else if (run.best_sellers && run.bases && run.ingredients) {
        const removedBases = await ekRemovedBases.load(business.id);
        const fresh = draftFromResult({
          best_sellers: run.best_sellers,
          bases: run.bases,
          families: run.families ?? [],
          ingredients: run.ingredients,
          estimate_note: run.estimate_note ?? '',
          incomplete: Boolean(run.incomplete),
          dishes_without_suggestion: run.dishes_without_suggestion ?? [],
        });
        // A batch the owner removed before is not suggested again.
        setDraft({
          ...fresh,
          bases: fresh.bases.filter((b) => !removedBases.includes(b.name.trim().toLowerCase())),
        });
      }
      setPhase('ready');
    });
  }, [business, scanId, run, draftReady]);

  // Persist every draft change (best-effort, fire-and-forget).
  useEffect(() => {
    if (!business || !scanId || !draft) return;
    ekSetupDraftStorage.save(business.id, scanId, draft);
  }, [business, scanId, draft]);

  useEffect(() => {
    if (!business) return;
    authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`)
      .then(setSellItems)
      .catch(() => setSellItems([]));
    authedFetch<ExistingStockItem[]>(`/businesses/${business.id}/stock-items/?include_inactive=1`)
      .then(setExistingItems)
      .catch(() => setExistingItems([]));
  }, [business, authedFetch]);

  // Once, before the owner has moved past the first step: dishes that already have a recipe start
  // unticked ("Already set up"), and every dish that has no recipe yet (the ones this scan just
  // added) is listed and ticked, even when the AI didn't name it a best seller.
  const adjustedForRecipes = useRef(false);
  useEffect(() => {
    if (adjustedForRecipes.current || !draft || !sellItems) return;
    adjustedForRecipes.current = true;
    if (draft.step > 1) return;
    const hasRecipe = (i: SellItem) => i.ingredients.length > 0 || i.bases.length > 0;
    const done = new Set(sellItems.filter(hasRecipe).map((i) => i.id));
    const fresh = sellItems.filter((i) => !hasRecipe(i));
    setDraft((d) => {
      if (!d) return d;
      let next: EkSetupDraft = {
        ...d,
        bestSellers: d.bestSellers.map((p) =>
          p.dishId != null && done.has(p.dishId)
            ? { ...p, selected: false }
            : p.dishId != null && fresh.some((i) => i.id === p.dishId)
              ? { ...p, selected: true }
              : p,
        ),
      };
      for (const dish of fresh) {
        next = addBestSeller(next, { dishId: dish.id, name: dish.name });
      }
      return next;
    });
  }, [draft, sellItems]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut') {
    return <Redirect href="/login" />;
  }
  if (!business || !scanId) {
    return <Redirect href="/home" />;
  }

  const sector = sectorCopyFor(business.business_type);
  const donePath = `/menu-scan/done?businessId=${business.id}&returnTo=${returnTo}&count=${dishCount}`;

  // Step O2: EK failed (or was declined) — the owner must not be left with an empty kitchen, so
  // fall back to the DIY "What you buy" step instead of continuing on as if nothing needed doing.
  // Dishes still exist from the menu scan either way, so "What you sell" (4) is still skippable.
  async function continueWithoutEk() {
    if (returnTo !== 'onboarding') {
      router.replace(donePath);
      return;
    }
    try {
      await authedFetch(`/businesses/${business.id}/onboarding/4/`, {
        method: 'PATCH',
        body: { status: 'done' },
      });
      await authedFetch(`/businesses/${business.id}/`, {
        method: 'PATCH',
        body: { onboarding_step: 2 },
      });
      await refreshMe();
    } catch {
      // Best-effort — setup/2 re-derives everything it needs from the business itself.
    }
    router.replace('/setup/2');
  }

  function retryStart() {
    setStartError(null);
    setPhase('starting');
    setRun(null);
    setElapsedMs(0);
    setDraftReady(false);
    setAttempt((a) => a + 1);
  }

  // --- Progress / error states -------------------------------------------------------------
  if (startError) {
    const message =
      startError === 'limit'
        ? sek.progress.capReached(sector.sellNounPlural)
        : startError === 'unavailable'
          ? sek.progress.unavailable(sector.sellNounPlural)
          : sek.progress.failed;
    return (
      <Screen>
        <Banner kind={startError === 'failed' ? 'error' : 'warning'}>{message}</Banner>
        <View style={styles.actions}>
          {startError === 'failed' ? (
            <Button label={sek.progress.tryAgain} onPress={retryStart} />
          ) : null}
          <Button
            label={sek.progress.continueWithout}
            variant="secondary"
            onPress={continueWithoutEk}
          />
        </View>
      </Screen>
    );
  }

  if (run?.status === 'failed') {
    return (
      <Screen>
        <Banner kind="error">{sek.progress.failed}</Banner>
        <View style={styles.actions}>
          <Button label={sek.progress.tryAgain} onPress={retryStart} />
          <Button
            label={sek.progress.continueWithout}
            variant="secondary"
            onPress={continueWithoutEk}
          />
        </View>
      </Screen>
    );
  }

  // Only still-queued/running work can be "stuck" — once the run is actually done (or failed,
  // handled above), elapsedMs may still read past STUCK_AFTER_MS from the last tick before the
  // poll loop stopped, but there is nothing left to retry: fall straight through to the batches
  // screen below instead of flashing the stuck banner on the way there.
  const runIsActive = !run || run.status === 'queued' || run.status === 'running';
  if (runIsActive && elapsedMs >= STUCK_AFTER_MS && phase === 'progress') {
    return (
      <Screen>
        <Banner kind="warning">{sek.progress.stuckBanner}</Banner>
        <View style={styles.actions}>
          <Button label={sek.progress.tryAgain} onPress={retryStart} />
          <Button
            label={sek.progress.continueWithout}
            variant="secondary"
            onPress={continueWithoutEk}
          />
        </View>
      </Screen>
    );
  }

  if (phase !== 'ready' || !draft) {
    return (
      <Screen>
        <View style={styles.centre}>
          <ActivityIndicator size="large" color={colours.primary} />
          <Heading level={2} style={styles.title}>
            {sek.progress.title}
          </Heading>
          <View style={styles.stageList}>
            {STAGE_ORDER.map((stage, index) => {
              const current = Math.max(0, STAGE_ORDER.indexOf(run?.stage || 'reading'));
              const state = index < current ? 'done' : index === current ? 'now' : 'later';
              return (
                <Small
                  key={stage}
                  style={state === 'now' ? styles.stageNow : styles.stageOther}
                  accessibilityLabel={sek.progress.stages[stage]}
                >
                  {state === 'done' ? '\u2713 ' : ''}
                  {sek.progress.stages[stage]}
                </Small>
              );
            })}
          </View>
          {elapsedMs >= SLOW_AFTER_MS ? (
            <Small style={styles.muted}>{sek.progress.takingAWhile}</Small>
          ) : null}
        </View>
      </Screen>
    );
  }

  // --- Ready: batches (step 1) / best sellers (step 2) --------------------------------------
  function update(mutator: (d: EkSetupDraft) => EkSetupDraft) {
    setDraft((current) => (current ? mutator(current) : current));
  }

  if (showApply) {
    return (
      <ApplyStep
        draft={draft}
        business={business}
        scanId={scanId}
        returnTo={returnTo}
        dishCount={dishCount}
        onBack={() => setShowApply(false)}
      />
    );
  }

  const incompleteNotice =
    draft.dishesWithoutSuggestion.length > 0
      ? sek.progress.incompleteNotice(draft.dishesWithoutSuggestion.length)
      : null;

  if (draft.step === 1) {
    return (
      <Screen
        bottomBar={
          <Button label={sek.batches.continueLabel} onPress={() => update((d) => setStep(d, 2))} />
        }
      >
        <StepHeader current={1} total={4} label={sek.stepHeader(1)} />
        <Heading level={1}>{sek.batches.title}</Heading>
        <Small style={styles.muted}>{sek.batches.subtitle}</Small>
        {incompleteNotice ? <Banner kind="info">{incompleteNotice}</Banner> : null}

        {draft.bases.filter((base) => baseIsUsed(draft, base)).length === 0 ? (
          <Body style={styles.muted}>{sek.batches.none}</Body>
        ) : null}

        <View style={styles.list}>
          {draft.bases
            .filter((base) => baseIsUsed(draft, base))
            .map((base) => (
              <BatchRow
                key={base.key}
                base={base}
                onPress={() => setEditingBase(base)}
                onToggleKeep={() => {
                  ekRemovedBases.set(business.id, base.name, base.keep);
                  update((d) => toggleBaseKeep(d, base.key));
                }}
              />
            ))}
        </View>

        {addingBase ? (
          <View style={styles.addBaseRow}>
            <TextField
              label={sek.batches.addOwnTitle}
              value={newBaseName}
              onChangeText={setNewBaseName}
              placeholder={sek.batches.addOwnPlaceholder}
            />
            <Button
              label={sek.batches.addOwn}
              onPress={() => {
                if (!newBaseName.trim()) return;
                update((d) => addCustomBase(d, newBaseName));
                setNewBaseName('');
                setAddingBase(false);
              }}
            />
          </View>
        ) : (
          <Pressable
            accessibilityRole="button"
            onPress={() => setAddingBase(true)}
            style={styles.addButton}
          >
            <Icon name="plus" size={18} colour={colours.primary} />
            <Body style={styles.addButtonText}>{sek.batches.addOwnLink}</Body>
          </Pressable>
        )}

        {editingBase ? (
          <BatchDetailSheet
            base={draft.bases.find((b) => b.key === editingBase.key) ?? editingBase}
            draft={draft}
            sellItems={sellItems ?? []}
            existingItems={existingItems}
            onClose={() => setEditingBase(null)}
            onChange={update}
          />
        ) : null}
      </Screen>
    );
  }

  if (draft.step === 3) {
    return (
      <RecipesStep
        draft={draft}
        existingItems={existingItems}
        onBack={() => update((d) => setStep(d, 2))}
        onChange={update}
        onFinish={() => setShowApply(true)}
      />
    );
  }

  // Step 2: best sellers
  const selectedDishIds = new Set(draft.bestSellers.filter((p) => p.selected).map((p) => p.dishId));
  const bestSellerDishIds = new Set(draft.bestSellers.map((p) => p.dishId));
  const otherDishes = (sellItems ?? []).filter((item) => !bestSellerDishIds.has(item.id));

  return (
    <BestSellersStep
      draft={draft}
      sellItems={sellItems ?? []}
      otherDishes={otherDishes}
      onBack={() => update((d) => setStep(d, 1))}
      onToggle={(key) => update((d) => toggleBestSeller(d, key))}
      onAdd={(dish) => update((d) => addBestSeller(d, dish))}
      onFinish={() => update((d) => setStep(d, 3))}
      selectedCount={selectedDishIds.size}
    />
  );
}

function BatchRow({
  base,
  onPress,
  onToggleKeep,
}: {
  base: EkBaseDraft;
  onPress: () => void;
  onToggleKeep: () => void;
}) {
  const ingredientNames = base.formula.map((line) => line.name);
  const preview =
    ingredientNames.length > 3
      ? `${ingredientNames.slice(0, 3).join(', ')} + ${ingredientNames.length - 3} more`
      : ingredientNames.join(', ');
  return (
    <View style={[styles.batchRow, !base.keep && styles.batchRowRemoved]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={base.name}
        onPress={onPress}
        style={styles.batchRowMain}
      >
        <Body style={styles.batchName}>{base.name}</Body>
        {preview ? <Small style={styles.batchMeta}>{preview}</Small> : null}
        <Small style={styles.batchMeta}>{sek.batches.usedInDishes(base.dishes.length)}</Small>
      </Pressable>
      <View style={styles.keepBox}>
        <View style={[styles.keepChip, base.keep ? styles.keepChipOn : styles.keepChipOff]}>
          <Small style={base.keep ? styles.keepChipTextOn : styles.keepChipTextOff}>
            {base.keep ? sek.batches.kept : sek.batches.removed}
          </Small>
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${base.keep ? sek.batches.remove : sek.batches.keep} ${base.name}`}
          onPress={onToggleKeep}
          style={styles.keepLinkTap}
        >
          <Small style={base.keep ? styles.removeLink : styles.keepLink}>
            {base.keep ? sek.batches.remove : sek.batches.keep}
          </Small>
        </Pressable>
      </View>
    </View>
  );
}

function BatchDetailSheet({
  base,
  draft,
  sellItems,
  existingItems,
  onClose,
  onChange,
}: {
  base: EkBaseDraft;
  draft: EkSetupDraft;
  sellItems: SellItem[];
  existingItems: ExistingStockItem[] | null;
  onClose: () => void;
  onChange: (mutator: (d: EkSetupDraft) => EkSetupDraft) => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [newName, setNewName] = useState('');
  const [usedInOpen, setUsedInOpen] = useState(false);
  const typedMatch = matchTypedIngredient(draft, existingItems, newName);

  const usedKeys = new Set(base.formula.map((line) => line.ingredientKey));
  const pickable = draft.ingredients.filter(
    (ing) => !usedKeys.has(ing.key) && ing.name.toLowerCase().includes(search.trim().toLowerCase()),
  );

  return (
    <Sheet visible onClose={onClose} title={base.name}>
      <Small style={styles.muted}>{sek.batches.whatGoesIn}</Small>
      <View style={styles.formulaList}>
        {base.formula.map((line) => (
          <View key={line.id} style={styles.formulaRow}>
            <View style={styles.formulaField}>
              <QuantityInput
                label={line.name}
                quantity={line.amount}
                onQuantityChange={(amount) =>
                  onChange((d) => updateBaseLine(d, base.key, line.id, { amount }))
                }
                entryUnit={line.entryUnit}
                onEntryUnitChange={(entryUnit) =>
                  onChange((d) => updateBaseLine(d, base.key, line.id, { entryUnit }))
                }
                stockItem={unitStockItemFor(
                  draft.ingredients.find((ing) => ing.key === line.ingredientKey)?.unit_family ??
                    'g',
                )}
              />
              <Small style={styles.estimateLabel}>{sek.batches.estimateLabel}</Small>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${sek.batches.removeLine} ${line.name}`}
              onPress={() => onChange((d) => removeBaseLine(d, base.key, line.id))}
              style={styles.formulaRemove}
            >
              <Icon name="delete" size={18} colour={colours.danger} />
            </Pressable>
          </View>
        ))}
      </View>

      {pickerOpen ? (
        <View style={styles.pickerPanel}>
          <TextField
            label={sek.batches.searchIngredients}
            value={search}
            onChangeText={setSearch}
            clearable
            placeholder={sek.batches.searchIngredients}
          />
          <View style={styles.pickerList}>
            {pickable.map((ing) => (
              <Pressable
                key={ing.key}
                accessibilityRole="button"
                onPress={() => {
                  onChange((d) => addBaseLine(d, base.key, { ingredientKey: ing.key }));
                  setPickerOpen(false);
                  setSearch('');
                }}
                style={styles.pickerChip}
              >
                <Small style={styles.pickerChipText}>{ing.name}</Small>
              </Pressable>
            ))}
          </View>
          <View style={styles.addNewRow}>
            <TextField
              label={sek.batches.addNewIngredient}
              value={newName}
              onChangeText={setNewName}
              placeholder={sek.batches.addNewIngredient}
            />
            {typedMatch ? (
              <Small style={styles.muted}>{sek.recipes.usingExisting(typedMatch)}</Small>
            ) : null}
            <Button
              label={sek.batches.addNewIngredient}
              variant="secondary"
              onPress={() => {
                if (!newName.trim()) return;
                onChange((d) => addBaseLine(d, base.key, { newName }, existingItems));
                setNewName('');
                setPickerOpen(false);
              }}
            />
          </View>
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          onPress={() => setPickerOpen(true)}
          style={styles.addButton}
        >
          <Icon name="plus" size={18} colour={colours.primary} />
          <Body style={styles.addButtonText}>{sek.batches.addLine}</Body>
        </Pressable>
      )}

      <Pressable
        accessibilityRole="button"
        onPress={() => setUsedInOpen(true)}
        style={styles.usedInLink}
      >
        <Small style={styles.usedInLinkText}>
          {sek.batches.usedInDishes(base.dishes.length)} · {sek.batches.usedIn}
        </Small>
      </Pressable>

      <Button label={sek.batches.done} onPress={onClose} />

      {usedInOpen ? (
        <UsedInSheet
          base={base}
          sellItems={sellItems}
          onClose={() => setUsedInOpen(false)}
          onChange={onChange}
        />
      ) : null}
    </Sheet>
  );
}

function UsedInSheet({
  base,
  sellItems,
  onClose,
  onChange,
}: {
  base: EkBaseDraft;
  sellItems: SellItem[];
  onClose: () => void;
  onChange: (mutator: (d: EkSetupDraft) => EkSetupDraft) => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const usedIds = new Set(base.dishes.map((d) => d.dishId));
  const pickable = sellItems.filter(
    (item) =>
      item.active &&
      !usedIds.has(item.id) &&
      item.name.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const groups = useMemo(() => {
    const byGroup = new Map<string, typeof base.dishes>();
    for (const dish of base.dishes) {
      const groupName =
        sellItems.find((item) => item.id === dish.dishId)?.group || sek.bestSellers.otherDishes;
      const bucket = byGroup.get(groupName) ?? [];
      bucket.push(dish);
      byGroup.set(groupName, bucket);
    }
    return [...byGroup.entries()].map(([group, items]) => ({ group, items }));
  }, [base, sellItems]);

  return (
    <Sheet visible onClose={onClose} title={sek.batches.usedIn}>
      <Small style={styles.muted}>{sek.batches.usedInSubtitle}</Small>
      {base.dishes.length === 0 ? null : (
        <GroupedList
          groups={groups}
          getKey={(dish) => dish.dishId ?? dish.name}
          renderItem={(dish) => (
            <View style={styles.row}>
              <View style={styles.rowHead}>
                <Body style={styles.rowName}>{dish.name}</Body>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`${sek.batches.removeDish} ${dish.name}`}
                  onPress={() =>
                    dish.dishId != null &&
                    onChange((d) => removeUsedInDish(d, base.key, dish.dishId as number))
                  }
                  style={styles.removeButton}
                >
                  <Icon name="delete" size={18} colour={colours.danger} />
                </Pressable>
              </View>
              <TextField
                label={sek.batches.portionLabel}
                value={dish.portion}
                onChangeText={(portion) =>
                  dish.dishId != null &&
                  onChange((d) => updateUsedInPortion(d, base.key, dish.dishId as number, portion))
                }
                keyboardType="decimal-pad"
              />
            </View>
          )}
        />
      )}

      {pickerOpen ? (
        <View style={styles.pickerPanel}>
          <TextField
            label={sek.batches.searchDishes}
            value={search}
            onChangeText={setSearch}
            clearable
            placeholder={sek.batches.searchDishes}
          />
          <View style={styles.pickerList}>
            {pickable.map((item) => (
              <Pressable
                key={item.id}
                accessibilityRole="button"
                onPress={() => {
                  onChange((d) => addUsedInDish(d, base.key, { dishId: item.id, name: item.name }));
                  setPickerOpen(false);
                  setSearch('');
                }}
                style={styles.pickerChip}
              >
                <Small style={styles.pickerChipText}>{item.name}</Small>
              </Pressable>
            ))}
          </View>
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          onPress={() => setPickerOpen(true)}
          style={styles.addButton}
        >
          <Icon name="plus" size={18} colour={colours.primary} />
          <Body style={styles.addButtonText}>{sek.batches.addDish}</Body>
        </Pressable>
      )}

      <Button label={sek.batches.done} onPress={onClose} />
    </Sheet>
  );
}

function BestSellersStep({
  draft,
  sellItems,
  otherDishes,
  onBack,
  onToggle,
  onAdd,
  onFinish,
  selectedCount,
}: {
  draft: EkSetupDraft;
  sellItems: SellItem[];
  otherDishes: SellItem[];
  onBack: () => void;
  onToggle: (key: string) => void;
  onAdd: (dish: { dishId: number; name: string }) => void;
  onFinish: () => void;
  selectedCount: number;
}) {
  const [search, setSearch] = useState('');
  const alreadySetUp = useMemo(
    () =>
      new Set(
        sellItems.filter((i) => i.ingredients.length > 0 || i.bases.length > 0).map((i) => i.id),
      ),
    [sellItems],
  );
  const groups = useMemo(() => {
    const byGroup = new Map<string, typeof draft.bestSellers>();
    for (const pick of draft.bestSellers) {
      const groupName =
        pick.dishId != null && !alreadySetUp.has(pick.dishId)
          ? sek.bestSellers.newDishes
          : sellItems.find((item) => item.id === pick.dishId)?.group || sek.bestSellers.otherDishes;
      const bucket = byGroup.get(groupName) ?? [];
      bucket.push(pick);
      byGroup.set(groupName, bucket);
    }
    return [...byGroup.entries()]
      .map(([group, items]) => ({ group, items }))
      .sort(
        (a, b) =>
          Number(b.group === sek.bestSellers.newDishes) -
          Number(a.group === sek.bestSellers.newDishes),
      );
  }, [draft, sellItems, alreadySetUp]);

  const filteredOthers = otherDishes.filter((item) =>
    item.name.toLowerCase().includes(search.trim().toLowerCase()),
  );

  return (
    <Screen bottomBar={<Button label={sek.bestSellers.continueLabel} onPress={onFinish} />}>
      <StepHeader current={2} total={4} label={sek.stepHeader(2)} onBack={onBack} />
      <Heading level={1}>{sek.bestSellers.title}</Heading>
      <Small style={styles.muted}>{sek.bestSellers.subtitle}</Small>
      <Body style={styles.counter}>{sek.bestSellers.selectedCount(selectedCount)}</Body>

      <GroupedList
        groups={groups}
        getKey={(pick) => pick.key}
        renderItem={(pick) => (
          <Checkbox
            checked={pick.selected}
            onChange={() => onToggle(pick.key)}
            title={pick.name}
            helpText={
              pick.dishId != null && alreadySetUp.has(pick.dishId)
                ? sek.bestSellers.alreadySetUp
                : pick.reason
            }
          />
        )}
      />

      <TextField
        label={sek.bestSellers.searchPlaceholder}
        value={search}
        onChangeText={setSearch}
        clearable
        placeholder={sek.bestSellers.searchPlaceholder}
        left={<Icon name="search" size={16} colour={colours.muted} />}
      />
      <View style={styles.list}>
        {filteredOthers.map((item) => (
          <Checkbox
            key={item.id}
            checked={false}
            onChange={() => onAdd({ dishId: item.id, name: item.name })}
            title={item.name}
          />
        ))}
      </View>
    </Screen>
  );
}

function RecipesStep({
  draft,
  existingItems,
  onBack,
  onChange,
  onFinish,
}: {
  draft: EkSetupDraft;
  existingItems: ExistingStockItem[] | null;
  onBack: () => void;
  onChange: (mutator: (d: EkSetupDraft) => EkSetupDraft) => void;
  onFinish: () => void;
}) {
  const selectedDishIds = new Set(
    draft.bestSellers
      .filter(
        (pick): pick is typeof pick & { dishId: number } => pick.selected && pick.dishId != null,
      )
      .map((pick) => pick.dishId),
  );
  const familiesWithSelection = draft.families.filter((family) =>
    family.members.some((member) => selectedDishIds.has(member.dishId)),
  );
  const unsuggestedSelected = draft.dishesWithoutSuggestion.filter(
    (dish) => dish.dish_id != null && selectedDishIds.has(dish.dish_id),
  );

  const [showBlank, setShowBlank] = useState(false);
  const blank = blankAmountLines(draft);
  const tryFinish = () => {
    if (blank.length > 0) {
      setShowBlank(true);
      return;
    }
    onFinish();
  };

  return (
    <Screen bottomBar={<Button label={sek.recipes.continueLabel} onPress={tryFinish} />}>
      <StepHeader current={3} total={4} label={sek.stepHeader(3)} onBack={onBack} />
      <Heading level={1}>{sek.recipes.title}</Heading>
      <Small style={styles.muted}>{sek.recipes.subtitle}</Small>
      {showBlank && blank.length > 0 ? (
        <Small style={styles.blankError}>{sek.recipes.blankBlocked(blank.join(', '))}</Small>
      ) : null}

      <View style={styles.list}>
        {familiesWithSelection.map((family) => (
          <FamilyCard
            key={family.key}
            family={family}
            draft={draft}
            existingItems={existingItems}
            selectedDishIds={selectedDishIds}
            onChange={onChange}
            showBlank={showBlank}
          />
        ))}
      </View>

      {unsuggestedSelected.length > 0 ? (
        <View style={styles.familyCard}>
          <Body style={styles.batchName}>{sek.recipes.noSuggestionTitle}</Body>
          {unsuggestedSelected.map((dish) => (
            <Small key={dish.dish_id ?? dish.name} style={styles.muted}>
              {dish.name}
            </Small>
          ))}
          <Small style={styles.muted}>{sek.recipes.noSuggestionNote}</Small>
        </View>
      ) : null}
    </Screen>
  );
}

function MainItemAdder({
  draft,
  existingItems,
  onAdd,
}: {
  draft: EkSetupDraft;
  existingItems: ExistingStockItem[] | null;
  onAdd: (name: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const match = matchTypedIngredient(draft, existingItems, name);
  return (
    <View style={styles.formulaField}>
      <Small style={styles.muted}>{sek.recipes.mainItemNotSet}</Small>
      {open ? (
        <View style={styles.addNewRow}>
          <TextField
            label={sek.recipes.mainItemName}
            value={name}
            onChangeText={setName}
            placeholder={sek.recipes.mainItemName}
          />
          {match ? <Small style={styles.muted}>{sek.recipes.usingExisting(match)}</Small> : null}
          <Button
            label={sek.recipes.addMainItem}
            variant="secondary"
            onPress={() => {
              if (!name.trim()) return;
              onAdd(name);
              setName('');
              setOpen(false);
            }}
          />
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          onPress={() => setOpen(true)}
          style={styles.addButton}
        >
          <Body style={styles.addButtonText}>{sek.recipes.addMainItem}</Body>
        </Pressable>
      )}
    </View>
  );
}

function FamilyCard({
  family,
  draft,
  existingItems,
  selectedDishIds,
  onChange,
  showBlank,
}: {
  showBlank: boolean;
  family: EkFamilyDraft;
  draft: EkSetupDraft;
  existingItems: ExistingStockItem[] | null;
  selectedDishIds: Set<number>;
  onChange: (mutator: (d: EkSetupDraft) => EkSetupDraft) => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [newName, setNewName] = useState('');
  const typedMatch = matchTypedIngredient(draft, existingItems, newName);

  const members = family.members.filter((member) => selectedDishIds.has(member.dishId));
  if (members.length === 0) return null;

  const usedKeys = new Set([
    ...family.otherIngredients.map((line) => line.ingredientKey),
    ...family.members.map((m) => m.main.ingredientKey),
  ]);
  const inDishNames = new Set(
    [...family.otherIngredients.map((l) => l.name), ...family.members.map((m) => m.main.name)].map(
      (n) => n.trim().replace(/\s+/g, ' ').toLowerCase(),
    ),
  );
  const typedInDish = inDishNames.has(newName.trim().replace(/\s+/g, ' ').toLowerCase());
  const pickable = draft.ingredients.filter(
    (ing) => !usedKeys.has(ing.key) && ing.name.toLowerCase().includes(search.trim().toLowerCase()),
  );

  return (
    <View style={styles.familyCard}>
      <Heading level={3}>{family.name}</Heading>

      <View style={styles.list}>
        {members.map((member) => {
          const bsKey = bestSellerKeyForDish(draft, member.dishId);
          if (!bsKey) return null;
          return (
            <View key={member.dishId} style={styles.memberRow}>
              <Checkbox
                checked
                onChange={() => onChange((d) => toggleBestSeller(d, bsKey))}
                title={member.name}
              />
              {!member.main.ingredientKey && !member.main.name.trim() ? (
                <MainItemAdder
                  draft={draft}
                  existingItems={existingItems}
                  onAdd={(name) =>
                    onChange((d) =>
                      setFamilyMain(d, family.key, member.dishId, name, existingItems),
                    )
                  }
                />
              ) : (
                <View style={styles.formulaField}>
                  <QuantityInput
                    label={sek.recipes.mainItemLabel(member.main.name)}
                    quantity={member.main.amount}
                    onQuantityChange={(amount) =>
                      onChange((d) => updateFamilyMainQty(d, family.key, member.dishId, { amount }))
                    }
                    error={
                      showBlank && !(Number(member.main.amount.replace(',', '.')) > 0)
                        ? sek.recipes.blankLine
                        : undefined
                    }
                    entryUnit={member.main.entryUnit}
                    onEntryUnitChange={(entryUnit) =>
                      onChange((d) =>
                        updateFamilyMainQty(d, family.key, member.dishId, { entryUnit }),
                      )
                    }
                    stockItem={unitStockItemFor(
                      draft.ingredients.find((ing) => ing.key === member.main.ingredientKey)
                        ?.unit_family ?? 'g',
                    )}
                  />
                  <LineHint line={member.main} />
                  <Small style={styles.estimateLabel}>{sek.recipes.estimateLabel}</Small>
                </View>
              )}
            </View>
          );
        })}
      </View>

      {family.basesUsed.length > 0 ? (
        <View style={styles.list}>
          <Small style={styles.sectionLabel}>{sek.recipes.usedBatches}</Small>
          {family.basesUsed.map((use) => (
            <View key={use.baseKey ?? use.name} style={styles.formulaField}>
              <QuantityInput
                label={use.name}
                quantity={use.amount}
                onQuantityChange={(amount) =>
                  use.baseKey &&
                  onChange((d) =>
                    updateFamilyBaseUse(d, family.key, use.baseKey as string, { amount }),
                  )
                }
                entryUnit={use.entryUnit}
                onEntryUnitChange={(entryUnit) =>
                  use.baseKey &&
                  onChange((d) =>
                    updateFamilyBaseUse(d, family.key, use.baseKey as string, { entryUnit }),
                  )
                }
                stockItem={unitStockItemFor('g')}
              />
              <Small style={styles.estimateLabel}>{sek.recipes.estimateLabel}</Small>
            </View>
          ))}
        </View>
      ) : null}

      <View style={styles.list}>
        <Small style={styles.sectionLabel}>{sek.recipes.otherIngredients}</Small>
        {family.otherIngredients.map((line) => (
          <View key={line.id} style={styles.formulaRow}>
            <View style={styles.formulaField}>
              <QuantityInput
                label={line.name}
                quantity={line.amount}
                onQuantityChange={(amount) =>
                  onChange((d) => updateFamilyOtherLine(d, family.key, line.id, { amount }))
                }
                error={
                  showBlank && !(Number(line.amount.replace(',', '.')) > 0)
                    ? sek.recipes.blankLine
                    : undefined
                }
                entryUnit={line.entryUnit}
                onEntryUnitChange={(entryUnit) =>
                  onChange((d) => updateFamilyOtherLine(d, family.key, line.id, { entryUnit }))
                }
                stockItem={unitStockItemFor(
                  draft.ingredients.find((ing) => ing.key === line.ingredientKey)?.unit_family ??
                    'g',
                )}
              />
              <LineHint line={line} />
              <Small style={styles.estimateLabel}>{sek.recipes.estimateLabel}</Small>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${sek.recipes.removeLine} ${line.name}`}
              onPress={() => onChange((d) => removeFamilyOtherLine(d, family.key, line.id))}
              style={styles.formulaRemove}
            >
              <Icon name="delete" size={18} colour={colours.danger} />
            </Pressable>
          </View>
        ))}
      </View>

      {pickerOpen ? (
        <View style={styles.pickerPanel}>
          <TextField
            label={sek.recipes.searchIngredients}
            value={search}
            onChangeText={setSearch}
            clearable
            placeholder={sek.recipes.searchIngredients}
          />
          <View style={styles.pickerList}>
            {pickable.map((ing) => (
              <Pressable
                key={ing.key}
                accessibilityRole="button"
                onPress={() => {
                  onChange((d) => addFamilyOtherLine(d, family.key, { ingredientKey: ing.key }));
                  setPickerOpen(false);
                  setSearch('');
                }}
                style={styles.pickerChip}
              >
                <Small style={styles.pickerChipText}>{ing.name}</Small>
              </Pressable>
            ))}
          </View>
          <View style={styles.addNewRow}>
            <TextField
              label={sek.recipes.addNewIngredient}
              value={newName}
              onChangeText={setNewName}
              placeholder={sek.recipes.addNewIngredient}
            />
            {typedInDish ? (
              <Small style={styles.blankError}>{sek.recipes.alreadyInDish}</Small>
            ) : typedMatch ? (
              <Small style={styles.muted}>{sek.recipes.usingExisting(typedMatch)}</Small>
            ) : null}
            <Button
              label={sek.recipes.addNewIngredient}
              variant="secondary"
              onPress={() => {
                if (!newName.trim() || typedInDish) return;
                onChange((d) => addFamilyOtherLine(d, family.key, { newName }, existingItems));
                setNewName('');
                setPickerOpen(false);
              }}
            />
          </View>
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          onPress={() => setPickerOpen(true)}
          style={styles.addButton}
        >
          <Icon name="plus" size={18} colour={colours.primary} />
          <Body style={styles.addButtonText}>{sek.recipes.addIngredient}</Body>
        </Pressable>
      )}
    </View>
  );
}

type ApplyStage = 'summary' | 'applying' | 'success' | 'error';

function ApplyStep({
  draft,
  business,
  scanId,
  returnTo,
  dishCount,
  onBack,
}: {
  draft: EkSetupDraft;
  business: { id: number };
  scanId: number;
  returnTo: string;
  dishCount: number;
  onBack: () => void;
}) {
  const router = useRouter();
  const { authedFetch, refreshMe } = useAuth();
  const [stage, setStage] = useState<ApplyStage>('summary');
  const [result, setResult] = useState<EkApplyResult | null>(null);

  const payload = useMemo(() => buildApplyPayload(draft), [draft]);
  const dishesN = payload.recipes.length;
  const batchesN = payload.bases.length;
  const ingredientsN = payload.ingredients.length;
  const matchedNames = payload.ingredients.filter((ing) => !ing.create).map((ing) => ing.name);

  async function apply() {
    setStage('applying');
    try {
      const res = await authedFetch<EkApplyResult>(
        `/businesses/${business.id}/ai/menu-scans/${scanId}/ek-setup/apply/`,
        { method: 'POST', body: payload },
      );
      await ekSetupDraftStorage.clear(business.id, scanId);
      if (res.recipe_coverage_pct != null) {
        await ekAppliedCoverageStorage.save(business.id, res.recipe_coverage_pct);
      }
      setResult(res);
      setStage('success');
    } catch {
      setStage('error');
    }
  }

  async function handleContinue() {
    // Step O2: EK succeeded, so both "What you buy" (ingredients, just handled by EK) and "What
    // you sell" (dishes, already came from the menu scan) are done — skip them on the quick path.
    // onboarding_step marks "starting stock count offered" so a resume lands on /count, not brand.
    if (returnTo === 'onboarding') {
      try {
        await authedFetch(`/businesses/${business.id}/onboarding/3/`, {
          method: 'PATCH',
          body: { status: 'done' },
        });
        await authedFetch(`/businesses/${business.id}/onboarding/4/`, {
          method: 'PATCH',
          body: { status: 'done' },
        });
        await authedFetch(`/businesses/${business.id}/`, {
          method: 'PATCH',
          body: { onboarding_step: 4 },
        });
        await refreshMe();
      } catch {
        // Best-effort — worst case a resume lands one screen earlier/later than ideal.
      }
    }
    try {
      const today = await authedFetch<CountsTodayStatus>(
        `/businesses/${business.id}/counts/today/`,
      );
      if (today.next_action === 'opening') {
        router.replace('/count');
        return;
      }
    } catch {
      // Falls through to the done screen below.
    }
    router.replace(
      `/menu-scan/done?businessId=${business.id}&returnTo=${returnTo}&count=${dishCount}&suggestCount=1`,
    );
  }

  if (stage === 'success' && result) {
    return (
      <Screen bottomBar={<Button label={sek.apply.continueLabel} onPress={handleContinue} />}>
        <View style={styles.savedWrap}>
          <View style={styles.savedIcon}>
            <Icon name="success" size={32} colour={colours.card} />
          </View>
          <Heading level={1}>{sek.apply.successTitle}</Heading>
          <View style={styles.list}>
            {result.created_items > 0 ? (
              <Body>{sek.apply.successCreated(result.created_items)}</Body>
            ) : null}
            {result.linked_items > 0 ? (
              <Body>{sek.apply.successLinked(result.linked_items)}</Body>
            ) : null}
            {result.created_bases > 0 ? (
              <Body>{sek.apply.successBases(result.created_bases)}</Body>
            ) : null}
            {result.recipes_applied > 0 ? (
              <Body>{sek.apply.successRecipes(result.recipes_applied)}</Body>
            ) : null}
          </View>
          <Small style={styles.muted}>{sek.apply.estimateNote}</Small>

          {result.skipped.length > 0 ? (
            <View style={styles.familyCard}>
              <Body style={styles.batchName}>{sek.apply.skippedTitle}</Body>
              {result.skipped.map((item, index) => (
                <Small
                  key={`${item.type}-${item.key ?? item.dish_id ?? index}`}
                  style={styles.muted}
                >
                  {item.name} — {item.items?.length ? `${item.items.join(', ')} ` : ''}
                  {sek.apply.skippedReason[item.reason] ?? item.reason}
                </Small>
              ))}
            </View>
          ) : null}
        </View>
      </Screen>
    );
  }

  return (
    <Screen
      bottomBar={
        <Button
          label={stage === 'error' ? sek.apply.tryAgain : sek.apply.setupButton}
          onPress={apply}
          loading={stage === 'applying'}
        />
      }
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={sek.apply.back}
        onPress={onBack}
        style={styles.applyBack}
      >
        <Icon name="back" size={24} colour={colours.text} />
      </Pressable>
      <Heading level={1}>{sek.apply.title}</Heading>
      <Body style={styles.counter}>{sek.apply.summary(dishesN, batchesN, ingredientsN)}</Body>
      <Small style={styles.muted}>{sek.apply.estimateNote}</Small>
      {matchedNames.length > 0 ? (
        <View style={styles.list}>
          <Small style={styles.sectionLabel}>{sek.apply.matchedTitle}</Small>
          <Body>{matchedNames.join(', ')}</Body>
        </View>
      ) : null}
      {stage === 'error' ? (
        <Banner kind="error">
          {sek.apply.errorTitle} — {sek.apply.errorBody}
        </Banner>
      ) : null}
    </Screen>
  );
}

/** Under a recipe line (the title is the stock item's name): the prep note, or — only when there is
 * no note — what EK called it if that differs; "Check this amount" when the amount was corrected or
 * looks large. A repeated ingredient is combined without a word. */
function LineHint({ line }: { line: EkRecipeIngredientDraft }) {
  const parts: string[] = [];
  if (line.note) parts.push(line.note);
  else if (line.writtenAs) parts.push(sek.recipes.suggested(line.writtenAs));
  if (parts.length === 0 && !line.checkAmount) return null;
  return (
    <>
      {parts.length > 0 ? <Small style={styles.muted}>{parts.join(' · ')}</Small> : null}
      {line.checkAmount ? (
        <Small style={styles.checkAmount}>{sek.recipes.checkAmount}</Small>
      ) : null}
    </>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  stageList: {
    gap: spacing.xs,
    alignItems: 'flex-start',
  },
  stageNow: {
    fontFamily: fonts.bodyExtraBold,
    color: colours.text,
  },
  stageOther: {
    color: colours.muted,
  },
  centre: {
    alignItems: 'center',
    gap: spacing.md,
    paddingVertical: spacing.huge,
  },
  title: {
    textAlign: 'center',
  },
  checkAmount: {
    color: colours.warning,
    fontFamily: fonts.bodyExtraBold,
  },
  muted: {
    color: colours.muted,
  },
  blankError: {
    color: colours.danger,
  },
  actions: {
    gap: spacing.sm,
  },
  list: {
    gap: spacing.sm,
  },
  counter: {
    fontFamily: fonts.bodyExtraBold,
  },
  applyBack: {
    width: spacing.huge,
    height: spacing.huge,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  savedWrap: {
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xxl,
  },
  savedIcon: {
    width: 64,
    height: 64,
    borderRadius: radii.pill,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.sm,
  },
  batchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  batchRowRemoved: {
    opacity: 0.5,
  },
  batchRowMain: {
    flex: 1,
    gap: 2,
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
  },
  batchName: {
    fontFamily: fonts.bodyExtraBold,
  },
  batchMeta: {
    color: colours.muted,
  },
  keepBox: {
    alignItems: 'center',
  },
  keepLinkTap: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  keepLink: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  removeLink: {
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  keepChip: {
    minHeight: 32,
    minWidth: 84,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    borderWidth: 2,
  },
  keepChipOn: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  keepChipOff: {
    borderColor: colours.muted,
    backgroundColor: colours.card,
  },
  keepChipTextOn: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
  },
  keepChipTextOff: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  addButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
    minHeight: MIN_TOUCH_TARGET,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.pill,
  },
  addButtonText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  addBaseRow: {
    gap: spacing.sm,
  },
  formulaList: {
    gap: spacing.md,
  },
  formulaRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: spacing.sm,
  },
  formulaField: {
    flex: 1,
    gap: 2,
  },
  estimateLabel: {
    color: colours.muted,
    fontStyle: 'italic',
  },
  formulaRemove: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pickerPanel: {
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  pickerList: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  pickerChip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  pickerChipText: {
    color: colours.text,
  },
  addNewRow: {
    gap: spacing.sm,
  },
  usedInLink: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
  },
  usedInLinkText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  row: {
    gap: spacing.xs,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  familyCard: {
    gap: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.lg,
  },
  memberRow: {
    gap: spacing.xs,
  },
  sectionLabel: {
    fontFamily: fonts.bodyExtraBold,
  },
  rowHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  rowName: {
    fontFamily: fonts.bodyExtraBold,
  },
  removeButton: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
