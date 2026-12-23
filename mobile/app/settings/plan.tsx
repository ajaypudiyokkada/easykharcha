import { Redirect, useRouter } from 'expo-router';
import React from 'react';
import { ActivityIndicator, Linking, Pressable, StyleSheet, View } from 'react-native';

import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatDate } from '../../src/format';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import { AppShell, Body, Button, Heading, Icon, NoAccess, Screen, Small } from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.plan;
const BACK_PATH = '/settings';

/** Settings > Your plan: the current plan, when the free months end, and this month's usage against
 * the plan's limits. No payment: "Talk to us to upgrade" opens WhatsApp with the sales number. */
export default function YourPlan() {
  const router = useRouter();
  const { status, user, businesses } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];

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
  if (!business || !can(permissions, 'settings.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const plan = business.plan;
  const billing = plan.billing;
  const date = (value: string | null) => (value ? formatDate(value, business.timezone) : null);
  const statusLine =
    billing.status === 'trial' || billing.status === 'pending_payment'
      ? date(billing.ends_at)
        ? s.statusTrial(date(billing.ends_at) as string)
        : s.statusTrialNoDate
      : billing.status === 'paid'
        ? date(billing.paid_until)
          ? s.statusPaid(date(billing.paid_until) as string)
          : s.statusPaidNoEnd
        : billing.status === 'grace'
          ? s.statusGrace(date(billing.grace_ends_at) ?? '')
          : s.statusReadOnly;
  const talkToSales = () =>
    Linking.openURL(
      `https://wa.me/${plan.contact_whatsapp}?text=${encodeURIComponent(s.salesMessage)}`,
    );

  const rows: { label: string; limit: number; used: number }[] = [
    { label: s.aiPhotos, limit: plan.limits.ai_photos, used: plan.usage.ai_photos_used },
    {
      label: s.whatsappBills,
      limit: plan.limits.whatsapp_bills,
      used: plan.usage.whatsapp_bills_sent,
    },
  ];

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Go back"
            onPress={() => router.replace(BACK_PATH)}
            style={styles.backBtn}
          >
            <Icon name="back" size={22} colour={colours.text} />
          </Pressable>
          <Heading level={2}>{s.title}</Heading>
        </View>

        <View style={styles.card}>
          <Heading level={3}>{s.planName(plan.label)}</Heading>
          <Body style={styles.strong}>{statusLine}</Body>
        </View>

        <View style={styles.card}>
          <Heading level={3}>{s.usageHeading}</Heading>
          {rows.map((row) => (
            <View key={row.label} style={styles.usageRow}>
              <Body style={styles.flex}>{row.label}</Body>
              <Body style={styles.strong}>
                {row.limit > 0 ? s.usageOf(row.used, row.limit) : s.notIncluded}
              </Body>
            </View>
          ))}
          <Small style={styles.muted}>{s.resets(plan.usage.resets_on)}</Small>
        </View>

        <Button label={s.talkToSales} variant="primary" onPress={talkToSales} />
      </Screen>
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
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  card: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  usageRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  strong: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
});
