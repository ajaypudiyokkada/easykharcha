import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../src/api/client';
import type {
  CountForm,
  CountFormArea,
  CountFormItem,
  CountListInfo,
  CountPrefill,
  CountsTodayStatus,
  CountType,
} from '../src/api/counts';
import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import { AreaCount } from '../src/count/AreaCount';
import { countedAndKept, groupByArea } from '../src/count/areas';
import { CompactCount, type CompactLine } from '../src/count/CompactCount';
import { EntryCard } from '../src/countImport/EntryCard';
import { defaultEntryUnit } from '../src/forms/QuantityInput';
import { finishOnboardingAfterStartingStock } from '../src/screens/finishOnboarding';
import { countDraftStorage, type CountDraftLine } from '../src/screens/countDraftStorage';
import { cancelRound, confirmCurrent, startRound } from '../src/count/guard';
import { FixNumberSheet } from '../src/count/FixNumberSheet';
import { isChanged, isSameAsBefore, prefillText } from '../src/count/prefill';
import { formatDateTime } from '../src/format';
import { unitFor } from '../src/units';
import { strings } from '../src/strings';
import { colours, fonts, radii, spacing } from '../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  ConfirmDialog,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
} from '../src/ui';
import { BottomActionBar } from '../src/ui/BottomActionBar';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../src/ui/constants';
import { useMinWidth } from '../src/hooks/useMinWidth';

const s = strings.count;
const entry = strings.importCount.entry;
type LineState = CompactLine;

function emptyLine(): LineState {
  return { countedQty: '', entryUnit: null };
}

function isCounted(line: LineState): boolean {
  return line.countedQty.trim() !== '';
}

