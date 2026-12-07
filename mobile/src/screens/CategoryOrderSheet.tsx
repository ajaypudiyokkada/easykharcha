import React, { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Sheet, Small } from '../ui';

const s = strings.categoryOrder;

/** The Owner's order for the menu's categories: a plain list with Move up / Move down. The order
 * is used by the tiles on New order (Popular stays first there). */
export function CategoryOrderSheet({
  visible,
  businessId,
  onClose,
  onSaved,
}: {
  visible: boolean;
  businessId: number;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { authedFetch } = useAuth();
  const [order, setOrder] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!visible) return;
    setOrder(null);
    setFailed(false);
    authedFetch<{ order: string[] }>(`/businesses/${businessId}/sell-items/group-order/`)
      .then((res) => setOrder(res.order))
      .catch(() => setFailed(true));
  }, [visible, businessId, authedFetch]);

  function move(index: number, delta: number) {
    setOrder((current) => {
      if (!current) return current;
      const next = [...current];
      const to = index + delta;
      if (to < 0 || to >= next.length) return current;
      [next[index], next[to]] = [next[to], next[index]];
      return next;
    });
  }

  async function save() {
    if (!order) return;
    setSaving(true);
    setFailed(false);
    try {
      await authedFetch(`/businesses/${businessId}/sell-items/group-order/`, {
        method: 'PUT',
        body: { order },
      });
      onSaved();
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet visible={visible} onClose={onClose} title={s.title}>
      <View style={styles.wrap}>
        <Small style={styles.muted}>{s.help}</Small>
        {failed ? <Banner kind="error">{s.error}</Banner> : null}
        {order && order.length === 0 ? <Small style={styles.muted}>{s.none}</Small> : null}
        {(order ?? []).map((name, index) => (
          <View key={name} style={styles.row}>
            <Body style={styles.name} numberOfLines={1}>
              {name}
            </Body>
            <Button
              label={s.moveUp}
              variant="link"
              onPress={() => move(index, -1)}
              disabled={index === 0}
            />
            <Button
              label={s.moveDown}
              variant="link"
              onPress={() => move(index, 1)}
              disabled={order !== null && index === order.length - 1}
            />
          </View>
        ))}
        <Button
          label={s.save}
          variant="primary"
          onPress={save}
          loading={saving}
          disabled={!order || order.length === 0}
        />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm },
  muted: { color: colours.muted },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingLeft: spacing.md,
    borderRadius: radii.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  name: { flex: 1, minWidth: 0, fontFamily: fonts.bodyExtraBold },
});
