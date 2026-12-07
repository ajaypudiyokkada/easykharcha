import { Redirect, useRouter } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { InvoiceSettings } from '../../src/api/invoices';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { failureMessage } from '../../src/invoices/refusal';
import type { BillSize, SlipSize } from '../../src/invoices/print';
import { printTestPages } from '../../src/invoices/printSamples';
import { PrintPreview } from '../../src/orders/PrintPreview';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  Screen,
  Small,
  Toggle,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.printing;
const BACK_PATH = '/settings';
const SLIP_SIZES: SlipSize[] = ['80', '58'];
const BILL_SIZES: BillSize[] = ['80', '58', 'a5', 'a4'];

function SizeCards<T extends BillSize>({
  title,
  help,
  sizes,
  value,
  onChange,
  kind,
  businessName,
}: {
  title: string;
  help: string;
  sizes: T[];
  value: T;
  onChange: (size: T) => void;
  kind: 'slip' | 'bill';
  businessName: string;
}) {
  return (
    <View style={styles.card}>
      <Heading level={3}>{title}</Heading>
      <Small style={styles.muted}>{help}</Small>
      <View style={styles.options}>
        {sizes.map((size) => {
          const on = size === value;
          return (
            <Pressable
              key={size}
              accessibilityRole="radio"
              accessibilityState={{ selected: on }}
              accessibilityLabel={s.sizes[size]}
              onPress={() => onChange(size)}
              style={[styles.option, on ? styles.optionOn : null]}
            >
              <Body style={[styles.optionText, on ? styles.optionTextOn : null]}>
                {s.sizes[size]}
              </Body>
              {size === '80' ? (
                <Small style={on ? styles.optionTextOn : styles.recommended}>{s.recommended}</Small>
              ) : null}
            </Pressable>
          );
        })}
      </View>
      <Small style={styles.muted}>{s.previewLabel}</Small>
      <View style={styles.preview}>
        <PrintPreview kind={kind} size={value} businessName={businessName} />
      </View>
    </View>
  );
}

export default function PrintingSettings() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const allowed = can(business?.permissions ?? [], 'settings.manage');

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [slip, setSlip] = useState<SlipSize>('80');
  const [bill, setBill] = useState<BillSize>('80');
  const [auto, setAuto] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [testError, setTestError] = useState(false);

  useEffect(() => {
    if (!business || !allowed) return;
    authedFetch<InvoiceSettings>(`/businesses/${business.id}/invoice-settings/`)
      .then((row) => {
        setSlip(row.kitchen_slip_size ?? '80');
        setBill(row.bill_print_size ?? '80');
        setAuto(row.auto_print_token === true);
      })
      .catch((err) =>
        setLoadError(failureMessage(err, s.loadFailed, s.loadFailedServer, s.loadFailed)),
      )
      .finally(() => setLoading(false));
  }, [authedFetch, business, allowed]);

  if (status === 'bootstrapping' || (status === 'signedIn' && business && allowed && loading)) {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!business || !allowed) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  const businessId = business.id;

  async function save() {
    setSaved(false);
    setSaveError(null);
    setSaving(true);
    try {
      await authedFetch(`/businesses/${businessId}/invoice-settings/`, {
        method: 'PATCH',
        body: { kitchen_slip_size: slip, bill_print_size: bill, auto_print_token: auto },
      });
      setSaved(true);
    } catch (err) {
      setSaveError(failureMessage(err, s.saveFailed, s.saveFailedServer, s.saveFailed));
    } finally {
      setSaving(false);
    }
  }

  function edited() {
    setSaved(false);
  }

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.page}>
          <View style={styles.header}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.back}
              onPress={() => router.replace(BACK_PATH)}
              style={styles.backBtn}
            >
              <Icon name="back" size={22} colour={colours.text} />
            </Pressable>
            <Heading level={2}>{s.title}</Heading>
          </View>
          <Small style={styles.muted}>{s.subtitle}</Small>

          {loadError ? <Banner kind="error">{loadError}</Banner> : null}
          {saveError ? <Banner kind="error">{saveError}</Banner> : null}
          {saved ? <Banner kind="success">{s.saved}</Banner> : null}
          {testError ? <Banner kind="error">{s.testUnavailable}</Banner> : null}

          <SizeCards
            title={s.slipTitle}
            help={s.slipHelp}
            sizes={SLIP_SIZES}
            value={slip}
            onChange={(size) => {
              setSlip(size);
              edited();
            }}
            kind="slip"
            businessName={business.name}
          />

          <SizeCards
            title={s.billTitle}
            help={s.billHelp}
            sizes={BILL_SIZES}
            value={bill}
            onChange={(size) => {
              setBill(size);
              edited();
            }}
            kind="bill"
            businessName={business.name}
          />

          <Toggle
            value={auto}
            onChange={(value) => {
              setAuto(value);
              edited();
            }}
            title={s.autoTitle}
            helpText={s.autoHelp}
          />
          <Small style={styles.muted}>{s.autoNote}</Small>

          <Button
            label={s.testPage}
            variant="secondary"
            onPress={() => setTestError(!printTestPages(business.name, slip, bill))}
          />
          <Button label={s.save} variant="primary" onPress={save} loading={saving} />
        </View>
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
  page: { gap: spacing.md },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  muted: { color: colours.muted },
  card: {
    gap: spacing.sm,
    padding: spacing.lg,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  options: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  option: {
    flexGrow: 1,
    flexBasis: 120,
    minHeight: 64,
    justifyContent: 'center',
    alignItems: 'center',
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  optionOn: { borderColor: colours.primary, backgroundColor: colours.primary },
  optionText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  optionTextOn: { color: colours.card },
  recommended: { color: colours.success, fontFamily: fonts.bodyBold },
  preview: { alignItems: 'center', paddingVertical: spacing.sm },
});
