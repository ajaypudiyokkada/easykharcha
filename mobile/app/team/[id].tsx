import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import type { BusinessSettings } from '../../src/api/business';
import type { TeamMember } from '../../src/api/team';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { failureMessage } from '../../src/invoices/refusal';
import { formatDateTime } from '../../src/format';
import { roleLabel } from '../../src/labels';
import { ChangeRoleSheet } from '../../src/screens/ChangeRoleSheet';
import { ResetSecretSheet } from '../../src/screens/ResetSecretSheet';
import { strings } from '../../src/strings';
import { colours, fonts, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Card,
  ConfirmDialog,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
  Toast,
  Toggle,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH } from '../../src/ui/constants';

const s = strings.memberDetail;
const PIN_ROLES = new Set(['head_chef', 'helper', 'service']);

export default function MemberDetail() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];

  const [members, setMembers] = useState<TeamMember[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [changeRoleVisible, setChangeRoleVisible] = useState(false);
  const [resetVisible, setResetVisible] = useState(false);
  const [removeVisible, setRemoveVisible] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  // Orders & Kitchen: null until the Owner's settings have loaded (the switch stays hidden meanwhile).
  const [kitchenEnabled, setKitchenEnabled] = useState<boolean | null>(null);
  const [kitchenSaving, setKitchenSaving] = useState(false);
  const [kitchenSaved, setKitchenSaved] = useState(false);
  const [kitchenError, setKitchenError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<TeamMember[]>(`/businesses/${business.id}/team/`)
      .then(setMembers)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [business, authedFetch]);

  useEffect(() => {
    load();
  }, [load]);

  const isOwnerViewer = can(permissions, 'team.manage');
  useEffect(() => {
    if (!business || !isOwnerViewer) return;
    authedFetch<BusinessSettings>(`/businesses/${business.id}/settings/`)
      .then((row) => setKitchenEnabled(row.kitchen_tokens_enabled))
      .catch(() => setKitchenEnabled(null));
  }, [business, isOwnerViewer, authedFetch]);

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

  const canManage = can(permissions, 'team.manage');
  const canView = canManage || can(permissions, 'team.view');
  if (!canView) {
    return (
      <AppShell active="team">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const member = members?.find((row) => String(row.id) === id) ?? null;
  const businessType = business?.business_type ?? '';
  const timezone = business?.timezone ?? 'Asia/Kolkata';
  const isYou = Boolean(member && member.user_id === user.id);
  const isOwnerRow = member?.role === 'owner';
  const showActions = canManage && member && !isOwnerRow;

  function updateMember(updated: TeamMember) {
    setMembers((current) => current?.map((row) => (row.id === updated.id ? updated : row)) ?? null);
  }

  async function saveKitchen(
    value: boolean,
    field: 'can_use_kitchen' | 'can_take_payment' = 'can_use_kitchen',
  ) {
    if (!business || !member) return;
    setKitchenSaving(true);
    setKitchenSaved(false);
    setKitchenError(null);
    try {
      const updated = await authedFetch<TeamMember>(
        `/businesses/${business.id}/team/${member.id}/`,
        { method: 'PATCH', body: { [field]: value } },
      );
      updateMember(updated);
      setKitchenSaved(true);
    } catch (err) {
      // The switch stays where it was; nothing changed.
      setKitchenError(
        failureMessage(err, s.kitchenSaveFailed, s.kitchenSaveFailedServer, s.kitchenSaveFailed),
      );
    } finally {
      setKitchenSaving(false);
    }
  }

  async function handleRemove() {
    if (!business || !member) return;
    setRemoving(true);
    try {
      await authedFetch(`/businesses/${business.id}/team/${member.id}/`, { method: 'DELETE' });
      setRemoveVisible(false);
      setToast(strings.removeMemberDialog.removedToast(member.name));
      router.replace('/team');
    } finally {
      setRemoving(false);
    }
  }

  return (
    <AppShell active="team">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <Heading level={1}>{s.title}</Heading>

        {failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading || !members ? (
          <SkeletonList count={2} height={100} />
        ) : !member ? (
          <ReadError onRetry={load} loading={false} />
        ) : (
          <>
            <Card style={styles.card}>
              <Body style={styles.name}>{member.name}</Body>
              <Small style={styles.meta}>
                {roleLabel(member.role, businessType)} · {member.mobile}
              </Small>
              <Small style={styles.meta}>
                {s.addedOn(formatDateTime(member.added_at, timezone))}
              </Small>
              <Small style={styles.meta}>
                {member.last_login_at
                  ? s.lastLogin(formatDateTime(member.last_login_at, timezone))
                  : s.neverLoggedIn}
              </Small>
            </Card>

            {!canManage ? <Small style={styles.note}>{s.managerNote}</Small> : null}
            {canManage && isYou ? <Small style={styles.note}>{s.ownRowNote}</Small> : null}

            {canManage ? (
              kitchenEnabled === null ? null : kitchenEnabled ? (
                <Card style={styles.card}>
                  {member.role === 'owner' || member.role === 'manager' ? (
                    <>
                      <Toggle
                        value
                        onChange={() => {}}
                        title={s.kitchenTitle}
                        helpText={s.kitchenLocked}
                        disabled
                      />
                    </>
                  ) : (
                    <>
                      <Toggle
                        value={member.can_use_kitchen}
                        onChange={saveKitchen}
                        title={s.kitchenTitle}
                        helpText={s.kitchenHelp}
                        disabled={kitchenSaving}
                      />
                      {member.role === 'service' ? (
                        <Toggle
                          value={member.can_take_payment === true}
                          onChange={(value) => saveKitchen(value, 'can_take_payment')}
                          title={strings.openOrder.canTakePaymentTitle}
                          helpText={strings.openOrder.canTakePaymentHelp}
                          disabled={kitchenSaving}
                        />
                      ) : null}
                      {kitchenError ? <Banner kind="error">{kitchenError}</Banner> : null}
                      {kitchenSaved && member.can_use_kitchen ? (
                        <Small style={styles.meta}>{s.kitchenSaved(member.name)}</Small>
                      ) : null}
                    </>
                  )}
                </Card>
              ) : (
                <Small style={styles.note}>{s.kitchenOffNote}</Small>
              )
            ) : null}

            {showActions ? (
              <View style={styles.actions}>
                <Button
                  label={s.changeRole}
                  variant="secondary"
                  onPress={() => setChangeRoleVisible(true)}
                />
                <Button
                  label={PIN_ROLES.has(member.role) ? s.resetPin : s.resetPassword}
                  variant="secondary"
                  onPress={() => setResetVisible(true)}
                />
                <Button
                  label={s.removeFromTeam}
                  variant="primary"
                  colour={colours.danger}
                  onPress={() => setRemoveVisible(true)}
                />
              </View>
            ) : null}
          </>
        )}
      </Screen>

      <ChangeRoleSheet
        visible={changeRoleVisible}
        member={member}
        onClose={() => setChangeRoleVisible(false)}
        onSaved={(updated) => {
          setChangeRoleVisible(false);
          updateMember(updated);
          setToast(strings.changeRoleSheet.savedToast);
        }}
      />

      <ResetSecretSheet
        visible={resetVisible}
        member={member}
        usesPin={Boolean(member && PIN_ROLES.has(member.role))}
        onClose={() => setResetVisible(false)}
        onSaved={(updated) => {
          setResetVisible(false);
          updateMember(updated);
          setToast(
            member && PIN_ROLES.has(member.role)
              ? strings.resetSecretSheet.pinSavedToast
              : strings.resetSecretSheet.passwordSavedToast,
          );
        }}
      />

      <ConfirmDialog
        visible={removeVisible}
        title={member ? strings.removeMemberDialog.title(member.name) : ''}
        body={strings.removeMemberDialog.body}
        confirmLabel={strings.removeMemberDialog.confirm}
        cancelLabel={strings.removeMemberDialog.cancel}
        onConfirm={handleRemove}
        onCancel={() => setRemoveVisible(false)}
        confirmLoading={removing}
      />
      <Toast message={toast} onHide={() => setToast(null)} />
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
  card: {
    gap: spacing.xs,
  },
  name: {
    fontFamily: fonts.bodyExtraBold,
  },
  meta: {
    color: colours.muted,
  },
  note: {
    color: colours.muted,
  },
  actions: {
    gap: spacing.sm,
  },
});
