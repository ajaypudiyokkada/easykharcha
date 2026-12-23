import { useLocalSearchParams, useRouter } from 'expo-router';
import React, { useState } from 'react';
import { Linking, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { signup } from '../src/api/auth';
import { ApiError } from '../src/api/client';
import { fetchBusinessTypes, type BusinessTypeChoice } from '../src/api/businessTypes';
import { cleanEmail, cleanMobile } from '../src/forms/contact';
import { cleanGstin } from '../src/forms/gst';
import { EMPTY_GST, GstFields, type GstValues } from '../src/gst/GstFields';
import { Chip } from '../src/countImport/AddNewItemSheet';
import { links } from '../src/config';
import { strings } from '../src/strings';
import { EmailField } from '../src/ui/EmailField';
import {
  BackToWebsiteLink,
  BottomActionBar,
  Checkbox,
  Heading,
  Icon,
  MobileField,
  PasswordField,
  Screen,
  Small,
  TextField,
  Wordmark,
} from '../src/ui';
import { AUTH_CARD_WIDTH, MIN_TOUCH_TARGET } from '../src/ui/constants';
import { colours, fonts, spacing, type } from '../src/theme/tokens';

const s = strings.signup;

function paramString(value: string | string[] | undefined): string {
  return Array.isArray(value) ? (value[0] ?? '') : (value ?? '');
}

/** The landing A/B variant the link carried (?v=a or ?v=b); anything else is sent as blank. */
function landingVariant(value: string): string {
  const v = value.trim().toLowerCase();
  return v === 'a' || v === 'b' ? v : '';
}

/** The plan the link asked about (?plan=growth or ?plan=pro); anything else is sent as blank. */
function planInterest(value: string): string {
  const v = value.trim().toLowerCase();
  return v === 'growth' || v === 'pro' ? v : '';
}

type FieldErrors = {
  name?: string;
  businessName?: string;
  mobile?: string;
  email?: string;
  gstName?: string;
  gstin?: string;
  password?: string;
  consent?: string;
};

export default function Signup() {
  const router = useRouter();
  const params = useLocalSearchParams<{
    utm_source?: string;
    utm_medium?: string;
    utm_campaign?: string;
    v?: string;
    plan?: string;
  }>();

  const [name, setName] = useState('');
  const [businessName, setBusinessName] = useState('');
  const [mobile, setMobile] = useState('');
  const [password, setPassword] = useState('');
  const [email, setEmail] = useState('');
  const [consent, setConsent] = useState(false);
  // Hidden from real users (see styles.honeypot below) — a filled-in value means a bot, not a person.
  const [website, setWebsite] = useState('');

  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [showLoginLink, setShowLoginLink] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitCount, setSubmitCount] = useState(0);
  const [types, setTypes] = useState<BusinessTypeChoice[]>([]);
  const [businessType, setBusinessType] = useState('');
  const [gst, setGst] = useState<GstValues>(EMPTY_GST);

  React.useEffect(() => {
    fetchBusinessTypes()
      .then(setTypes)
      .catch(() => setTypes([]));
  }, []);

  function validate(): FieldErrors {
    const errors: FieldErrors = {};
    if (!name.trim()) errors.name = s.errors.nameRequired;
    if (!businessName.trim()) errors.businessName = s.errors.businessNameRequired;
    if (cleanMobile(mobile) === null) errors.mobile = strings.validation.mobile;
    if (email.trim() && cleanEmail(email) === null) errors.email = strings.validation.email;
    if (password.length < 8) errors.password = s.errors.passwordTooShort;
    if (gst.enabled) {
      if (!gst.name.trim()) errors.gstName = strings.gst.nameRequired;
      if (cleanGstin(gst.gstin) === null) errors.gstin = strings.gst.gstinInvalid;
    }
    if (!consent) errors.consent = s.errors.consentRequired;
    return errors;
  }

  async function handleSubmit() {
    setSubmitCount((current) => current + 1);
    const errors = validate();
    setFieldErrors(errors);
    setFormError(null);
    setShowLoginLink(false);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    try {
      await signup({
        name: name.trim(),
        business_name: businessName.trim(),
        mobile,
        password,
        email: cleanEmail(email) ?? '',
        consent,
        ...(businessType ? { business_type: businessType } : {}),
        ...(gst.enabled
          ? {
              gst_enabled: true,
              gst_registered_name: gst.name.trim(),
              gstin: cleanGstin(gst.gstin) ?? '',
              gst_composition: gst.composition,
              gst_specified_premises: gst.specified,
            }
          : {}),
        utm_source: paramString(params.utm_source),
        utm_medium: paramString(params.utm_medium),
        utm_campaign: paramString(params.utm_campaign),
        signup_variant: landingVariant(paramString(params.v)),
        plan_interest: planInterest(paramString(params.plan)),
        website,
      });
      router.replace({ pathname: '/login', params: { mobile, banner: 'created' } });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'DUPLICATE_MOBILE') {
        setFieldErrors({ mobile: s.errors.duplicateMobile });
        setShowLoginLink(true);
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

      {formError ? (
        <View style={styles.formError}>
          <Icon name="error" size={type.md} colour={colours.danger} />
          <Small style={styles.formErrorText}>{formError}</Small>
        </View>
      ) : null}

      <TextField
        label={s.nameLabel}
        value={name}
        onChangeText={setName}
        placeholder={s.namePlaceholder}
        autoComplete="name"
        error={fieldErrors.name}
      />

      <TextField
        label={s.businessNameLabel}
        value={businessName}
        onChangeText={setBusinessName}
        placeholder={s.businessNamePlaceholder}
        autoComplete="organization"
        error={fieldErrors.businessName}
      />

      <View style={styles.field}>
        <MobileField
          label={s.mobileLabel}
          value={mobile}
          onChangeText={setMobile}
          placeholder={s.mobilePlaceholder}
          hint={fieldErrors.mobile ? undefined : s.mobileHint}
          error={fieldErrors.mobile}
        />
        {showLoginLink ? (
          <InlineLink
            label={s.errors.logInLink}
            onPress={() => router.push({ pathname: '/login', params: { mobile } })}
          />
        ) : null}
      </View>

      <PasswordField
        label={s.passwordLabel}
        value={password}
        onChangeText={setPassword}
        autoComplete="new-password"
        resetSignal={submitCount}
        hint={fieldErrors.password ? undefined : s.passwordHint}
        error={fieldErrors.password}
      />

      <EmailField
        label={s.emailLabel}
        value={email}
        onChangeText={setEmail}
        placeholder={s.emailPlaceholder}
        error={fieldErrors.email}
      />

      {types.length > 0 ? (
        <View style={styles.field}>
          <Small>{strings.gst.typeLabel}</Small>
          <View style={styles.typeRow}>
            {types.map((option) => (
              <Chip
                key={option.key}
                label={option.label}
                active={businessType === option.key}
                onPress={() => setBusinessType(businessType === option.key ? '' : option.key)}
              />
            ))}
          </View>
        </View>
      ) : null}

      <GstFields
        value={gst}
        onChange={(patch) => setGst((current) => ({ ...current, ...patch }))}
        errors={{ name: fieldErrors.gstName, gstin: fieldErrors.gstin }}
        hasStay={types.find((option) => option.key === businessType)?.has_stay ?? false}
      />

      <View style={styles.field}>
        <Checkbox checked={consent} onChange={setConsent} title={s.consentLabel} />
        {fieldErrors.consent ? (
          <View style={styles.formError}>
            <Icon name="error" size={type.md} colour={colours.danger} />
            <Small style={styles.formErrorText}>{fieldErrors.consent}</Small>
          </View>
        ) : null}
        <View style={styles.legalLinks}>
          <LegalLink label={s.privacyLink} url={links.privacyUrl} />
          <LegalLink label={s.termsLink} url={links.termsUrl} />
        </View>
      </View>

      <InlineLink label={s.haveAccount} onPress={() => router.push('/login')} />

      <BackToWebsiteLink />

      {/* Honeypot: invisible and unreachable by tab or screen reader. A real person never fills this
          in; a bot filling every field in the form (including this one) does. */}
      <View
        style={styles.honeypot}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
      >
        <TextInput value={website} onChangeText={setWebsite} autoComplete="off" aria-hidden />
      </View>
    </Screen>
  );
}

function InlineLink({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="link" style={styles.linkTap} onPress={onPress}>
      <Small style={styles.link}>{label}</Small>
    </Pressable>
  );
}

function LegalLink({ label, url }: { label: string; url: string }) {
  if (!url) {
    return <Small style={styles.legalLinkMuted}>{label}</Small>;
  }
  return (
    <Pressable accessibilityRole="link" style={styles.linkTap} onPress={() => Linking.openURL(url)}>
      <Small style={styles.link}>{label}</Small>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  typeRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  wordmark: {
    marginBottom: spacing.sm,
  },
  field: {
    gap: spacing.sm,
  },
  formError: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  formErrorText: {
    flex: 1,
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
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
  legalLinks: {
    flexDirection: 'row',
    gap: spacing.lg,
  },
  legalLinkMuted: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  honeypot: {
    position: 'absolute',
    display: 'none',
  },
});
