import { useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { Business } from '../api/business';
import { ApiError } from '../api/client';
import type { CountImport } from '../api/countImports';
import type { Evaluation, ReviewLine, ReviewState } from '../api/countReview';
import type { ConfirmedCount, CountsTodayStatus } from '../api/counts';
import { useAuth } from '../auth/AuthContext';
import { formatDate } from '../format';
import { DateField } from '../invoices/DateField';
import { finishOnboardingAfterStartingStock } from '../screens/finishOnboarding';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import {
  Banner,
  BottomActionBar,
  Body,
  Button,
  Checkbox,
  Heading,
  Icon,
  Screen,
  Small,
} from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { Chip } from './AddNewItemSheet';
import { confirmStorage, rowErrorStore, SHEET_ERROR, type ConfirmProgress } from './confirmStore';
import { countImportStorage } from './importStore';
import {
  emptyState,
  reviewTotals,
  toConfirmLines,
  toListedTwice,
  toPayload,
  toUnitWords,
} from './review';
import { reviewStorage } from './reviewStore';

const s = strings.importCount;

type Stage = 'loading' | 'loadFailed' | 'details' | 'confirm' | 'saving' | 'failed' | 'success';
type CountKind = 'opening' | 'closing';

type Props = {
  business: Business;
  importId: number;
  /** The import started from the Starting stock step of onboarding. */
  fromStarting: boolean;
};

/** Today's date in the business's own time zone (India time by default), as YYYY-MM-DD. */
function todayIn(timeZone: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone }).format(new Date());
}

function dayLabel(date: string, timeZone: string): string {
  return formatDate(`${date}T12:00:00Z`, timeZone);
}

function relativeLabel(date: string, today: string): string {
  const days = Math.round(
    (Date.parse(`${today}T00:00:00Z`) - Date.parse(`${date}T00:00:00Z`)) / 864e5,
  );
  if (days === 0) return s.details.relToday;
  if (days === 1) return s.details.relYesterday;
  if (days < 0) return s.details.relFuture;
  return s.details.relDaysAgo(days);
}

/** Step SC-8: after the review — the count date and type, the confirm, saving, save failed and
 * success. The SERVER is the judge: every date/type change is sent to evaluate, and confirm sends
 * the owner's decisions with ONE idempotency key per import (kept on the device, reused by every
 * retry), so a retry can never save a second count. */
