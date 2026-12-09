import React, { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { pickFiles } from '../forms/filePicker';
import { resizeImageForUpload, validateImageType } from '../forms/menuFileValidation';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Small } from '../ui';

const s = strings.invoice.payment;

/** The payment proof photo for ONE payment: take or choose a photo, upload it right away, show a
 * thumbnail with Replace / Remove. `proofId` is the id of the uploaded (still unattached) photo. Used
 * by the single-mode payment card and by every non-cash payment line. */
export function ProofField({
  proofId,
  onChange,
  label,
  error,
}: {
  proofId: number | null;
  onChange: (proofId: number | null) => void;
  label: string;
  error?: string;
}) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const uploadingRef = useRef(false);

  // Drop the local thumbnail as soon as the proof is gone (removed, or cleared by a mode change).
  useEffect(() => {
    if (proofId === null && previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
      setDuplicate(false);
    }
  }, [proofId, previewUrl]);

  useEffect(
    () => () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    },
    // Only on unmount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  async function pick(camera: boolean) {
    if (uploadingRef.current || !businessId) return;
    const files = await pickFiles({
      accept: 'image/jpeg,image/png,image/webp',
      capture: camera ? 'environment' : undefined,
    });
    const file = files[0];
    if (!file) return;
    setUploadError(null);
    if (validateImageType(file)) {
      setUploadError(s.wrongType);
      return;
    }
    uploadingRef.current = true;
    setUploading(true);
    try {
      const resized = await resizeImageForUpload(file);
      const form = new FormData();
      form.append('image', resized, resized.name);
      const response = await authedFetch<{ proof_id: number; proof_already_used: boolean }>(
        `/businesses/${businessId}/payment-proofs/`,
        { method: 'POST', body: form },
      );
      setPreviewUrl((old) => {
        if (old) URL.revokeObjectURL(old);
        return URL.createObjectURL(resized);
      });
      setDuplicate(response.proof_already_used);
      onChange(response.proof_id);
    } catch (err) {
      // The server's own message for a wrong type or a too-big photo; anything else is generic.
      if (
        err instanceof ApiError &&
        err.status === 400 &&
        (err.code === 'INVALID_IMAGE' || err.code === 'IMAGE_TOO_LARGE')
      ) {
        setUploadError(err.message);
      } else {
        setUploadError(s.uploadFailed);
      }
    } finally {
      uploadingRef.current = false;
      setUploading(false);
    }
  }

  const shownError = uploadError ?? error;

  return (
    <View style={styles.stack}>
      <Small style={styles.label}>{label}</Small>
      {proofId === null ? (
        <View style={styles.buttons}>
          <View style={styles.flex}>
            <Button
              label={s.takePhoto}
              variant="secondary"
              onPress={() => pick(true)}
              disabled={uploading}
            />
          </View>
          <View style={styles.flex}>
            <Button
              label={s.choosePhoto}
              variant="secondary"
              onPress={() => pick(false)}
              disabled={uploading}
            />
          </View>
        </View>
      ) : (
        <View style={styles.proofRow}>
          {previewUrl
            ? React.createElement('img', {
                src: previewUrl,
                alt: s.thumbAlt,
                style: {
                  width: 96,
                  height: 96,
                  objectFit: 'cover',
                  borderRadius: radii.md,
                  border: `2px solid ${colours.mint}`,
                },
              })
            : null}
          <View style={styles.flex}>
            <Body style={styles.label}>{s.attached}</Body>
            <View style={styles.buttons}>
              <Pressable
                accessibilityRole="button"
                onPress={() => pick(false)}
                disabled={uploading}
                style={styles.link}
              >
                <Small style={styles.linkText}>{s.replace}</Small>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  setUploadError(null);
                  onChange(null);
                }}
                disabled={uploading}
                style={styles.link}
              >
                <Small style={styles.removeText}>{s.remove}</Small>
              </Pressable>
            </View>
          </View>
        </View>
      )}
      {uploading ? <Small style={styles.muted}>{s.uploading}</Small> : null}
      {shownError ? <Small style={styles.error}>{shownError}</Small> : null}
      {duplicate ? <Banner kind="warning">{s.duplicate}</Banner> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  label: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  muted: { color: colours.muted },
  error: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  buttons: { flexDirection: 'row', gap: spacing.sm, alignItems: 'center' },
  proofRow: { flexDirection: 'row', gap: spacing.md, alignItems: 'center' },
  link: { minHeight: 44, minWidth: 44, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
