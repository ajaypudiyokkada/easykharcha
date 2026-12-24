import React, { useEffect, useRef, useState } from 'react';
import { Platform, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { SellItem, StockItem } from '../api/stock';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { unitFor } from '../units';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Icon, Sheet, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.recipes.say;

export type SpokenLine = {
  name: string;
  spoken_as: string;
  matched_stock_item_id: number | null;
  is_new: boolean;
  quantity: string;
  unit: string;
  /** The amount in the item's own unit (g, ml, pieces); null when the unit did not fit. */
  base_quantity: string | null;
  base_unit: string;
  problem: string | null;
  consumable: boolean;
};

export type Understood = {
  dish: { id: number; name: string } | null;
  dish_name: string;
  candidates: { id: number; name: string }[];
  lines: SpokenLine[];
};

type Props = {
  visible: boolean;
  onClose: () => void;
  /** The dish this recipe is for, when the screen already knows it. */
  sellItemId?: number | null;
  /** "Edit": hand the understood lines to the normal editor, prefilled. Nothing is saved. */
  onEdit: (result: Understood, dishId: number | null) => void;
  /** "Looks right, save": the recipe was saved straight from here. */
  onSaved: () => void;
};

type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
};

/** The browser's own speech recognition (Chrome, Edge, Safari), or null where there is none. */
function recognitionCtor(): (new () => Recognition) | null {
  if (Platform.OS !== 'web' || typeof window === 'undefined') return null;
  const w = window as unknown as Record<string, unknown>;
  return (w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null) as
    (new () => Recognition) | null;
}

/** R6 "Say it": say (or type) the recipe, see what EK understood, then edit or save. It never saves
 * on its own, and one reading counts as one AI use. */
