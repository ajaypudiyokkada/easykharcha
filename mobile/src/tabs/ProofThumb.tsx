import React, { useState } from 'react';
import { Pressable, StyleSheet } from 'react-native';

import { useAuth } from '../auth/AuthContext';
import { PhotoModal, usePhotoUrl } from '../invoices/usePhotoUrl';
import { strings } from '../strings';
import { colours, radii } from '../theme/tokens';

const s = strings.tabs;

/** A small thumbnail of a tab payment's proof photo; tap to see it full size. Owner/Manager only
 * (the server checks too). The photo is fetched with the login token, never from a public URL. */
export function ProofThumb({ tabId, paymentId }: { tabId: number; paymentId: number }) {
  const { businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const path = businessId
    ? `/businesses/${businessId}/tabs/${tabId}/payments/${paymentId}/proof/`
    : null;
  const { url, state } = usePhotoUrl(path);
  const [open, setOpen] = useState(false);
  if (state === 'error' || state === 'removed' || state === 'off') return null;
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={s.proofOpen}
        onPress={() => setOpen(true)}
        style={styles.thumb}
      >
        {url
          ? React.createElement('img', {
              src: url,
              alt: s.proofAlt,
              style: { width: '100%', height: '100%', objectFit: 'cover' },
            })
          : null}
      </Pressable>
      <PhotoModal
        url={url}
        visible={open}
        onClose={() => setOpen(false)}
        alt={s.proofAlt}
        note={s.proofAlt}
      />
    </>
  );
}

const styles = StyleSheet.create({
  thumb: {
    width: 40,
    height: 40,
    borderRadius: radii.sm,
    overflow: 'hidden',
    backgroundColor: colours.mint,
  },
});
