import { Redirect, useRouter } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { BusinessSettings } from '../../src/api/business';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { failureMessage } from '../../src/invoices/refusal';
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
  TextField,
  Toggle,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.ordersKitchen;
const BACK_PATH = '/settings';
const MAX_MINUTES = 240;

type FieldErrors = { amber?: string; red?: string };

/** A whole number of minutes from 1 to 240, or null. */
function parseMinutes(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const value = Number(text);
  return value >= 1 && value <= MAX_MINUTES ? value : null;
}

/** Our own 4xx reason ("wait_red_minutes: Red must be ...") without the field name in front. */
function saveMessage(err: unknown): string {
  if (err instanceof ApiError && err.kind === 'server' && err.status === 400) {
    return err.message.replace(/^[a-z_]+:\s*/, '');
  }
  return failureMessage(err, s.saveFailed, s.saveFailedServer, s.saveFailed);
}

export default function OrdersKitchenSettings() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const isOwner = can(business?.permissions ?? [], 'settings.manage');

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [kitchenOn, setKitchenOn] = useState(false);
  const [billToken, setBillToken] = useState(true);
  const [openOrders, setOpenOrders] = useState(false);
  const [guestTabs, setGuestTabs] = useState(false);
  const [whatsapp, setWhatsapp] = useState(false);
  const [whatsappLoaded, setWhatsappLoaded] = useState(false);
  const [whatsappAvailable, setWhatsappAvailable] = useState(true);
  const [orderMode, setOrderMode] = useState<'prepaid' | 'open' | 'ask'>('prepaid');
  const [amber, setAmber] = useState('');
  const [red, setRed] = useState('');
  const [errors, setErrors] = useState<FieldErrors>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  function apply(row: BusinessSettings) {
    setKitchenOn(row.kitchen_tokens_enabled);
    setBillToken(row.show_token_on_bill);
    setOpenOrders(row.open_orders_enabled);
    setGuestTabs(row.guest_tabs_enabled === true);
    setWhatsapp(row.whatsapp_auto_bills === true);
    setWhatsappLoaded(row.whatsapp_auto_bills === true);
    setWhatsappAvailable(row.whatsapp_available !== false);
    setOrderMode(row.default_order_mode);
    setAmber(String(row.wait_amber_minutes));
    setRed(String(row.wait_red_minutes));
  }

  useEffect(() => {
    if (!business || !isOwner) return;
    authedFetch<BusinessSettings>(`/businesses/${business.id}/settings/`)
      .then(apply)
      .catch((err) =>
        setLoadError(failureMessage(err, s.loadFailed, s.loadFailedServer, s.loadFailed)),
      )
      .finally(() => setLoading(false));
  }, [authedFetch, business, isOwner]);

  if (status === 'bootstrapping' || (status === 'signedIn' && business && isOwner && loading)) {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!business || !isOwner) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const businessId = business.id;
  const kitchenLocked = !business.plan.limits.kitchen;

  function validate(): FieldErrors {
    const next: FieldErrors = {};
    const a = parseMinutes(amber);
    const r = parseMinutes(red);
    if (a === null) next.amber = s.amberInvalid;
    if (r === null) next.red = s.redInvalid;
    if (a !== null && r !== null && r <= a) next.red = s.redAfterAmber;
    return next;
  }

  async function save() {
    setSaved(false);
    setSaveError(null);
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    setSaving(true);
    try {
      const row = await authedFetch<BusinessSettings>(`/businesses/${businessId}/settings/`, {
        method: 'PATCH',
        body: {
          kitchen_tokens_enabled: kitchenOn,
          show_token_on_bill: billToken,
          open_orders_enabled: openOrders,
          guest_tabs_enabled: guestTabs,
          // Only sent when changed, so saving other settings never trips the plan check.
          ...(whatsapp !== whatsappLoaded ? { whatsapp_auto_bills: whatsapp } : {}),
          // Pay later needs the switch; without it every order starts prepaid.
          default_order_mode: openOrders ? orderMode : 'prepaid',
          wait_amber_minutes: parseMinutes(amber),
          wait_red_minutes: parseMinutes(red),
        },
      });
      apply(row);
      setSaved(true);
    } catch (err) {
      // What the owner typed stays on screen; nothing is reloaded over it.
      setSaveError(saveMessage(err));
    } finally {
      setSaving(false);
    }
  }

  function edited() {
    setSaved(false);
  }

  const dependent = !kitchenOn;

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

          {kitchenLocked ? <Banner kind="info">{strings.plan.kitchenLocked}</Banner> : null}
          <Toggle
            value={kitchenOn}
            onChange={(value) => {
              setKitchenOn(value);
              edited();
            }}
            title={s.kitchenTitle}
            helpText={s.kitchenHelp}
            disabled={kitchenLocked && !kitchenOn}
          />
          {dependent ? <Small style={styles.muted}>{s.dependsNote}</Small> : null}

          <Toggle
            value={openOrders}
            onChange={(value) => {
              setOpenOrders(value);
              if (!value) setOrderMode('prepaid');
              edited();
            }}
            title={s.openOrdersTitle}
            helpText={s.openOrdersHelp}
            disabled={dependent}
          />

          <Toggle
            value={guestTabs}
            onChange={(value) => {
              setGuestTabs(value);
              edited();
            }}
            title={strings.tabs.settingLabel}
            helpText={strings.tabs.settingHelp}
          />

          <Toggle
            value={whatsapp}
            onChange={(value) => {
              setWhatsapp(value);
              edited();
            }}
            title={strings.waBill.settingTitle}
            helpText={
              whatsappAvailable || whatsapp
                ? strings.waBill.settingHelp
                : `${strings.waBill.settingHelp} ${strings.waBill.settingPlan}`
            }
            disabled={!whatsappAvailable && !whatsapp}
          />

          <View style={[styles.group, dependent ? styles.dimmed : null]}>
            <Body style={styles.groupTitle}>{s.modeHeading}</Body>
            {(['prepaid', 'open', 'ask'] as const).map((mode) => {
              // Pay later and Ask every time need the Open orders switch.
              const available = mode === 'prepaid' || openOrders;
              const selected = (openOrders ? orderMode : 'prepaid') === mode;
              return (
                <Pressable
                  key={mode}
                  accessibilityRole="radio"
                  accessibilityLabel={s.modes[mode]}
                  accessibilityState={{ selected, disabled: !available }}
                  disabled={!available}
                  onPress={() => {
                    setOrderMode(mode);
                    edited();
                  }}
                  style={[styles.modeRow, selected ? styles.modeOn : styles.modeOff]}
                >
                  <Body style={selected ? styles.modeLabelOn : styles.muted}>{s.modes[mode]}</Body>
                  {available ? null : <Small style={styles.muted}>{s.modeNeedsOpen}</Small>}
                  {available && mode === 'ask' ? (
                    <Small style={styles.muted}>{s.modeAskHelp}</Small>
                  ) : null}
                </Pressable>
              );
            })}
          </View>

          <Toggle
            value={billToken}
            onChange={(value) => {
              setBillToken(value);
              edited();
            }}
            title={s.billTokenTitle}
            helpText={s.billTokenHelp}
            disabled={dependent}
          />

          <View style={[styles.group, dependent ? styles.dimmed : null]}>
            <Body style={styles.groupTitle}>{s.waitHeading}</Body>
            <Small style={styles.muted}>{s.waitHelp}</Small>
            <TextField
              label={s.amberLabel}
              value={amber}
              onChangeText={(text) => {
                setAmber(text.replace(/[^0-9]/g, ''));
                edited();
              }}
              keyboardType="number-pad"
              maxLength={3}
              error={errors.amber}
              editable={!dependent}
            />
            <TextField
              label={s.redLabel}
              value={red}
              onChangeText={(text) => {
                setRed(text.replace(/[^0-9]/g, ''));
                edited();
              }}
              keyboardType="number-pad"
              maxLength={3}
              error={errors.red}
              editable={!dependent}
            />
          </View>

          <Pressable
            accessibilityRole="link"
            accessibilityLabel={strings.floorSetup.openLink}
            onPress={() => router.push('/settings/floor')}
            style={styles.floorLink}
          >
            <Body style={styles.modeLabelOn}>{strings.floorSetup.heading}</Body>
            <Icon name="chevronRight" size={20} colour={colours.muted} />
          </Pressable>

          <Small style={styles.muted}>{s.included}</Small>

          <Button label={s.save} variant="primary" onPress={save} loading={saving} />
        </View>
      </Screen>
    </AppShell>
  );
}

const styles = StyleSheet.create({
  floorLink: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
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
  group: { gap: spacing.sm },
  groupTitle: { fontFamily: fonts.bodyExtraBold },
  modeRow: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
  },
  modeOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  modeOff: { borderColor: colours.mint, backgroundColor: colours.card },
  modeLabelOn: { fontFamily: fonts.bodyExtraBold, color: colours.primary },
  dimmed: { opacity: 0.5 },
});