export function SayRecipeSheet({ visible, onClose, sellItemId = null, onEdit, onSaved }: Props) {
  const { businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const Ctor = recognitionCtor();
  const rec = useRef<Recognition | null>(null);

  const [lang, setLang] = useState<'hi-IN' | 'en-IN'>('hi-IN');
  const [listening, setListening] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [limited, setLimited] = useState(false);
  const [result, setResult] = useState<Understood | null>(null);
  const [dishId, setDishId] = useState<number | null>(null);
  const [dishes, setDishes] = useState<SellItem[]>([]);

  useEffect(() => {
    if (visible) return;
    rec.current?.stop();
    setListening(false);
    setText('');
    setResult(null);
    setError(null);
    setLimited(false);
    setDishId(null);
  }, [visible]);

  function toggleListening() {
    if (!Ctor) return;
    if (listening) {
      rec.current?.stop();
      return;
    }
    const r = new Ctor();
    r.lang = lang;
    r.interimResults = true;
    r.continuous = true;
    r.onresult = (event) => {
      let said = '';
      for (let i = 0; i < event.results.length; i += 1)
        said += event.results[i][0].transcript + ' ';
      setText(said.trim());
    };
    r.onend = () => setListening(false);
    r.onerror = () => setListening(false);
    rec.current = r;
    setError(null);
    setListening(true);
    r.start();
  }

  async function understand() {
    if (!business || !text.trim()) return;
    rec.current?.stop();
    setBusy(true);
    setError(null);
    try {
      const answer = await authedFetch<Understood>(
        `/businesses/${business.id}/ai/recipe-from-speech/`,
        { method: 'POST', body: { text: text.trim(), sell_item_id: sellItemId ?? undefined } },
      );
      if (answer.lines.length === 0) {
        setError(s.noLines);
        return;
      }
      setResult(answer);
      setDishId(answer.dish?.id ?? sellItemId ?? null);
      if (!answer.dish && answer.candidates.length === 0) {
        authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`)
          .then((items) => setDishes(items.filter((d) => d.active && d.item_kind !== 'bought')))
          .catch(() => {});
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        // The plan's AI limit: the usual message, then typing the amounts by hand.
        setLimited(true);
        setError(err.message);
      } else {
        setError(s.failed);
      }
    } finally {
      setBusy(false);
    }
  }

  async function saveNow() {
    if (!business || !result || dishId === null) return;
    setBusy(true);
    setError(null);
    try {
      const sellItems = await authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`);
      const dish = sellItems.find((d) => d.id === dishId);
      const merged = new Map<number, string>();
      for (const line of dish?.ingredients ?? []) merged.set(line.stock_item, line.quantity);
      for (const line of result.lines) {
        let stockId = line.matched_stock_item_id;
        if (stockId === null) {
          // An item EK does not know yet is created only now, when the owner confirms.
          const [created] = await authedFetch<StockItem[]>(
            `/businesses/${business.id}/stock-items/bulk/`,
            { method: 'POST', body: { items: [{ name: line.name, unit: line.base_unit }] } },
          );
          stockId = created.id;
        }
        merged.set(stockId, line.base_quantity ?? '0');
      }
      await authedFetch(`/businesses/${business.id}/sell-items/${dishId}/`, {
        method: 'PATCH',
        body: {
          ingredients: [...merged.entries()].map(([stock_item, quantity]) => ({
            stock_item,
            quantity,
            entry_unit: null,
          })),
        },
      });
      onSaved();
    } catch {
      setError(s.saveFailed);
    } finally {
      setBusy(false);
    }
  }

  const main = result?.lines.filter((l) => !l.consumable) ?? [];
  const other = result?.lines.filter((l) => l.consumable) ?? [];
  const hasProblem = !!result?.lines.some((l) => l.problem);
  const canSave = dishId !== null && main.length > 0 && !hasProblem;
  const candidates = result?.candidates ?? [];

  const lineText = (line: SpokenLine) =>
    `${Number(line.quantity)} ${unitFor(line.unit, Number(line.quantity))}`;

  return (
    <Sheet visible={visible} onClose={onClose} title={s.title}>
      <View style={styles.wrap}>
        {result === null ? (
          <>
            <Small style={styles.muted}>{s.help}</Small>
            <View style={styles.row}>
              {Ctor ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={listening ? s.listening : s.tapToSpeak}
                  onPress={toggleListening}
                  style={[styles.mic, listening && styles.micOn]}
                >
                  <Icon name="mic" size={28} colour={listening ? colours.card : colours.primary} />
                </Pressable>
              ) : null}
              <View style={styles.rowGrow}>
                <Body style={styles.bold}>
                  {listening ? s.listening : Ctor ? s.tapToSpeak : s.typeIt}
                </Body>
              </View>
              {Ctor ? (
                <View style={styles.langs} accessibilityRole="radiogroup">
                  {(
                    [
                      ['hi-IN', s.langHi],
                      ['en-IN', s.langEn],
                    ] as const
                  ).map(([code, label]) => (
                    <Pressable
                      key={code}
                      accessibilityRole="radio"
                      accessibilityState={{ selected: lang === code }}
                      onPress={() => setLang(code)}
                      style={[styles.lang, lang === code && styles.langOn]}
                    >
                      <Small style={[styles.langText, lang === code && styles.langTextOn]}>
                        {label}
                      </Small>
                    </Pressable>
                  ))}
                </View>
              ) : null}
            </View>
            <TextField
              label={Ctor ? s.youSaid : s.typeIt}
              value={text}
              onChangeText={setText}
              wrap
              placeholder={Ctor ? '' : s.typeIt}
            />
            {error ? <Banner kind="error">{error}</Banner> : null}
            {limited ? <Small style={styles.muted}>{s.limit}</Small> : null}
            <Button
              label={busy ? s.understanding : s.understand}
              onPress={() => void understand()}
              loading={busy}
              disabled={!text.trim() || limited}
            />
          </>
        ) : (
          <>
            <Heading3>{s.understood}</Heading3>
            {result.dish ? (
              <Body>{`${s.dishLabel}: ${result.dish.name}`}</Body>
            ) : (
              <View style={styles.wrap}>
                <Body style={styles.bold}>
                  {result.dish_name ? `${result.dish_name}. ${s.whichDish}` : s.whichDish}
                </Body>
                <View style={styles.chips}>
                  {(candidates.length > 0 ? candidates : dishes).slice(0, 30).map((d) => (
                    <Pressable
                      key={d.id}
                      accessibilityRole="button"
                      accessibilityState={{ selected: dishId === d.id }}
                      onPress={() => setDishId(d.id)}
                      style={[styles.chip, dishId === d.id && styles.chipOn]}
                    >
                      <Small style={styles.bold}>{d.name}</Small>
                    </Pressable>
                  ))}
                </View>
              </View>
            )}
            {main.map((line, i) => (
              <View key={`m${i}`} style={styles.line}>
                <Body style={styles.lineName}>{line.name}</Body>
                {line.is_new ? <Small style={styles.tag}>{s.newItem}</Small> : null}
                <Body style={styles.bold}>{lineText(line)}</Body>
                {line.problem ? <Small style={styles.problem}>{s.problem}</Small> : null}
              </View>
            ))}
            {other.length > 0 ? (
              <View style={styles.wrap}>
                <Small style={styles.muted}>{s.otherItems}</Small>
                {other.map((line, i) => (
                  <View key={`o${i}`} style={styles.line}>
                    <Body style={styles.lineName}>{line.name}</Body>
                    <Body style={styles.muted}>{lineText(line)}</Body>
                  </View>
                ))}
              </View>
            ) : null}
            {error ? <Banner kind="error">{error}</Banner> : null}
            {dishId === null ? <Small style={styles.muted}>{s.needDish}</Small> : null}
            {main.length === 0 ? <Small style={styles.muted}>{s.needMain}</Small> : null}
            <View style={styles.row}>
              <View style={styles.rowGrow}>
                <Button
                  label={s.edit}
                  variant="secondary"
                  onPress={() => {
                    onEdit(result, dishId);
                    onClose();
                  }}
                />
              </View>
              <View style={styles.rowGrow}>
                <Button
                  label={busy ? s.saving : s.save}
                  onPress={() => void saveNow()}
                  loading={busy}
                  disabled={!canSave}
                />
              </View>
            </View>
          </>
        )}
      </View>
    </Sheet>
  );
}

function Heading3({ children }: { children: React.ReactNode }) {
  return <Body style={styles.heading}>{children}</Body>;
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.md, marginBottom: spacing.lg },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  heading: { fontFamily: fonts.bodyExtraBold, fontSize: 18 },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  rowGrow: { flex: 1 },
  mic: {
    width: 64,
    height: 64,
    borderRadius: 32,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.primary,
    backgroundColor: colours.card,
  },
  micOn: { backgroundColor: colours.primary },
  langs: { flexDirection: 'row', gap: spacing.xs },
  lang: {
    minWidth: MIN_TOUCH_TARGET,
    minHeight: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  langOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  langText: { fontFamily: fonts.bodyBold },
  langTextOn: { fontFamily: fonts.bodyExtraBold },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  line: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
  lineName: { flex: 1, minWidth: 120, fontFamily: fonts.bodyExtraBold },
  tag: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  problem: { color: colours.danger, fontFamily: fonts.bodyBold, width: '100%' },
});
