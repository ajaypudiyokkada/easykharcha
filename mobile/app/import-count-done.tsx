import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import { strings } from '../src/strings';
import { colours, spacing } from '../src/theme/tokens';
import { Body, Button, Heading, Icon, NoAccess, Screen } from '../src/ui';

const s = strings.importCount.done;

/** Step SC-7 placeholder for "the review is done". SC-8 replaces this route with the date/type
 * step and the confirm. The owner's choices stay on the device (`countImport/reviewStore`). */
export default function ImportCountDone() {
  const router = useRouter();
  const { status, user, businesses } = useAuth();
  const params = useLocalSearchParams<{ importId?: string }>();
  const business = businesses[0];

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
  return (
    <Screen>
      <View style={styles.page}>
        <View style={styles.icon}>
          <Icon name="success" size={32} colour={colours.card} />
        </View>
        <Heading level={2}>{s.title}</Heading>
        <Body style={styles.muted}>{s.body}</Body>
        <Button
          label={s.back}
          variant="secondary"
          onPress={() =>
            params.importId ? router.replace('/import-count') : router.replace('/counts')
          }
        />
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.md, paddingVertical: spacing.lg },
  muted: { color: colours.muted },
  icon: {
    width: 56,
    height: 56,
    borderRadius: 999,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
