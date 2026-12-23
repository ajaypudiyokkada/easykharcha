import React, { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatIndianNumber } from '../format';
import { defaultEntryUnit, QuantityInput } from '../forms/QuantityInput';
import { strings } from '../strings';
import { spacing } from '../theme/tokens';
import { displayQuantity, pluralUnit } from '../units';
import { Banner, Body, Button, Sheet, Small, TextField } from '../ui';

const s = strings.count;

type Line = {
  stock_item: number;
  name: string;
  unit: string;
  unit_family: string;
  pack_size_base_qty: string | null;
  pack_name?: string;
  state: string;
  counted_qty: string | null;
};

type Props = {
  visible: boolean;
  businessId: number;
  countId: number;
  onClose: () => void;
  onFixed: () => void;
};

function nowText(line: Line): string {
  if (line.counted_qty == null) return '–';
  const [value, unit] = displayQuantity(Number(line.counted_qty), line.unit);
  return `${formatIndianNumber(value)} ${pluralUnit(unit)}`;
}

/** "Fix a number": pick one line of today's count and change it. The server runs the same unusual
 * and big-drop checks as saving and keeps a record of the change. */
export function FixNumberSheet({ visible, businessId, countId, onClose, onFixed }: Props) {
  const { authedFetch } = useAuth();
  const [lines, setLines] = useState<Line[]>([]);
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<Line | null>(null);
  const [qty, setQty] = useState('');
  const [entryUnit, setEntryUnit] = useState<string | null>(null);
  const [confirmIds, setConfirmIds] = useState<number[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!visible) return;
    setPicked(null);
    setQuery('');
    setMessage(null);
    setConfirmIds([]);
    authedFetch<{ lines: Line[] }>(`/businesses/${businessId}/counts/${countId}/lines/`)
      .then((body) => setLines(body.lines))
      .catch(() => setMessage(s.fixFailed));
  }, [visible, businessId, countId, authedFetch]);

  async function save() {
    if (!picked) return;
    setSaving(true);
    setMessage(null);
    try {
      await authedFetch(`/businesses/${businessId}/counts/${countId}/lines/`, {
        method: 'PATCH',
        body: {
          lines: [
            { stock_item: picked.stock_item, counted_qty: qty.trim(), entry_unit: entryUnit },
          ],
          confirm_ids: confirmIds,
        },
      });
      onFixed();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'needs_confirmation') {
        // Ask once, in words: pressing Save again confirms this value.
        setConfirmIds([picked.stock_item]);
        const dropped =
          Array.isArray(err.extra?.drop_item_ids) && err.extra.drop_item_ids.length > 0;
        setMessage(dropped ? s.dropTitle : s.guardTitle);
      } else {
        setMessage(s.fixFailed);
      }
    } finally {
      setSaving(false);
    }
  }

  const shown = lines.filter((l) => l.name.toLowerCase().includes(query.trim().toLowerCase()));

  return (
    <Sheet visible={visible} onClose={onClose} title={s.fixTitle}>
      <Body>{s.fixHelp}</Body>
      {message ? <Banner kind="warning">{message}</Banner> : null}
      {picked ? (
        <View style={styles.form}>
          <Body>{picked.name}</Body>
          <Small>{s.fixCurrent(nowText(picked))}</Small>
          <QuantityInput
            label={s.quantityLabel(picked.name)}
            quantity={qty}
            onQuantityChange={(text) => {
              setQty(text);
              setConfirmIds([]);
            }}
            entryUnit={entryUnit}
            onEntryUnitChange={setEntryUnit}
            stockItem={picked}
            showUnitInLabel
          />
          <Button label={s.fixSave} variant="primary" loading={saving} onPress={save} />
          <Button label={s.fixPick} variant="link" onPress={() => setPicked(null)} />
        </View>
      ) : (
        <View style={styles.form}>
          <TextField
            label={s.searchLabel}
            value={query}
            onChangeText={setQuery}
            placeholder={s.searchPlaceholder}
          />
          {shown.map((line) => (
            <Button
              key={line.stock_item}
              label={`${line.name} · ${nowText(line)}`}
              variant="outline"
              onPress={() => {
                setPicked(line);
                setQty('');
                setEntryUnit(defaultEntryUnit(line));
                setConfirmIds([]);
                setMessage(null);
              }}
            />
          ))}
        </View>
      )}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  form: { gap: spacing.md },
});
