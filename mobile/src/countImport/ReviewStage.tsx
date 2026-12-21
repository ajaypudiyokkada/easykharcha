import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { CountImport, ReadyDraft } from '../api/countImports';
import type {
  Evaluation,
  LineChoice,
  ListedTwiceMode,
  ReviewLine,
  ReviewState,
} from '../api/countReview';
import type { StockItem } from '../api/stock';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, BottomActionBar, Body, Button, Heading, Icon, Screen, Sheet, Small } from '../ui';
import { AddNewItemSheet, Chip, type NewItemSpec } from './AddNewItemSheet';
import { rowErrorStore, SHEET_ERROR } from './confirmStore';
import { EditNameSheet } from './EditNameSheet';
import { LineCard } from './LineCard';
import { PickStockItemSheet } from './PickStockItemSheet';
import {
  UNIT_ANSWERS,
  emptyState,
  groupOf,
  newItemUnitFor,
  reviewTotals,
  sameAnswer,
  toPayload,
  type LineGroup,
} from './review';
import { reviewStorage } from './reviewStore';

const s = strings.importCount.review;
const EVALUATE_DELAY_MS = 350;
const EVALUATE_REUSE_MS = 3000;

type Filter = 'all' | 'check' | 'new' | 'matched';

type Props = {
  imp: CountImport;
  businessId: number;
  isOwner: boolean;
  onLeave: () => void;
  onContinue: (state: ReviewState) => void;
};

function initialEvaluation(imp: CountImport): Evaluation {
  const draft = imp.draft as unknown as Evaluation & { lines: ReviewLine[] };
  return {
    count_date: draft.count_date ?? null,
    count_type: draft.count_type ?? 'opening',
    lines: draft.lines,
    summary: draft.summary,
    checks: draft.checks ?? [],
    blocked: false,
  };
}

/** Step SC-7: the review of a read sheet. The SERVER is the judge: every choice the owner makes is
 * kept here (and on the device) and sent to the evaluate endpoint, debounced; the cards show what it
 * sends back. Nothing is created or saved here. */
