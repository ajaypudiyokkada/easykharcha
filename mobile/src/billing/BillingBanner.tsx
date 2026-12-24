import React from 'react';
import { Linking, Pressable, StyleSheet, View } from 'react-native';

import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, spacing } from '../theme/tokens';
import { Body, Icon } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.billing;

/** The payment notice above every screen once someone is signed in: amber in the last 14 days of a
 * trial, red in the 7-day grace after it, and the read-only notice after that. One slim row (the text,
 * then "Talk to sales") so it costs as little height as possible. Nothing for a paid account. The
 * server decides which one (backend/businesses/billing.py). */
export function BillingBanner() {
  const { status, businesses } = useAuth();
  const plan = businesses[0]?.plan;
  const billing = plan?.billing;
  if (status !== 'signedIn' || !plan || !billing?.banner) return null;

  const text =
    billing.banner === 'trial_ending'
      ? s.trialEnding(billing.days_left ?? 0)
      : billing.banner === 'grace'
        ? billing.ended_kind === 'paid'
          ? s.graceRenew
          : s.grace
        : s.readOnly;
  const talk = () =>
    Linking.openURL(
      `https://wa.me/${plan.contact_whatsapp}?text=${encodeURIComponent(s.salesMessage)}`,
    );
  return (
    <View
      style={[styles.bar, billing.banner === 'trial_ending' ? styles.amber : styles.red]}
      accessibilityRole="alert"
    >
      <Icon
        name={billing.banner === 'trial_ending' ? 'warning' : 'error'}
        size={18}
        colour="#fff"
      />
      <Body style={styles.text}>{text}</Body>
      <Pressable accessibilityRole="link" onPress={talk} style={styles.link}>
        <Body style={styles.linkText}>{s.talkToSales}</Body>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    width: '100%',
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    columnGap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.xs,
  },
  amber: { backgroundColor: colours.warning },
  red: { backgroundColor: colours.danger },
  text: { flex: 1, minWidth: 200, color: '#fff', fontSize: 14, lineHeight: 19 },
  link: { minHeight: MIN_TOUCH_TARGET - 8, justifyContent: 'center' },
  linkText: {
    color: '#fff',
    fontFamily: fonts.bodyExtraBold,
    fontSize: 14,
    textDecorationLine: 'underline',
  },
});
