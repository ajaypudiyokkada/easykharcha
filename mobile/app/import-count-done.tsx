import { Redirect, useLocalSearchParams } from 'expo-router';
import React from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import { ConfirmFlow } from '../src/countImport/ConfirmFlow';
import { colours } from '../src/theme/tokens';
import { NoAccess, Screen } from '../src/ui';

/** Step SC-8: the count date and type, the confirm, saving and success of an imported stock count
 * (the route the review's Continue opens). The work is in `countImport/ConfirmFlow`. */
export default function ImportCountDone() {
  const { status, user, businesses } = useAuth();
  const params = useLocalSearchParams<{ importId?: string; returnTo?: string }>();
  const business = businesses[0];
  const importId = Number(params.importId);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business || !can(business.permissions, 'counts.import')) {
    return (
      <Screen>
        <NoAccess />
      </Screen>
    );
  }
  if (!Number.isInteger(importId) || importId <= 0) return <Redirect href="/counts" />;
  return (
    <ConfirmFlow
      key={importId}
      business={business}
      importId={importId}
      fromStarting={params.returnTo === 'count'}
    />
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
});