export function ReviewStage({ imp, businessId, isOwner, onLeave, onContinue }: Props) {
  const { authedFetch } = useAuth();
  const evaluateUrl = `/businesses/${businessId}/stock-count-imports/${imp.id}/evaluate/`;

  const [state, setState] = useState<ReviewState>(emptyState);
  const [loaded, setLoaded] = useState(false);
  const [evaluation, setEvaluation] = useState<Evaluation>(() => initialEvaluation(imp));
  const [items, setItems] = useState<StockItem[]>([]);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState<Filter>('all');
  const [showNames, setShowNames] = useState(false);
  const [pickLine, setPickLine] = useState<string | null>(null);
  const [newLine, setNewLine] = useState<string | null>(null);
  const [addAllOpen, setAddAllOpen] = useState(false);
  const [editLine, setEditLine] = useState<string | null>(null);
  const sequence = useRef(0);
  // Lines the server refused when the count was being saved (marked until the owner changes anything).
  const [rowErrors, setRowErrors] = useState<Record<string, string>>(() => rowErrorStore.take());
  const baseline = useRef<ReviewState | null>(null);

  // Restore this import's choices, and load the business's active stock items for the pick sheet.
  useEffect(() => {
    let cancelled = false;
    reviewStorage.load(imp.id).then((saved) => {
      if (cancelled) return;
      setState(saved);
      setLoaded(true);
    });
    authedFetch<StockItem[]>(`/businesses/${businessId}/stock-items/`)
      .then((list) => {
        if (!cancelled) setItems(list.filter((item) => item.active));
      })
      .catch(() => {
        // The pick sheet then offers only the server's suggestions.
      });
    return () => {
      cancelled = true;
    };
  }, [imp.id, businessId, authedFetch]);

  // The same request twice in a row (a new item checked on its own, then again by the debounced
  // effect for the state it just produced) is sent once: the latest request is reused for a moment.
  const lastEvaluate = useRef<{ key: string; at: number; promise: Promise<Evaluation> } | null>(
    null,
  );
  const evaluate = useCallback(
    (next: ReviewState, lines: ReviewLine[]): Promise<Evaluation> => {
      const body = { lines: toPayload(next, lines), unit_words: next.unitWords };
      const key = `${evaluateUrl}|${JSON.stringify(body)}`;
      const last = lastEvaluate.current;
      if (last && last.key === key && Date.now() - last.at < EVALUATE_REUSE_MS) return last.promise;
      const promise = authedFetch<Evaluation>(evaluateUrl, { method: 'POST', body });
      const entry = { key, at: Date.now(), promise };
      lastEvaluate.current = entry;
      // A failed request is never reused, so "Try again" really asks again.
      promise.catch(() => {
        if (lastEvaluate.current === entry) lastEvaluate.current = null;
      });
      return promise;
    },
    [authedFetch, evaluateUrl],
  );

  // After every change: keep it on the device, then ask the server (debounced).
  useEffect(() => {
    if (!loaded) return;
    void reviewStorage.save(imp.id, state);
    if (baseline.current === null) baseline.current = state;
    else if (state !== baseline.current) setRowErrors({});
    const mine = ++sequence.current;
    const timer = setTimeout(async () => {
      try {
        const next = await evaluate(state, evaluation.lines);
        if (mine === sequence.current) {
          setEvaluation(next);
          setFailed(false);
        }
      } catch {
        if (mine === sequence.current) setFailed(true);
      }
    }, EVALUATE_DELAY_MS);
    return () => clearTimeout(timer);
    // The lines the payload is built from only change through this effect's own results.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, loaded, imp.id, evaluate]);

  const itemById = useMemo(() => new Map(items.map((item) => [item.id, item])), [items]);
  const { attention, counted } = reviewTotals(evaluation, state);
  const lineOf = (lineId: string | null) =>
    lineId ? (evaluation.lines.find((line) => line.line_id === lineId) ?? null) : null;

  function patchChoice(lineId: string, patch: Partial<LineChoice>) {
    setState((current) => ({
      ...current,
      choices: { ...current.choices, [lineId]: { ...current.choices[lineId], ...patch } },
    }));
  }

  function acceptMatch(line: ReviewLine, itemId: number, remember: boolean) {
    patchChoice(line.line_id, {
      decision: 'item',
      stockItemId: itemId,
      newItem: undefined,
      remember,
    });
  }

  /** The owner corrected a name: the old decision no longer applies; the server matches it again. */
  function renameLine(lineId: string, name: string) {
    setState((current) => ({
      ...current,
      choices: {
        ...current.choices,
        [lineId]: {
          ...current.choices[lineId],
          name,
          decision: undefined,
          stockItemId: undefined,
          newItem: undefined,
          remember: undefined,
        },
      },
    }));
    setEditLine(null);
  }

  function setUnitWord(word: string, unit: string) {
    setState((current) => ({ ...current, unitWords: { ...current.unitWords, [word]: unit } }));
  }

  function setListedTwice(itemId: number | null, mode: ListedTwiceMode) {
    if (itemId === null) return;
    setState((current) => ({
      ...current,
      listedTwice: { ...current.listedTwice, [String(itemId)]: mode },
    }));
  }

  async function saveNewItem(lineId: string, spec: NewItemSpec): Promise<string | null> {
    const candidate: ReviewState = {
      ...state,
      choices: {
        ...state.choices,
        [lineId]: {
          ...state.choices[lineId],
          decision: 'new_item',
          newItem: spec,
          stockItemId: undefined,
        },
      },
    };
    try {
      const next = await evaluate(candidate, evaluation.lines);
      const line = next.lines.find((l) => l.line_id === lineId);
      if (line?.flags.includes('new_item_name_exists'))
        return strings.importCount.addNew.nameExists;
      setState(candidate);
      setEvaluation(next);
      setNewLine(null);
      setPickLine(null);
      return null;
    } catch {
      return s.checkFailed;
    }
  }

  function addAllNew() {
    setState((current) => {
      const choices = { ...current.choices };
      for (const line of evaluation.lines) {
        const unit = newItemUnitFor(line);
        // A line whose unit is still unclear is never added: the owner answers the unit first.
        if (
          unit &&
          line.decision === null &&
          line.match.status === 'new_item' &&
          line.suggested_new_item
        ) {
          choices[line.line_id] = {
            ...choices[line.line_id],
            decision: 'new_item',
            newItem: {
              name: line.suggested_new_item.name,
              unit,
              category: line.suggested_new_item.low_stock_category,
            },
          };
        }
      }
      return { ...current, choices };
    });
    setAddAllOpen(false);
  }

  const pendingNew = evaluation.lines.filter(
    (line) => line.decision === null && line.match.status === 'new_item' && line.suggested_new_item,
  );
  const addable = pendingNew.filter((line) => newItemUnitFor(line) !== null);
  const needUnit = pendingNew.length - addable.length;
  const everythingNew =
    evaluation.lines.length > 0 &&
    evaluation.lines.every((line) => line.match.status === 'new_item');

  const groups = new Map<string, LineGroup>(
    evaluation.lines.map((line) => [
      line.line_id,
      groupOf(line, state.choices[line.line_id], state.listedTwice),
    ]),
  );
  const shown = evaluation.lines.filter((line) => {
    const group = groups.get(line.line_id);
    if (filter === 'all') return true;
    if (filter === 'check') return group === 'check';
    return group === filter;
  });

  const newLineObj = lineOf(newLine);
  const newInitial: NewItemSpec = newLineObj
    ? (newLineObj.new_item ?? {
        name:
          newLineObj.suggested_new_item?.name ??
          (newLineObj.name_english || newLineObj.name_as_written),
        unit: newItemUnitFor(newLineObj) ?? '',
        category: newLineObj.suggested_new_item?.low_stock_category ?? 'dry_staples',
      })
    : { name: '', unit: '', category: 'dry_staples' };
  const summary = evaluation.summary;
  const questions = evaluation.unit_questions ?? [];
  const readyDraft = imp.draft as ReadyDraft | undefined;
  const pages = readyDraft?.pages;
  const dropped = readyDraft?.counts?.duplicates_dropped ?? 0;
  const notOnSheet = summary.not_on_sheet;

  const bar = (
    <BottomActionBar
      primaryLabel={attention > 0 ? s.needAttention(attention) : s.continue}
      onPrimaryPress={() => onContinue(state)}
      primaryDisabled={attention > 0 || counted === 0 || failed}
    />
  );

  return (
    <Screen bottomBar={bar}>
      <View style={styles.page}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Go back"
            onPress={onLeave}
            style={styles.backBtn}
          >
            <Icon name="back" size={22} colour={colours.text} />
          </Pressable>
          <View style={styles.flex}>
            <Heading level={2}>{s.title}</Heading>
          </View>
        </View>
        <Small style={styles.muted}>{s.subtitle}</Small>

        <View style={styles.strip}>
          <Stat label={s.strip.read} value={summary.lines_read} />
          <Stat label={s.strip.matched} value={summary.matched} />
          <Stat label={s.strip.toCheck} value={summary.to_check} />
          <Stat label={s.strip.new} value={summary.new} />
          <Stat label={s.strip.needsQuantity} value={summary.needs_quantity} />
        </View>

        {Object.keys(rowErrors).length > 0 ? (
          <Banner kind="error">
            {rowErrors[SHEET_ERROR] ?? strings.importCount.confirm.fixLines}
          </Banner>
        ) : null}

        {failed ? (
          <Banner kind="warning">
            {s.checkFailed}{' '}
            <Small onPress={() => setState({ ...state })} style={styles.link}>
              {s.retry}
            </Small>
          </Banner>
        ) : null}

        {pages && pages.unreadable.length > 0 ? (
          <Banner kind="warning">{s.pagesUnreadable(pages.unreadable)}</Banner>
        ) : null}
        {dropped > 0 ? <Small style={styles.muted}>{s.duplicatesDropped(dropped)}</Small> : null}

        {questions.length > 0 ? (
          <View style={styles.notice}>
            <Heading level={3}>{s.unitQuestionTitle}</Heading>
            {questions.map((question) => {
              const answer = state.unitWords[question.word] ?? question.answer;
              return (
                <View key={question.word} style={styles.question}>
                  <Body style={styles.bold}>
                    {question.word === '(none)'
                      ? s.unitQuestionNone
                      : s.unitQuestion(question.written || question.word)}
                  </Body>
                  <Small style={styles.muted}>
                    {s.unitQuestionLines(question.lines)}
                    {question.remembered && !state.unitWords[question.word]
                      ? ` · ${s.unitRemembered}`
                      : ''}
                  </Small>
                  <View style={styles.chips}>
                    {UNIT_ANSWERS.map((unit) => (
                      <Chip
                        key={unit}
                        label={unit}
                        active={sameAnswer(answer, unit)}
                        onPress={() => setUnitWord(question.word, unit)}
                      />
                    ))}
                  </View>
                </View>
              );
            })}
          </View>
        ) : null}

        {notOnSheet.count > 0 ? (
          <View style={styles.notice}>
            <Body style={styles.bold}>{s.notOnSheet(notOnSheet.count)}</Body>
            <Small style={styles.muted}>{s.notOnSheetNote}</Small>
            <Button
              label={showNames ? s.hideNames : s.showNames}
              variant="link"
              onPress={() => setShowNames(!showNames)}
            />
            {showNames ? (
              <View>
                {notOnSheet.first_names.map((name) => (
                  <Small key={name}>• {name}</Small>
                ))}
              </View>
            ) : null}
          </View>
        ) : null}

        {everythingNew && isOwner && addable.length > 0 ? (
          <View style={styles.notice}>
            <Heading level={3}>{s.allNew(evaluation.lines.length)}</Heading>
            <Small style={styles.muted}>{s.allNewBody}</Small>
            <Button
              label={s.addAll(addable.length)}
              variant="primary"
              onPress={() => setAddAllOpen(true)}
            />
          </View>
        ) : addable.length > 1 && isOwner ? (
          <Button
            label={s.addAll(addable.length)}
            variant="secondary"
            onPress={() => setAddAllOpen(true)}
          />
        ) : null}

        <View style={styles.chips}>
          {(['all', 'check', 'new', 'matched'] as Filter[]).map((value) => (
            <Chip
              key={value}
              label={s.filters[value]}
              active={filter === value}
              onPress={() => setFilter(value)}
            />
          ))}
        </View>

        {shown.length === 0 ? <Small style={styles.muted}>{s.noLines}</Small> : null}
        {shown.map((line) => {
          const choice = state.choices[line.line_id];
          const itemId = line.resolved_stock_item_id ?? line.match.stock_item_id;
          return (
            <LineCard
              key={line.line_id}
              line={line}
              choice={choice}
              item={itemId !== null ? itemById.get(itemId) : undefined}
              listedTwice={state.listedTwice}
              error={rowErrors[line.line_id]}
              isOwner={isOwner}
              onChange={(patch) => patchChoice(line.line_id, patch)}
              onAccept={() =>
                line.match.stock_item_id !== null &&
                acceptMatch(
                  line,
                  line.match.stock_item_id,
                  choice?.remember ?? line.match.remember_default !== false,
                )
              }
              onPick={() => setPickLine(line.line_id)}
              onEditName={() => setEditLine(line.line_id)}
              onAddNew={() => setNewLine(line.line_id)}
              onSkip={() => patchChoice(line.line_id, { decision: 'skip' })}
              onUndo={() =>
                setState((current) => {
                  const rest = { ...current.choices };
                  const previous = { ...rest[line.line_id] };
                  delete previous.decision;
                  rest[line.line_id] = previous;
                  return { ...current, choices: rest };
                })
              }
              onListedTwice={(mode) => setListedTwice(line.resolved_stock_item_id, mode)}
            />
          );
        })}
      </View>

      <PickStockItemSheet
        visible={pickLine !== null}
        onClose={() => setPickLine(null)}
        line={lineOf(pickLine)}
        items={items}
        canAddNew={isOwner && Boolean(lineOf(pickLine)?.suggested_new_item)}
        onPick={(item, remember) => {
          const line = lineOf(pickLine);
          if (line) acceptMatch(line, item.id, remember);
          setPickLine(null);
        }}
        onAddNew={() => {
          setNewLine(pickLine);
          setPickLine(null);
        }}
        onEditName={() => {
          setEditLine(pickLine);
          setPickLine(null);
        }}
        onSkip={() => {
          if (pickLine) patchChoice(pickLine, { decision: 'skip' });
          setPickLine(null);
        }}
      />

      <EditNameSheet
        visible={editLine !== null}
        onClose={() => setEditLine(null)}
        initial={lineOf(editLine)?.name_english?.trim() || lineOf(editLine)?.name_as_written || ''}
        onSave={(name) => editLine && renameLine(editLine, name)}
      />

      <AddNewItemSheet
        visible={newLine !== null}
        onClose={() => setNewLine(null)}
        initial={newInitial}
        onSave={(spec) => (newLine ? saveNewItem(newLine, spec) : Promise.resolve(null))}
      />

      <Sheet visible={addAllOpen} onClose={() => setAddAllOpen(false)} title={s.addAllTitle}>
        <View style={styles.sheetStack}>
          <Small style={styles.muted}>{s.addAllBody}</Small>
          {addable.map((line) => (
            <View key={line.line_id} style={styles.addAllRow}>
              <Body style={[styles.bold, styles.flex]}>{line.suggested_new_item?.name}</Body>
              <Small style={styles.muted}>{newItemUnitFor(line)}</Small>
            </View>
          ))}
          {needUnit > 0 ? <Small style={styles.warn}>{s.addAllNeedUnit(needUnit)}</Small> : null}
          <Button label={s.addAllConfirm} variant="primary" onPress={addAllNew} />
          <Button label={s.cancel} variant="secondary" onPress={() => setAddAllOpen(false)} />
        </View>
      </Sheet>
    </Screen>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <View style={styles.stat}>
      <Body style={styles.statValue}>{value}</Body>
      <Small style={styles.muted}>{label}</Small>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.md },
  question: { gap: spacing.xs },
  warn: { color: colours.warning, fontFamily: fonts.bodyBold },
  flex: { flex: 1, minWidth: 0 },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  link: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: 48,
    height: 48,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  strip: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  stat: {
    flexGrow: 1,
    flexBasis: '28%',
    padding: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  statValue: { fontFamily: fonts.headingBold, color: colours.primary },
  notice: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  sheetStack: { gap: spacing.sm },
  addAllRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
    borderColor: colours.mint,
  },
});