export default function Count() {
  const router = useRouter();
  // From the Stock list's "Count" link on an item that was never counted: scroll to that row.
  const { item: focusParam } = useLocalSearchParams<{ item?: string }>();
  const focusItemId = focusParam ? Number(focusParam) : null;
  const { status, user, businesses, authedFetch, refreshMe } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];

  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [countType, setCountType] = useState<CountType | null>(null);
  const [bothDone, setBothDone] = useState(false);
  const [locked, setLocked] = useState(false);
  const [today, setToday] = useState<CountsTodayStatus | null>(null);
  const [items, setItems] = useState<CountFormItem[]>([]);
  // C1/C2: which list (daily or full) and which shelf the person is on.
  const [areas, setAreas] = useState<CountFormArea[]>([]);
  const [listInfo, setListInfo] = useState<CountListInfo | null>(null);
  const [listKind, setListKind] = useState<'daily' | 'full'>('full');
  const [areaIndex, setAreaIndex] = useState(0);
  // An opening count started from the last closing count: where those numbers came from.
  const [prefillInfo, setPrefillInfo] = useState<CountPrefill | null>(null);
  const [lines, setLines] = useState<Record<number, LineState>>({});
  // Every item the server flagged as unusual, asked about one after the other; the answers are kept
  // in confirmIds and all sent together.
  const [guardQueue, setGuardQueue] = useState<number[]>([]);
  const [guardTotal, setGuardTotal] = useState(0);
  const [prefillClosingId, setPrefillClosingId] = useState<number | null>(null);
  const [skipVisible, setSkipVisible] = useState(false);
  // Items the server flagged because they fell to (almost) nothing: asked about in their own words.
  const [dropIds, setDropIds] = useState<Set<number>>(new Set());
  // "It's only 6:28 pm. Are you closing for the day?" and whether that was answered yes.
  const [earlyMessage, setEarlyMessage] = useState<string | null>(null);
  const closeEarly = useRef(false);
  const [fixOpen, setFixOpen] = useState<'opening' | 'closing' | null>(null);
  const [skipping, setSkipping] = useState(false);
  const [confirmIds, setConfirmIds] = useState<Set<number>>(new Set());
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [resumedDraft, setResumedDraft] = useState(false);
  const [discardVisible, setDiscardVisible] = useState(false);
  const hydrated = useRef(false);
  const wide = useMinWidth(1024);

  const load = useCallback(async () => {
    if (!business) return;
    // A role that can import but not count (a Manager) has nothing to load here.
    if (!can(business.permissions, 'counts.create')) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setFailed(false);
    setLocked(false);
    try {
      const todayStatus = await authedFetch<CountsTodayStatus>(
        `/businesses/${business.id}/counts/today/`,
      );
      setToday(todayStatus);
      if (todayStatus.next_action === 'none') {
        setBothDone(true);
        setLoading(false);
        return;
      }
      const nextType: CountType = todayStatus.next_action;
      // Defensive: next_action only ever resolves to 'closing' once it's unlocked, but if it's
      // somehow still locked, explain why instead of rendering a form nobody can submit.
      if (nextType === 'closing' && todayStatus.closing.state === 'locked') {
        setLocked(true);
        setLoading(false);
        return;
      }
      setCountType(nextType);
      const form = await authedFetch<CountForm>(
        `/businesses/${business.id}/counts/form/?type=${nextType}`,
      );
      setItems(form.items);
      setAreas(form.areas ?? []);
      setListInfo(form.list ?? null);
      // A first-ever count lists everything; otherwise the day decides (the full list on the weekly day).
      setListKind(todayStatus.is_first_count || !form.list ? 'full' : form.list.default);
      setAreaIndex(0);
      setPrefillInfo(form.prefill ?? null);

      const loaded = await countDraftStorage.load(business.id, nextType);
      // A draft made from an older closing count is stale: today's prefill replaces it.
      const draft =
        loaded && (loaded.prefillClosingId ?? null) === (form.prefill?.source_count_id ?? null)
          ? loaded
          : null;
      setPrefillClosingId(form.prefill?.source_count_id ?? null);
      // A draft that has numbers in it is what the person was typing: it wins over the prefill.
      const draftHasNumbers = Boolean(
        draft?.lines.some((l: CountDraftLine) => l.state !== 'skipped' && l.countedQty.trim()),
      );
      const initial: Record<number, LineState> = {};
      for (const item of form.items) {
        const draftLine = draft?.lines.find((l: CountDraftLine) => l.stockItem === item.id);
        const start = prefillText(item);
        // An older draft's "not sure" or "skipped" rows are just uncounted or counted rows now.
        initial[item.id] =
          draftLine && (draftHasNumbers || start === null)
            ? {
                countedQty: draftLine.state === 'skipped' ? '' : draftLine.countedQty,
                entryUnit: draftLine.entryUnit,
              }
            : start !== null
              ? { countedQty: start, entryUnit: defaultEntryUnit(item) }
              : { ...emptyLine(), entryUnit: defaultEntryUnit(item) };
      }
      setLines(initial);
      // Only worth saying when the restored draft really has a number in it.
      // ...and a draft that is only the prefilled numbers, untouched, is not "where you left off".
      setResumedDraft(
        Boolean(
          draft?.lines.some((l: CountDraftLine) => {
            if (l.state === 'skipped' || !l.countedQty.trim()) return false;
            const item = form.items.find((i) => i.id === l.stockItem);
            return !item || prefillText(item) !== l.countedQty;
          }),
        ),
      );
      hydrated.current = true;
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business?.id]);

  useEffect(() => {
    load();
  }, [load]);

  // Persists on every change, once the initial load/hydration has happened — so a save failure,
  // a closed tab, or a phone call never loses what was already typed.
  useEffect(() => {
    if (!business || !countType || !hydrated.current) return;
    const draftLines: CountDraftLine[] = items.map((item) => {
      const line = lines[item.id] ?? emptyLine();
      return {
        stockItem: item.id,
        state: isCounted(line) ? 'counted' : 'skipped',
        countedQty: line.countedQty,
        entryUnit: line.entryUnit,
      };
    });
    countDraftStorage.save({
      businessId: business.id,
      countType,
      lines: draftLines,
      prefillClosingId,
    });
  }, [lines, items, business, countType, prefillClosingId]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  const canCreate = can(permissions, 'counts.create');
  const canImport = can(permissions, 'counts.import');
  if (!canCreate && !canImport) {
    return (
      <AppShell active="stock">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  if (!canCreate) {
    // A Manager: the import is the only way in.
    return (
      <AppShell active="stock">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <Heading level={1}>{s.title}</Heading>
          <EntryCard
            icon="camera"
            title={strings.importCount.entry.importTitle}
            description={strings.importCount.entry.importDesc}
            onPress={() => router.push('/import-count?returnTo=counts')}
          />
        </Screen>
      </AppShell>
    );
  }

  function updateLine(itemId: number, patch: Partial<LineState>) {
    setLines((current) => ({
      ...current,
      [itemId]: { ...(current[itemId] ?? emptyLine()), ...patch },
    }));
  }

  // "Clear all": start from blank instead of the last closing count.
  function clearAll() {
    setLines((current) =>
      Object.fromEntries(
        Object.entries(current).map(([id, line]) => [id, { ...line, countedQty: '' }]),
      ),
    );
    setPrefillInfo(null);
  }

  // Owner only, and only for an opening count that is not the very first one: "Skip opening today".
  const canSkipOpening =
    business?.role === 'owner' && countType === 'opening' && !today?.is_first_count;
  async function skipOpening() {
    if (!business) return;
    setSkipping(true);
    try {
      await authedFetch(`/businesses/${business.id}/counts/skip-opening/`, { method: 'POST' });
      setSkipVisible(false);
      await load();
    } catch {
      setSkipVisible(false);
      setFormError(s.skipFailed);
    } finally {
      setSkipping(false);
    }
  }

  const isFirstCount = Boolean(today?.is_first_count);
  const canReview = can(permissions, 'counts.review');
  const canEditStock = can(permissions, 'stockitems.manage');
  const countTitle = isFirstCount
    ? s.startingStockTitle
    : countType === 'closing'
      ? s.closingTitle
      : s.openingTitle;
  // The items on today's list. An item that is not on it gets no line at all.
  const visibleItems =
    listKind === 'daily' && listInfo?.mode === 'short'
      ? items.filter((item) => item.count_frequency === 'daily')
      : items;
  const shelves = groupByArea(visibleItems, areas, s.noShelf);
  const useShelves = areas.length > 0 && !isFirstCount;
  const lastShelf = !useShelves || areaIndex >= shelves.length - 1;
  const handCounted = visibleItems.filter((item) =>
    isCounted(lines[item.id] ?? emptyLine()),
  ).length;
  const canSave = handCounted >= 1;
  // With a starting value on the rows: how many were changed and how many are the same as before.
  const hasPrefill = visibleItems.some((item) => prefillText(item) !== null);
  const changedRows = visibleItems.filter((item) =>
    isChanged(item, lines[item.id]?.countedQty ?? ''),
  ).length;
  const sameRows = visibleItems.filter((item) =>
    isSameAsBefore(item, lines[item.id]?.countedQty ?? ''),
  ).length;
  const tally = countedAndKept(visibleItems, lines);
  async function submit(extraConfirmIds?: Set<number>) {
    if (!business || !countType) return;
    setFormError(null);
    setSaving(true);
    const confirmSet = extraConfirmIds ?? confirmIds;
    try {
      const payload = {
        type: countType,
        list: listKind,
        confirm_ids: Array.from(confirmSet),
        lines: visibleItems.map((item) => {
          const line = lines[item.id] ?? emptyLine();
          // A blank row is sent as skipped (it keeps its previous value), so the server still
          // sees every active item addressed.
          const skipped = !isCounted(line);
          return {
            stock_item: item.id,
            state: skipped ? 'skipped' : 'counted',
            counted_qty: skipped ? null : line.countedQty.trim(),
            entry_unit: skipped ? null : line.entryUnit,
            // A row left at the value the form started it at (the server checks it really is).
            prefilled: !skipped && isSameAsBefore(item, line.countedQty) && !line.confirmed,
          };
        }),
        ...(closeEarly.current ? { close_early: true } : {}),
      };
      await authedFetch(`/businesses/${business.id}/counts/`, { method: 'POST', body: payload });
      await countDraftStorage.clear(business.id, countType);
      if (isFirstCount && !business.onboarding_completed_at) {
        try {
          await finishOnboardingAfterStartingStock(business, authedFetch);
          await refreshMe();
        } catch {
          // Best-effort — worst case a reload resumes the wizard instead of landing on Home.
        }
      }
      setSaved(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'closing_early') {
        setEarlyMessage(err.message);
      } else if (
        err instanceof ApiError &&
        err.code === 'needs_confirmation' &&
        err.itemIds?.length
      ) {
        const round = startRound(err.itemIds, confirmSet);
        setGuardQueue(round.queue);
        setGuardTotal(round.queue.length);
        setDropIds(new Set((err.extra?.drop_item_ids as number[] | undefined) ?? []));
      } else if (err instanceof ApiError && err.kind === 'offline') {
        setFormError(s.errors.offline);
      } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
        setFormError(s.errors.network);
      } else {
        setFormError(s.errors.generic);
      }
    } finally {
      setSaving(false);
    }
  }

  function confirmGuard() {
    const step = confirmCurrent({ queue: guardQueue, confirmed: confirmIds });
    setConfirmIds(step.confirmed);
    setGuardQueue(step.queue);
    // Ask about the next flagged item; once every one is answered, save with all of them.
    if (step.save) void submit(step.confirmed);
  }

  if (saved) {
    return (
      <AppShell active="stock">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <View style={styles.savedWrap}>
            <View style={styles.savedIcon}>
              <Icon name="success" size={32} colour={colours.card} />
            </View>
            <Heading level={1}>{s.savedTitle(countTitle)}</Heading>
            <Body style={styles.savedBody}>{canReview ? s.savedBodyReviewer : s.savedBody}</Body>
            <Button
              label={s.backToToday}
              variant="primary"
              onPress={() => router.replace('/home')}
            />
          </View>
        </Screen>
      </AppShell>
    );
  }

  const guardItem = items.find((item) => item.id === guardQueue[0]);
  const guardLine = guardItem ? lines[guardItem.id] : undefined;
  const guardValue = guardLine?.countedQty ?? '';
  // "4000 pieces", "1 piece": the unit follows the number.
  const guardUnit = unitFor(
    guardLine?.entryUnit || guardItem?.unit || '',
    parseFloat(guardValue) || 0,
  );

  // "Fix a number" on today's counts that are done: the owner, or whoever did that count.
  const fixable = (['opening', 'closing'] as const).filter((kind) => {
    const info = today?.[kind];
    return Boolean(
      info?.count_id && (business?.role === 'owner' || (user && info.by_id === user.id)),
    );
  });
  const fixLinks =
    fixable.length > 0 ? (
      <View style={styles.links}>
        {fixable.map((kind) => (
          <Pressable
            key={kind}
            accessibilityRole="link"
            onPress={() => setFixOpen(kind)}
            style={styles.link}
          >
            <Small style={styles.linkText}>
              {fixable.length > 1 ? `${s.fixNumber} (${kind})` : s.fixNumber}
            </Small>
          </Pressable>
        ))}
      </View>
    ) : null;

  const showForm = !failed && !loading && !bothDone && !locked;
  // Setup links are for the people who run the setup: a counts-only role just types numbers.
  const needsPackSizes = canEditStock && items.some((item) => !item.pack_size_base_qty);

  function openImport() {
    if (handCounted > 0) setDiscardVisible(true);
    else router.push('/import-count?returnTo=count');
  }

  return (
    <AppShell active="stock">
      <Screen
        maxWidth={wide ? WORK_MAX_WIDTH : HOME_CONTENT_WIDTH}
        bottomBar={
          showForm ? (
            <BottomActionBar
              primaryLabel={
                !lastShelf
                  ? s.nextArea(shelves[areaIndex + 1].name)
                  : useShelves && hasPrefill
                    ? s.saveKept(tally.counted, tally.kept)
                    : hasPrefill
                      ? s.saveChanged(changedRows, sameRows)
                      : s.saveCounted(handCounted, visibleItems.length)
              }
              onPrimaryPress={() => {
                if (!lastShelf) {
                  setAreaIndex((index) => index + 1);
                  if (typeof window !== 'undefined') window.scrollTo?.({ top: 0 });
                } else {
                  void submit();
                }
              }}
              primaryLoading={saving}
              primaryDisabled={lastShelf && !canSave}
            />
          ) : undefined
        }
      >
        <Heading level={1}>{bothDone ? s.todaysCountsTitle : countTitle}</Heading>

        {failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading ? (
          <SkeletonList count={4} height={64} />
        ) : bothDone ? (
          <View style={styles.doneWrap}>
            <Heading level={3}>{s.bothDoneTitle}</Heading>
            {fixLinks}
            {today?.opening.done_at && today.opening.by ? (
              <Body style={styles.subtitle}>
                {s.doneAt(
                  'Opening',
                  formatDateTime(today.opening.done_at, business?.timezone ?? 'Asia/Kolkata'),
                  today.opening.by,
                )}
              </Body>
            ) : null}
            {today?.closing.done_at && today.closing.by ? (
              <Body style={styles.subtitle}>
                {s.doneAt(
                  'Closing',
                  formatDateTime(today.closing.done_at, business?.timezone ?? 'Asia/Kolkata'),
                  today.closing.by,
                )}
              </Body>
            ) : null}
          </View>
        ) : locked ? (
          <View style={styles.doneWrap}>
            <Heading level={3}>{s.lockedTitle}</Heading>
            <Body style={styles.subtitle}>{s.lockedBody}</Body>
            <Button label={s.lockedButton} variant="primary" onPress={load} />
          </View>
        ) : (
          <>
            <View style={styles.topLine}>
              <Body style={styles.subtitle}>{s.helper}</Body>
              <View style={styles.links}>
                {isFirstCount && canImport && canReview ? (
                  <Pressable accessibilityRole="link" onPress={openImport} style={styles.link}>
                    <Small style={styles.linkText}>{s.importLink}</Small>
                  </Pressable>
                ) : null}
                {canSkipOpening ? (
                  <Pressable
                    accessibilityRole="link"
                    onPress={() => setSkipVisible(true)}
                    style={styles.link}
                  >
                    <Small style={styles.linkText}>{s.skipOpening}</Small>
                  </Pressable>
                ) : null}
                {needsPackSizes ? (
                  <Pressable
                    accessibilityRole="link"
                    onPress={() => router.push('/stock')}
                    style={styles.link}
                  >
                    <Small style={styles.linkText}>{s.setPackSizes}</Small>
                  </Pressable>
                ) : null}
              </View>
            </View>
            {countType === 'opening' && today?.opening.state === 'late' ? (
              <Banner kind="warning">{s.openingLateNote}</Banner>
            ) : null}
            {prefillInfo ? (
              <Banner kind="info">
                {prefillInfo.source_type
                  ? s.prefillBanner(prefillInfo.source_type)
                  : s.prefillBannerItems}
              </Banner>
            ) : null}
            {fixLinks}
            {resumedDraft ? <Small style={styles.resumedNote}>{s.draftResumed}</Small> : null}
            {countType === 'closing' && today?.closing.missing_opening ? (
              <Small style={styles.resumedNote}>{s.missingOpeningNote}</Small>
            ) : null}
            {formError ? <Small style={styles.errorText}>{formError}</Small> : null}

            {listInfo && !isFirstCount ? (
              <View style={styles.listToggle}>
                {listInfo.mode === 'short' ? (
                  <View style={styles.listChips}>
                    {(
                      [
                        ['daily', s.listDaily(listInfo.daily_count)],
                        ['full', s.listFull(listInfo.weekly_day_label, listInfo.full_count)],
                      ] as const
                    ).map(([kind, label]) => (
                      <Pressable
                        key={kind}
                        accessibilityRole="radio"
                        accessibilityState={{ selected: listKind === kind }}
                        onPress={() => {
                          setListKind(kind);
                          setAreaIndex(0);
                        }}
                        style={[styles.listChip, listKind === kind ? styles.listChipOn : null]}
                      >
                        <Small style={styles.listChipText}>{label}</Small>
                      </Pressable>
                    ))}
                  </View>
                ) : null}
                <Small style={styles.subtitle}>
                  {listKind === 'daily' && listInfo.mode === 'short'
                    ? s.listSubtitleDaily(listInfo.daily_minutes, countType === 'closing')
                    : s.listSubtitleFull(listInfo.full_minutes)}
                </Small>
              </View>
            ) : null}

            {useShelves ? (
              <AreaCount
                groups={shelves}
                areaIndex={areaIndex}
                onAreaIndex={setAreaIndex}
                lines={lines}
                onChange={updateLine}
                focusItemId={focusItemId}
              />
            ) : (
              <CompactCount
                items={visibleItems}
                lines={lines}
                onChange={updateLine}
                onClearAll={prefillInfo ? clearAll : undefined}
                focusItemId={focusItemId}
              />
            )}
            {useShelves && lastShelf && hasPrefill && tally.kept > 0 ? (
              <Small style={styles.subtitle}>{s.keptNote(tally.kept)}</Small>
            ) : null}
          </>
        )}
      </Screen>

      <ConfirmDialog
        visible={discardVisible}
        title={entry.discardTitle}
        body={entry.discardBody(handCounted)}
        confirmLabel={entry.discardYes}
        cancelLabel={entry.discardNo}
        onConfirm={() => {
          setDiscardVisible(false);
          router.push('/import-count?returnTo=count');
        }}
        onCancel={() => setDiscardVisible(false)}
      />

      <ConfirmDialog
        visible={skipVisible}
        title={s.skipTitle}
        body={s.skipBody}
        confirmLabel={s.skipYes}
        cancelLabel={s.skipNo}
        confirmLoading={skipping}
        onConfirm={() => void skipOpening()}
        onCancel={() => setSkipVisible(false)}
      />

      {business && fixOpen && today?.[fixOpen]?.count_id ? (
        <FixNumberSheet
          visible
          businessId={business.id}
          countId={today[fixOpen]!.count_id as number}
          onClose={() => setFixOpen(null)}
          onFixed={() => {
            setFixOpen(null);
            void load();
          }}
        />
      ) : null}

      <ConfirmDialog
        visible={earlyMessage !== null}
        title={s.earlyTitle}
        body={earlyMessage ?? ''}
        confirmLabel={s.earlyYes}
        cancelLabel={s.earlyNo}
        confirmLoading={saving}
        onConfirm={() => {
          closeEarly.current = true;
          setEarlyMessage(null);
          void submit();
        }}
        onCancel={() => setEarlyMessage(null)}
      />

      {guardItem ? (
        <View style={styles.guardOverlay}>
          <View style={styles.guardDialog}>
            <Heading level={3}>
              {dropIds.has(guardItem.id) && Number(guardValue) === 0 ? s.dropTitle : s.guardTitle}
            </Heading>
            <Body style={styles.guardQuestion}>
              {s.guardWhich(guardItem.name, guardTotal - guardQueue.length + 1, guardTotal)}
            </Body>
            <Body style={styles.guardQuestion}>{s.guardQuestion(guardValue, guardUnit)}</Body>
            <Button
              label={s.guardYes(guardValue, guardUnit)}
              variant="primary"
              onPress={confirmGuard}
            />
            <Button
              label={s.guardFix}
              variant="link"
              onPress={() => {
                // Back to the form: forget this round's answers, so the next save asks about every
                // flagged item again.
                const fresh = cancelRound();
                setGuardQueue(fresh.queue);
                setConfirmIds(fresh.confirmed);
              }}
            />
          </View>
        </View>
      ) : null}
    </AppShell>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  subtitle: {
    color: colours.muted,
  },
  topLine: { gap: spacing.xs },
  listToggle: { gap: spacing.xs },
  listChips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  listChip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  listChipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  listChipText: { fontFamily: fonts.bodyExtraBold },
  links: { flexDirection: 'row', flexWrap: 'wrap', columnGap: spacing.lg },
  link: { minHeight: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  doneWrap: {
    gap: spacing.sm,
  },
  resumedNote: {
    color: colours.muted,
  },
  errorText: {
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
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
  savedBody: {
    color: colours.muted,
    textAlign: 'center',
  },
  guardOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    bottom: 0,
    backgroundColor: 'rgba(34,49,46,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.xl,
  },
  guardDialog: {
    width: '100%',
    maxWidth: 440,
    backgroundColor: colours.card,
    borderRadius: radii.lg,
    padding: spacing.xl,
    gap: spacing.md,
  },
  guardQuestion: {
    color: colours.muted,
  },
});
