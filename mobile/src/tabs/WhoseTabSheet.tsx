import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { OpenTabGuest, TabSpec } from '../api/tabs';
import { useAuth } from '../auth/AuthContext';
import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Sheet, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.tabs;

/** "Whose tab?": search the guests who have an open tab, or add a new guest (name required). The
 * parent saves the bill; this only picks the guest and hands back a `TabSpec`. */
export function WhoseTabSheet({
  visible,
  onClose,
  onConfirm,
  busy,
}: {
  visible: boolean;
  onClose: () => void;
  onConfirm: (spec: TabSpec) => void;
  busy?: boolean;
}) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [query, setQuery] = useState('');
  const [guests, setGuests] = useState<OpenTabGuest[]>([]);
  const [failed, setFailed] = useState(false);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [mobile, setMobile] = useState('');
  const [room, setRoom] = useState('');
  const [nameError, setNameError] = useState<string | undefined>();

  useEffect(() => {
    if (!visible || !businessId) return;
    let live = true;
    const handle = setTimeout(
      () => {
        authedFetch<{ results: OpenTabGuest[] }>(
          `/businesses/${businessId}/tabs/guests/?q=${encodeURIComponent(query.trim())}`,
        )
          .then((res) => {
            if (!live) return;
            setGuests(res.results);
            setFailed(false);
          })
          .catch(() => live && setFailed(true));
      },
      query ? 250 : 0,
    );
    return () => {
      live = false;
      clearTimeout(handle);
    };
  }, [visible, businessId, query, authedFetch]);

  function addGuest() {
    if (!name.trim()) {
      setNameError(s.nameRequired);
      return;
    }
    onConfirm({ guest: { name: name.trim(), mobile: mobile.trim(), room_ref: room.trim() } });
  }

  return (
    <Sheet visible={visible} onClose={onClose} title={s.whoseTab}>
      <View style={styles.stack}>
        {adding ? (
          <>
            <TextField
              label={s.guestName}
              value={name}
              onChangeText={(v) => {
                setName(v);
                setNameError(undefined);
              }}
              error={nameError}
              maxLength={120}
              autoFocus
            />
            <TextField
              label={s.guestMobile}
              value={mobile}
              onChangeText={setMobile}
              keyboardType="phone-pad"
              maxLength={15}
            />
            <TextField label={s.guestRoom} value={room} onChangeText={setRoom} maxLength={40} />
            <Button label={s.confirmAdd} onPress={addGuest} disabled={busy} />
            <Button label={s.cancel} variant="secondary" onPress={() => setAdding(false)} />
          </>
        ) : (
          <>
            <TextField
              label={s.searchGuests}
              value={query}
              onChangeText={setQuery}
              clearable
              autoFocus
            />
            {failed ? <Banner kind="error">{strings.tabs.loadFailed}</Banner> : null}
            {guests.length === 0 && !failed ? (
              <Small style={styles.muted}>{s.noOpenTabs}</Small>
            ) : null}
            {guests.map((guest) => (
              <Pressable
                key={guest.id}
                accessibilityRole="button"
                accessibilityLabel={`${guest.name}${guest.room_ref ? `, ${guest.room_ref}` : ''}`}
                disabled={busy}
                onPress={() => onConfirm({ guest_id: guest.id })}
                style={styles.guestRow}
              >
                <View style={styles.guestText}>
                  <Body style={styles.bold}>{guest.name}</Body>
                  <Small style={styles.muted}>
                    {[guest.room_ref, guest.mobile, guest.tab_number].filter(Boolean).join(' · ')}
                  </Small>
                </View>
                <Small style={styles.bold}>{s.tabBalance(formatRupees(guest.balance))}</Small>
              </Pressable>
            ))}
            <Button label={s.newGuest} variant="outline" onPress={() => setAdding(true)} />
          </>
        )}
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  guestRow: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  guestText: { flex: 1, minWidth: 0 },
});
