import { Redirect, useRouter } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { BusinessSettings } from '../../src/api/business';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { FloorSetup } from '../../src/floor/FloorSetup';
import { strings } from '../../src/strings';
import { colours, spacing } from '../../src/theme/tokens';
import { AppShell, Banner, Heading, Icon, NoAccess, Screen } from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.floorSetup;

/** Settings › Floor setup: the Owner's areas and where each table sits. It has its own entry in
 * Settings (Orders & Kitchen links here). The tables need Kitchen tokens saved on. */
export default function FloorSetupScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const isOwner = can(business?.permissions ?? [], 'settings.manage');
  const [kitchenOn, setKitchenOn] = useState<boolean | null>(null);

  useEffect(() => {
    if (!business || !isOwner) return;
    authedFetch<BusinessSettings>(`/businesses/${business.id}/settings/`)
      .then((row) => setKitchenOn(row.kitchen_tokens_enabled))
      .catch(() => setKitchenOn(false));
  }, [authedFetch, business, isOwner]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business || !isOwner) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={strings.ordersKitchen.back}
            onPress={() => router.replace('/settings')}
            style={styles.backBtn}
          >
            <Icon name="back" size={22} colour={colours.text} />
          </Pressable>
          <Heading level={2}>{s.heading}</Heading>
        </View>
        {kitchenOn === false ? <Banner kind="info">{s.needsKitchen}</Banner> : null}
        <FloorSetup businessId={business.id} enabled={kitchenOn === true} />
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
  },
});
