import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { Business } from '../src/api/business';

import { useAuth } from '../src/auth/AuthContext';
import { ApiError } from '../src/api/client';
import { nextRouteAfterAuth } from '../src/business/routing';
import { strings } from '../src/strings';
import {
  BackToWebsiteLink,
  Banner,
  BottomActionBar,
  Body,
  Heading,
  MobileField,
  PasswordField,
  Screen,
  Sheet,
  Small,
  Wordmark,
} from '../src/ui';
import { AUTH_CARD_WIDTH, MIN_TOUCH_TARGET } from '../src/ui/constants';
import { colours, fonts, spacing } from '../src/theme/tokens';

const s = strings.login;

function paramString(value: string | string[] | undefined): string {
  return Array.isArray(value) ? (value[0] ?? '') : (value ?? '');
}

export default function Login() {
  const router = useRouter();
  const { status, login, setActiveBusiness } = useAuth();
  const params = useLocalSearchParams<{ mobile?: string; banner?: string }>();

  const [mobile, setMobile] = useState(paramString(params.mobile));
  const [password, setPassword] = useState('');
  const [mobileError, setMobileError] = useState<string | undefined>();
  const [passwordError, setPasswordError] = useState<string | undefined>();
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitCount, setSubmitCount] = useState(0);
  // One number in more than one business: the person picks which to open, right after the check.
  const [pickFrom, setPickFrom] = useState<Business[] | null>(null);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  // Held back while a login is finishing and while the business picker is open.
  if (status === 'signedIn' && !submitting && !pickFrom) {
    return <Redirect href="/home" />;
  }

  function choose(business: Business) {
    const list = pickFrom ?? [];
    setActiveBusiness(business.id);
    setPickFrom(null);
    router.replace(nextRouteAfterAuth([business, ...list.filter((b) => b.id !== business.id)]));
  }

  async function handleSubmit() {
    setSubmitCount((current) => current + 1);
    const nextMobileError = mobile ? undefined : s.errors.mobileRequired;
    const nextPasswordError = password ? undefined : s.errors.passwordRequired;
    setMobileError(nextMobileError);
    setPasswordError(nextPasswordError);
    setFormError(null);
    if (nextMobileError || nextPasswordError) return;

    setSubmitting(true);
    try {
      const { businesses } = await login(mobile, password);
      if (businesses.length > 1) setPickFrom(businesses);
      else router.replace(nextRouteAfterAuth(businesses));
    } catch (err) {
      if (err instanceof ApiError && err.code === 'invalid_credentials') {
        setPasswordError(s.errors.invalidCredentials);
      } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
        setFormError(s.errors.network);
      } else if (err instanceof ApiError && err.code === 'rate_limited') {
        setFormError(s.errors.rateLimited);
      } else if (err instanceof ApiError) {
        setFormError(err.message || s.errors.generic);
      } else {
        setFormError(s.errors.generic);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Screen
      maxWidth={AUTH_CARD_WIDTH}
      bottomBar={
        <BottomActionBar
          primaryLabel={s.submit}
          onPrimaryPress={handleSubmit}
          primaryLoading={submitting}
        />
      }
    >
      <Wordmark size="auth" style={styles.wordmark} />
      <Heading level={1}>{s.title}</Heading>
      <Small style={styles.hint}>{s.subtitle}</Small>

      {params.banner === 'created' ? <Banner kind="success">{s.createdBanner}</Banner> : null}
      {formError ? <Banner kind="error">{formError}</Banner> : null}

      <MobileField
        label={s.mobileLabel}
        value={mobile}
        onChangeText={(text) => setMobile(text.replace(/[^0-9]/g, ''))}
        placeholder={s.mobilePlaceholder}
        error={mobileError}
      />

      <PasswordField
        label={s.passwordLabel}
        value={password}
        onChangeText={setPassword}
        autoComplete="current-password"
        showStrength={false}
        resetSignal={submitCount}
        error={passwordError}
      />

      <Pressable
        accessibilityRole="link"
        style={styles.linkTap}
        onPress={() => router.push('/signup')}
      >
        <Small style={styles.link}>{s.newHere}</Small>
      </Pressable>

      <BackToWebsiteLink />

      <Sheet
        visible={pickFrom !== null}
        onClose={() => pickFrom && choose(pickFrom[0])}
        title={s.pickBusinessTitle}
      >
        <View style={styles.pickList}>
          <Body style={styles.hint}>{s.pickBusinessLead}</Body>
          {(pickFrom ?? []).map((business) => (
            <Pressable
              key={business.id}
              accessibilityRole="button"
              accessibilityLabel={business.name}
              onPress={() => choose(business)}
              style={styles.pickRow}
            >
              <Body style={styles.pickName}>{business.name}</Body>
            </Pressable>
          ))}
        </View>
      </Sheet>
    </Screen>
  );
}

const styles = StyleSheet.create({
  pickList: { gap: spacing.sm },
  pickRow: {
    minHeight: MIN_TOUCH_TARGET + 8,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: 12,
    backgroundColor: colours.card,
  },
  pickName: { fontFamily: fonts.bodyExtraBold },
  wordmark: {
    marginBottom: spacing.sm,
  },
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  linkTap: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
  },
  link: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  hint: {
    color: colours.muted,
    marginTop: -spacing.md,
  },
});
