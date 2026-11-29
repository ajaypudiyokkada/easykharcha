import React, { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, spacing } from '../theme/tokens';
import { Button, Sheet, Small, TextField } from '../ui';

const s = strings.importCount.editName;

type Props = {
  visible: boolean;
  onClose: () => void;
  /** The name shown on the card now. */
  initial: string;
  onSave: (name: string) => void;
};

/** "Edit name": correct the name that was read. The server matches the new name again (alias, exact,
 * close spelling), so the card shows what it finds; nothing is saved until the count is. */
export function EditNameSheet({ visible, onClose, initial, onSave }: Props) {
  const [name, setName] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (visible) {
      setName(initial);
      setError(null);
    }
  }, [visible, initial]);

  function save() {
    const trimmed = name.trim();
    if (!trimmed) {
      setError(s.needed);
      return;
    }
    onSave(trimmed);
  }

  return (
    <Sheet visible={visible} onClose={onClose} title={s.title}>
      <View style={styles.stack}>
        <Small style={styles.muted}>{s.lead}</Small>
        <TextField label={s.label} value={name} onChangeText={setName} error={error ?? undefined} />
        <Button label={s.save} variant="primary" onPress={save} />
        <Button label={s.cancel} variant="secondary" onPress={onClose} />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  muted: { color: colours.muted },
});