export function ConfirmFlow({ business, importId, fromStarting }: Props) {
  const router = useRouter();
  const { authedFetch, refreshMe } = useAuth();
  const timeZone = business.timezone ?? 'Asia/Kolkata';
  const base = `/businesses/${business.id}/stock-count-imports/${importId}`;
  const reviewPath = `/import-count?returnTo=${fromStarting ? 'count' : 'counts'}`;
  const today = todayIn(timeZone);

  const [stage, setStage] = useState<Stage>('loading');
  const [lines, setLines] = useState<ReviewLine[]>([]);
  const [review, setReview] = useState<ReviewState>(emptyState);
  const [progress, setProgress] = useState<ConfirmProgress | null>(null);
  const [date, setDate] = useState('');
  const [type, setType] = useState<CountKind>('opening');
  const [noSheetDate, setNoSheetDate] = useState(false);
  const [sheetDate, setSheetDate] = useState<string | null>(null);
  const [dateConfirmed, setDateConfirmed] = useState(false);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const [recheck, setRecheck] = useState(0);
  const [addAnyway, setAddAnyway] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [result, setResult] = useState<ConfirmedCount | null>(null);
  const [replayed, setReplayed] = useState(false);
  const [savedCountId, setSavedCountId] = useState<number | null>(null);
  const [wasStarting, setWasStarting] = useState(false);
  const sequence = useRef(0);
  const savingRef = useRef(false);
  const ready = progress !== null && date !== '';

  const evaluate = useCallback(
    (
      state: ReviewState,
      sheetLines: ReviewLine[],
      countDate: string | null,
      countType: CountKind,
    ) =>
      authedFetch<Evaluation>(`${base}/evaluate/`, {
        method: 'POST',
        body: {
          ...(countDate ? { count_date: countDate } : {}),
          count_type: countType,
          lines: toPayload(state, sheetLines),
          unit_words: toUnitWords(state),
        },
      }),
    [authedFetch, base],
  );

  const toReview = useCallback(() => router.replace(reviewPath), [router, reviewPath]);

  // Load the import, the owner's choices from the review and this import's confirm key.
  const load = useCallback(async () => {
    setStage('loading');
    try {
      const imp = await authedFetch<CountImport>(`${base}/`);
      if (imp.status === 'confirmed' && imp.confirmed_count_id) {
        setSavedCountId(imp.confirmed_count_id);
        setStage('success');
        return;
      }
      if (imp.status !== 'ready') {
        toReview();
        return;
      }
      const sheetLines = (imp.draft as unknown as { lines: ReviewLine[] }).lines;
      const [saved, kept] = await Promise.all([
        reviewStorage.load(importId),
        confirmStorage.loadOrCreate(importId),
      ]);
      const first = await evaluate(saved, sheetLines, null, 'opening');
      let nextAction: string | null = null;
      try {
        const status = await authedFetch<CountsTodayStatus>(
          `/businesses/${business.id}/counts/today/`,
        );
        nextAction = status.next_action;
      } catch {
        // The default type is only a convenience.
      }
      const isFirst = first.checks.some((c) => c.code === 'FIRST_COUNT');
      setLines(sheetLines);
      setReview(saved);
      setProgress(kept);
      setSheetDate(first.count_date);
      setNoSheetDate(first.count_date === null);
      setDateConfirmed(kept.date !== null);
      setDate(kept.date ?? first.count_date ?? today);
      setType(
        isFirst ? 'opening' : (kept.type ?? (nextAction === 'closing' ? 'closing' : 'opening')),
      );
      setWasStarting(isFirst);
      setStage('details');
    } catch {
      setStage('loadFailed');
    }
    // Loaded once per import (and again by "Try again").
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, importId]);

  useEffect(() => {
    void load();
  }, [load]);

  // Whenever the date or type changes (or the server refused something), ask the server again.
  useEffect(() => {
    if (!ready || (stage !== 'details' && stage !== 'confirm')) return;
    const mine = ++sequence.current;
    setChecking(true);
    setCheckFailed(false);
    void confirmStorage.save(importId, { key: progress?.key ?? '', date, type });
    evaluate(review, lines, date, type)
      .then((next) => {
        if (mine !== sequence.current) return;
        setEvaluation(next);
        setWasStarting(next.checks.some((c) => c.code === 'FIRST_COUNT'));
      })
      .catch(() => {
        if (mine === sequence.current) setCheckFailed(true);
      })
      .finally(() => {
        if (mine === sequence.current) setChecking(false);
      });
    // `review`, `lines` and `progress` do not change on this screen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [date, type, ready, recheck]);

  const checks = evaluation?.checks ?? [];
  const find = (code: string) => checks.find((c) => c.code === code);
  const exists = find('COUNT_EXISTS');
  const future = find('DATE_FUTURE');
  const dateOld = find('DATE_OLD');
  const duplicates = checks.filter(
    (c) => c.code === 'SAME_PHOTO' || c.code === 'POSSIBLE_DUPLICATE_SHEET',
  );
  const needsAddAnyway = duplicates.length > 0;
  const totals = evaluation ? reviewTotals(evaluation, review) : { attention: 0, counted: 0 };
  const newItems = evaluation?.lines.filter((l) => l.decision === 'new_item').length ?? 0;
  const skipped =
    evaluation?.lines.filter((l) => l.decision === 'skip' || l.decision === 'uncounted').length ??
    0;
  const notOnSheet = evaluation?.summary.not_on_sheet.count ?? 0;
  const detailsOk = Boolean(evaluation) && !checking && !future && !exists && !checkFailed;
  const canSave = detailsOk && totals.counted > 0 && (!needsAddAnyway || addAnyway);

  async function saved(count: ConfirmedCount | null, countId: number, replay: boolean) {
    await Promise.all([
      reviewStorage.clear(importId),
      confirmStorage.clear(importId),
      countImportStorage.clear(business.id),
    ]);
    setResult(count);
    setReplayed(replay);
    setSavedCountId(countId);
    setStage('success');
    if (wasStarting && !business.onboarding_completed_at) {
      try {
        await finishOnboardingAfterStartingStock(business, authedFetch);
        await refreshMe();
      } catch {
        // Best-effort — worst case a reload resumes the wizard instead of landing on Home.
      }
    }
  }

  async function save() {
    if (savingRef.current || !progress || !canSave) return;
    savingRef.current = true;
    setMessage(null);
    setStage('saving');
    let status = 0;
    try {
      const count = await authedFetch<ConfirmedCount>(`${base}/confirm/`, {
        method: 'POST',
        onResponse: (code) => {
          status = code;
        },
        body: {
          idempotency_key: progress.key,
          count_date: date,
          count_type: type,
          add_anyway: needsAddAnyway && addAnyway,
          lines: toConfirmLines(review, lines),
          listed_twice: toListedTwice(review),
          unit_words: toUnitWords(review),
        },
      });
      await saved(count, count.id, status === 200);
    } catch (err) {
      await handleFailure(err);
    } finally {
      savingRef.current = false;
    }
  }

  async function handleFailure(err: unknown) {
    if (!(err instanceof ApiError) || err.kind !== 'server') {
      setStage('failed'); // network or timeout: nothing was saved as far as we know
      return;
    }
    if (err.code === 'IMPORT_ALREADY_CONFIRMED') {
      try {
        const imp = await authedFetch<CountImport>(`${base}/`);
        if (imp.confirmed_count_id) {
          await saved(null, imp.confirmed_count_id, true);
          return;
        }
      } catch {
        // Fall through to the message below.
      }
      setMessage(s.confirm.alreadyConfirmed);
      setStage('confirm');
    } else if (err.code === 'COUNT_EXISTS' || (err.status === 400 && err.fieldErrors?.count_date)) {
      setRecheck((n) => n + 1);
      setStage('details');
    } else if (err.code === 'ADD_ANYWAY_REQUIRED') {
      setRecheck((n) => n + 1);
      setStage('confirm');
    } else if (err.status === 422 && err.rowErrors?.length) {
      const rows: Record<string, string> = {};
      for (const row of err.rowErrors) {
        const key = row.line_id || SHEET_ERROR;
        if (!rows[key]) rows[key] = row.message;
      }
      rowErrorStore.set(rows);
      toReview();
    } else if (err.status === 403) {
      setMessage(s.confirm.forbidden);
      setStage('confirm');
    } else {
      setStage('failed');
    }
  }

  function finish(target: 'done' | 'view') {
    if (target === 'view' && savedCountId !== null) router.replace(`/counts/${savedCountId}`);
    else router.replace(fromStarting ? '/home' : '/counts');
  }

  if (stage === 'loading') {
    return (
      <Screen>
        <View style={styles.center}>
          <ActivityIndicator color={colours.primary} />
        </View>
      </Screen>
    );
  }

  if (stage === 'loadFailed') {
    return (
      <Screen>
        <View style={styles.center}>
          <Body style={styles.muted}>{s.done.loadFailed}</Body>
          <Button label={s.done.retry} variant="primary" onPress={load} />
          <Button label={s.done.back} variant="secondary" onPress={toReview} />
        </View>
      </Screen>
    );
  }

  if (stage === 'saving') {
    return (
      <Screen>
        <View style={styles.center}>
          <ActivityIndicator color={colours.primary} />
          <Heading level={2}>{s.saving.title}</Heading>
          <Body style={styles.muted}>{s.saving.body}</Body>
        </View>
      </Screen>
    );
  }

  if (stage === 'failed') {
    return (
      <Screen>
        <View style={styles.center}>
          <View style={styles.warnIcon}>
            <Icon name="warning" size={28} colour={colours.warning} />
          </View>
          <Heading level={2}>{s.saveFailed.title}</Heading>
          <Body style={styles.muted}>{s.saveFailed.body}</Body>
          <Button label={s.saveFailed.retry} variant="primary" onPress={save} />
          <Button
            label={s.saveFailed.back}
            variant="secondary"
            onPress={() => setStage('confirm')}
          />
        </View>
      </Screen>
    );
  }

  if (stage === 'success') {
    const counted = result && !replayed ? result.items_counted : totals.counted;
    const added = result && !replayed ? result.new_items_created : newItems;
    const skippedLines = result && !replayed ? result.sheet_lines_skipped : skipped;
    const showNumbers = result !== null || evaluation !== null;
    return (
      <Screen>
        <View style={styles.page}>
          <View style={styles.successIcon}>
            <Icon name="success" size={32} colour={colours.card} />
          </View>
          <Heading level={1}>{wasStarting ? s.success.startingTitle : s.success.title}</Heading>
          <Body style={styles.muted}>{wasStarting ? s.success.startingBody : s.success.body}</Body>
          <View style={styles.badge}>
            <Small style={styles.badgeText}>{s.success.badge}</Small>
          </View>
          {showNumbers ? (
            <View style={styles.card}>
              <StatRow label={s.success.counted} value={counted} />
              <StatRow label={s.success.newItems} value={added} />
              {!wasStarting ? <StatRow label={s.success.skipped} value={skippedLines} /> : null}
              <StatRow label={s.success.notCounted} value={notOnSheet} />
            </View>
          ) : null}
          {savedCountId !== null ? (
            <Button
              label={s.success.view}
              variant={fromStarting ? 'secondary' : 'primary'}
              onPress={() => finish('view')}
            />
          ) : null}
          <Button
            label={fromStarting ? s.success.toHome : s.success.done}
            variant={fromStarting ? 'primary' : 'secondary'}
            onPress={() => finish('done')}
          />
        </View>
      </Screen>
    );
  }

  const dateLabel = date ? dayLabel(date, timeZone) : '';

  if (stage === 'confirm') {
    const bar = (
      <BottomActionBar
        primaryLabel={s.confirm.save(dateLabel, totals.counted)}
        onPrimaryPress={save}
        primaryDisabled={!canSave}
      />
    );
    return (
      <Screen bottomBar={bar}>
        <View style={styles.page}>
          <Header title={s.confirm.title} onBack={() => setStage('details')} />
          <View style={styles.card}>
            <Small style={styles.muted}>{s.details.dateLabel}</Small>
            <View style={styles.row}>
              <Body style={[styles.bold, styles.flex]}>
                {dateLabel} · {relativeLabel(date, today)}
              </Body>
              <Button label={s.details.change} variant="link" onPress={() => setStage('details')} />
            </View>
            <Small style={styles.muted}>
              {wasStarting
                ? s.details.startingStock
                : type === 'opening'
                  ? s.details.opening
                  : s.details.closing}
            </Small>
          </View>

          {message ? <Banner kind="error">{message}</Banner> : null}
          {checkFailed ? <Banner kind="warning">{s.details.checkFailed}</Banner> : null}
          {exists ? <Banner kind="error">{s.details.exists(dateLabel)}</Banner> : null}

          {duplicates.map((check) => {
            const countId = check.data.count_id as number | null;
            const when = check.data.count_date as string | null;
            return (
              <View key={check.code} style={styles.warnCard}>
                <Banner kind="warning">
                  {check.code === 'SAME_PHOTO' ? s.confirm.samePhoto : s.confirm.possibleDuplicate}
                </Banner>
                {when ? (
                  <Small style={styles.muted}>{s.confirm.earlier(dayLabel(when, timeZone))}</Small>
                ) : null}
                {countId ? (
                  <Button
                    label={s.confirm.viewEarlier}
                    variant="link"
                    onPress={() => router.push(`/counts/${countId}`)}
                  />
                ) : null}
              </View>
            );
          })}
          {needsAddAnyway ? (
            <Checkbox title={s.confirm.addAnyway} checked={addAnyway} onChange={setAddAnyway} />
          ) : null}

          <View style={styles.card}>
            <StatRow label={s.confirm.itemsCounted} value={totals.counted} />
            <StatRow label={s.confirm.newItems} value={newItems} />
            {skipped > 0 ? <StatRow label={s.confirm.skipped} value={skipped} /> : null}
            <StatRow label={s.confirm.notOnSheet} text={s.confirm.uncounted(notOnSheet)} />
          </View>
          {newItems > 0 ? (
            <Small style={styles.muted}>{s.confirm.newItemsNote(newItems)}</Small>
          ) : null}
          {skipped > 0 ? <Banner kind="info">{s.confirm.partlySaved(skipped)}</Banner> : null}
          {notOnSheet > 0 ? <Small style={styles.muted}>{s.confirm.notOnSheetNote}</Small> : null}
          <Button label={s.confirm.back} variant="secondary" onPress={() => setStage('details')} />
        </View>
      </Screen>
    );
  }

  // details
  const needsExplicitDate = noSheetDate && !dateConfirmed;
  const bar = (
    <BottomActionBar
      primaryLabel={needsExplicitDate ? s.details.useDate(dateLabel) : s.details.continue}
      onPrimaryPress={() => {
        setDateConfirmed(true);
        setStage('confirm');
      }}
      primaryDisabled={!detailsOk || date === ''}
    />
  );
  return (
    <Screen bottomBar={bar}>
      <View style={styles.page}>
        <Header title={s.details.title} onBack={toReview} />
        <Small style={styles.muted}>{s.details.subtitle}</Small>

        {noSheetDate ? <Banner kind="info">{s.details.noSheetDate}</Banner> : null}
        {dateOld && !future ? <Banner kind="warning">{s.details.dateOld}</Banner> : null}
        {future ? <Banner kind="error">{s.details.dateFuture}</Banner> : null}
        {exists ? (
          <View style={styles.warnCard}>
            <Banner kind="error">{s.details.exists(dateLabel)}</Banner>
            <Button
              label={s.details.viewExisting}
              variant="link"
              onPress={() => router.push(`/counts/${exists.data.count_id as number}`)}
            />
          </View>
        ) : null}
        {checkFailed ? <Banner kind="warning">{s.details.checkFailed}</Banner> : null}

        <View style={styles.card}>
          <Small style={styles.muted}>{s.details.dateLabel}</Small>
          <DateField
            label={s.details.dateLabel}
            value={date}
            onChange={(next) => {
              setDate(next);
              setDateConfirmed(true);
            }}
            max="2100-12-31"
          />
          <View style={styles.row}>
            <Chip
              label={s.details.today}
              active={date === today}
              onPress={() => {
                setDate(today);
                setDateConfirmed(true);
              }}
            />
            {date ? <Small style={styles.muted}>{relativeLabel(date, today)}</Small> : null}
          </View>
          {sheetDate ? (
            <Small style={styles.muted}>{s.details.fromSheet(dayLabel(sheetDate, timeZone))}</Small>
          ) : null}
        </View>

        <View style={styles.card}>
          <Small style={styles.muted}>{s.details.typeLabel}</Small>
          {wasStarting ? (
            <>
              <Body style={styles.bold}>{s.details.startingStock}</Body>
              <Small style={styles.muted}>{s.details.startingNote}</Small>
            </>
          ) : (
            <View style={styles.row}>
              <Chip
                label={s.details.opening}
                active={type === 'opening'}
                onPress={() => setType('opening')}
              />
              <Chip
                label={s.details.closing}
                active={type === 'closing'}
                onPress={() => setType('closing')}
              />
            </View>
          )}
        </View>
        {checking ? <Small style={styles.muted}>{s.details.checking}</Small> : null}
        <Button label={s.details.back} variant="secondary" onPress={toReview} />
      </View>
    </Screen>
  );
}

function StatRow({ label, value, text }: { label: string; value?: number; text?: string }) {
  return (
    <View style={styles.row}>
      <Body style={styles.flex}>{label}</Body>
      <Body style={styles.bold}>{text ?? value}</Body>
    </View>
  );
}

function Header({ title, onBack }: { title: string; onBack: () => void }) {
  return (
    <View style={styles.row}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Go back"
        onPress={onBack}
        style={styles.backBtn}
      >
        <Icon name="back" size={22} colour={colours.text} />
      </Pressable>
      <View style={styles.flex}>
        <Heading level={2}>{title}</Heading>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.md },
  center: { gap: spacing.md, alignItems: 'stretch', paddingVertical: spacing.xl },
  flex: { flex: 1, minWidth: 0 },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  warnCard: { gap: spacing.xs },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  warnIcon: {
    width: 52,
    height: 52,
    borderRadius: radii.pill,
    backgroundColor: colours.background,
    alignItems: 'center',
    justifyContent: 'center',
  },
  successIcon: {
    width: 64,
    height: 64,
    borderRadius: radii.pill,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badge: {
    alignSelf: 'flex-start',
    minHeight: 28,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  badgeText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
});
